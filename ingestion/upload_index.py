"""Turn a validated upload into retrievable chunks and vectors.

Why this module exists
----------------------
The upload pipeline (`ingestion/upload_pipeline.py`) writes **evidence**: the unified parse
contract (`document_contract_blocks` / `document_block_relations`). It deliberately stopped
there — the pipeline's `vector_index` was the constant string `"deferred"`, so it never
wrote a `chunks` row and never wrote a Qdrant point.

That left the feature half-built. The retriever (`datamind/knowledge.py`) reads **`chunks`
and nothing else**, so an uploaded file was invisible to Q&A no matter how many times an
administrator approved it: `searchable` was permanently `false` and the file never appeared
in `GET /v1/documents`. Uploading a file achieved nothing.

This module reads validated blocks, creates uniquely identified vectors for one index
generation, then replaces the metadata only after the generation is revalidated while
holding database row locks. Retrieval limits dense candidates to the currently eligible
database chunk IDs *before* Qdrant top-k. Thus a stale or late vector write cannot replace
the current vector or become evidence. Old points are removed by exact ID only; failed
cleanup may leave invisible orphan points and requires later maintenance.

The review gate still governs visibility
----------------------------------------
Indexing does **not** publish the document. The asset keeps `needs_review=TRUE` and a
non-`indexed` status until an administrator approves it, and the retriever's own gate
(`datamind/visibility.py::published_document_sql`) requires `status='indexed'` **and**
`NOT needs_review`. So:

* before approval — chunks and vectors exist, but the retriever cannot select the document;
* after approval — `upload_pipeline.approve` already contains the rule
  `status = 'indexed' if chunks else status`, so the document becomes retrievable.

No new status field is introduced and no existing gate is weakened. "Approved" and
"retrievable" stay two separate facts, and `upload_pipeline.searchability` remains the one
derived judgment.

Honest boundaries
-----------------
* A chunk's page range is `None` for formats without a page concept (Office, DXF). That is
  the absence of a page, not page 0 — a locator is never invented.
* If indexing fails, the **parse** is still reported as it really happened. The failure is
  reported separately (see `index_error_code`), because a failed index must not be laundered
  into a failed parse, and a successful parse must not be laundered into a successful index.
* OCR and formula recognition are not given their own budgets here; they run inside the
  parse wave. This module only embeds text that already exists.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sys
import time
import uuid

import psycopg2
from psycopg2.extras import RealDictCursor

from datamind.knowledge import EMBED_MODEL, embedding_model

#: The Qdrant collection the retriever queries (`datamind/knowledge.py::_dense`).
COLLECTION = "datamind_knowledge"

#: The embedding dimension the collection is created with (`ingestion/ingest.py`).
EMBED_DIM = 512

#: The stable error code reported when indexing could not be completed.
INDEX_ERROR_CODE = "UPLOAD_INDEX_FAILED"

#: The `document_assets.status` value that keeps a document out of the retriever's reach.
NON_SEARCHABLE_STATUS = "parsing"

#: The `document_assets.status` value a parsed-but-unapproved upload keeps.
PARSED_STATUS = "parsed"

#: The index states an upload can report. `embedded` is the only one that means the
#: document has chunks *and* vectors; `deferred` means there was no text to index;
#: `failed` means indexing was attempted and did not complete; `superseded` means a newer
#: claim generation took the document over and owns the index.
INDEX_EMBEDDED = "embedded"
INDEX_DEFERRED = "deferred"
INDEX_FAILED = "failed"
INDEX_SUPERSEDED = "superseded"



def _qdrant_url() -> str:
    return os.environ.get("DATAMIND_QDRANT_URL", "http://127.0.0.1:6333")


def contract_blocks(cur, document_id):
    """Read a document's validated contract blocks back, in reading order.

    The blocks are re-read from the database rather than taken from the parse payload so
    that this module indexes **what was stored**, not what was handed to the writer. The
    optional columns (`page_no`, `heading_level`, `table_cells`) are read when the
    database has them and default to `None` when it does not, so a chunk never claims a
    heading level or a page number the store does not hold.
    """
    cur.execute("""SELECT block_id, block_type, text, reading_order, page_no,
                          heading_level, table_cells, formula_latex, ocr_confidence, bbox
                   FROM document_contract_blocks WHERE document_id=%s
                   ORDER BY reading_order, block_id""", (document_id,))
    blocks = []
    for row in cur.fetchall():
        stored = dict(row)
        blocks.append({
            'block_id': stored['block_id'],
            'block_type': stored['block_type'],
            'text': stored['text'] or '',
            'reading_order': stored['reading_order'],
            'page_no': stored['page_no'],
            'heading_level': stored['heading_level'],
            'table_cells': stored['table_cells'],
            'formula_latex': stored['formula_latex'],
            'ocr_confidence': stored['ocr_confidence'],
            'bbox': stored['bbox'],
        })
    return blocks


def chunks_for(document_id, blocks):
    """Cut validated contract blocks into chunks using the ingest chunker's own rules.

    `ingestion/ingest.py::build_chunks` is reused verbatim rather than reimplemented: the
    heading tree, the separate table chunk and the overlap window are already covered by
    `tests/test_ingest_block_identity.py` and `tests/test_rag.py`. A second implementation
    would be a second set of chunking rules — and the retriever's behaviour would depend on
    which one ran.

    The blocks here carry the same field names the chunker expects. A format without a page
    concept yields `page_start`/`page_end` of `None`: the absence of a page, not page 0.
    """
    from .ingest import build_chunks
    return build_chunks(blocks, document_id)


def _points(chunks, vectors, *, document_id, title, collection, origin, generation):
    """Build the Qdrant points, with the same payload the retriever filters on.

    The payload is not decoration: `datamind/knowledge.py::_dense` filters on
    `collection`, `acl` and `embedding_model`, and the citation layer reads `chunk_id`.
    A point missing one of those fields is simply invisible to dense retrieval.
    """
    from qdrant_client.models import PointStruct
    points = []
    for chunk, vector in zip(chunks, vectors):
        vector_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, chunk['chunk_id']))
        chunk['vector_id'] = vector_id
        points.append(PointStruct(id=vector_id, vector=list(vector), payload={
            'document_id': document_id, 'chunk_id': chunk['chunk_id'],
            'chunk_type': chunk['chunk_type'], 'section_path': chunk['section_path'],
            'page_start': chunk['page_start'], 'page_end': chunk['page_end'],
            'acl': ['public'], 'collection': collection, 'document_version': 1,
            'embedding_model': EMBED_MODEL, 'title': title, 'origin': origin,
            'index_generation': generation,
        }))
    return points


def _write_chunks(cur, document_id, chunks, *, quality_score):
    """Replace this document's `chunks` rows. Returns the number of rows written."""
    cur.execute('DELETE FROM chunks WHERE document_id=%s', (document_id,))
    for index, chunk in enumerate(chunks):
        cur.execute("""INSERT INTO chunks(chunk_id, document_id, document_version, chunk_index,
            chunk_type, section_path, page_start, page_end, block_ids,
            text_for_embedding, exact_text, table_json, token_count,
            quality_score, acl, embedding_model, vector_id, content_hash)
            VALUES (%s,%s,1,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (chunk['chunk_id'], document_id, index, chunk['chunk_type'],
                     chunk['section_path'], chunk['page_start'], chunk['page_end'],
                     chunk['block_ids'], chunk['text_for_embedding'], chunk['exact_text'],
                     json.dumps(chunk['table_json'], ensure_ascii=False)
                     if chunk.get('table_json') else None,
                     int(len(chunk['exact_text'] or '') * 0.6), quality_score, ['public'],
                     EMBED_MODEL, chunk['vector_id'],
                     hashlib.sha256((chunk['exact_text'] or '').encode()).hexdigest()))
    return len(chunks)


def _asset(cur, document_id):
    cur.execute("""SELECT document_id, title, collection, origin, status, needs_review,
                          quality_score, acl, parser_version, sha256, quality_detail
                   FROM document_assets WHERE document_id=%s""",
                (document_id,))
    return cur.fetchone()


@contextlib.contextmanager
def _document_index_lock(dsn, document_id, *, timeout_s=15.0):
    """Serialize index writers for one document without an open DB transaction.

    A session advisory lock is automatically released on worker death. Its connection
    uses autocommit, so no row lock or database transaction spans embedding/Qdrant I/O.
    Generation-specific vector identities also protect against late network writes if
    the lock session disconnects while a worker is still alive.
    """
    conn = psycopg2.connect(dsn, connect_timeout=5)
    conn.autocommit = True
    try:
        end = time.monotonic() + max(0.0, timeout_s)
        with conn.cursor() as cur:
            cur.execute("SET statement_timeout='5s'")
            while True:
                cur.execute('SELECT pg_try_advisory_lock(hashtextextended(%s,0))',
                            ('upload-index:' + document_id,))
                if cur.fetchone()[0]:
                    break
                if time.monotonic() >= end:
                    raise TimeoutError('UPLOAD_INDEX_LOCK_TIMEOUT')
                time.sleep(min(.05, max(0.0, end - time.monotonic())))
        yield
    finally:
        conn.close()


def _generation_chunks(chunks, generation):
    """Give each run immutable chunk identities, preventing late vector collisions."""
    for chunk in chunks:
        raw = (generation + ':' + chunk['chunk_id']).encode('utf-8')
        chunk['chunk_id'] = 'chk-' + hashlib.sha256(raw).hexdigest()[:32]


def _claim_current(cur, claim, *, lock=False):
    """Check the committed parse and its pending index belong to the same attempt."""
    attempt = claim.get('attempt')
    if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt < 1:
        return False
    locking = ' FOR UPDATE OF j,c,a NOWAIT' if lock else ''
    cur.execute('''SELECT j.job_id FROM ingest_jobs j
        JOIN ingest_job_claims c ON c.job_id=j.job_id
        JOIN document_assets a ON a.document_id=j.document_id
        WHERE j.job_id=%s AND j.document_id=%s AND j.status IN ('succeeded','partial_failure','failed')
          AND c.attempt=%s AND c.claim_token IS NULL AND a.needs_review=TRUE
          AND a.quality_detail->'index'->>'index_state'='pending'
          AND a.quality_detail->'index'->'attempt'=to_jsonb(%s::int)''' + locking,
        (claim['job_id'], claim['document_id'], attempt, attempt))
    return cur.fetchone() is not None


def _unchanged_asset(cur, document_id, original, *, lock=False):
    """Fence claimless legacy re-indexes against re-upload or approval races."""
    suffix = ' FOR UPDATE NOWAIT' if lock else ''
    cur.execute('''SELECT document_id,title,collection,origin,status,needs_review,
                          quality_score,acl,parser_version,sha256,quality_detail
                   FROM document_assets WHERE document_id=%s''' + suffix, (document_id,))
    current = cur.fetchone()
    return current is not None and dict(current) == dict(original)


def index_document(dsn, document_id, *, deadline_s=None, embedder=None, client=None,
                   claim=None):
    """Index one uploaded document: chunk, embed, and publish under the ordering protocol.

    Returns a report: `{'chunk_count': int, 'index_state': 'embedded'|'deferred'|'failed'
    |'superseded', 'error_code': str|None}`. It never raises for an indexing problem — the
    caller decides how to report it, and a parse that succeeded must not be turned into a
    parse failure.

    **This does not publish the document.** The asset keeps `status='parsed'` and
    `needs_review=TRUE`; only `upload_pipeline.approve` may set `status='indexed'`, and
    only when chunks exist. Indexing therefore never shortens the review gate.

    `embedder` and `client` exist so a test can inject a stub instead of loading the model
    and talking to Qdrant. The default path uses exactly the model and collection the
    retriever uses.

    **Claim generation.** `claim` identifies the committed parse. An early check avoids
    needless embedding publication and a second check under row locks fences the final
    metadata commit. Each attempt uses unique IDs, so even a late network write after
    supersession cannot overwrite a newer attempt's points. Dense retrieval accepts only
    chunks currently visible in PostgreSQL; exact-ID cleanup may leave harmless orphans.

    **stdout.** The bounded child reports its one result as a single JSON object on stdout
    (`datamind.task_budget`). The embedding stack is third-party and does print on some
    paths (`onnxruntime` logs an EP fallback with `print()`), so the whole index call
    redirects stdout to stderr: a diagnostic must never be able to corrupt the result
    channel and turn a successful parse into `TASK_RESULT_INVALID`.
    """
    try:
        with contextlib.redirect_stdout(sys.stderr):
            return _index_document(dsn, document_id, deadline_s=deadline_s,
                                   embedder=embedder, client=client, claim=claim)
    except Exception:
        # The ordering protocol already left the document non-retrievable. Report the
        # failure honestly; never return a partial success.
        return {'chunk_count': 0, 'index_state': INDEX_FAILED,
                'error_code': INDEX_ERROR_CODE}


def _index_document(dsn, document_id, *, deadline_s=None, embedder=None, client=None,
                    claim=None):
    """The body of :func:`index_document`, with stdout already redirected."""
    lock_timeout = min(15.0, deadline_s) if deadline_s is not None else 15.0
    with _document_index_lock(dsn, document_id, timeout_s=lock_timeout):
        with psycopg2.connect(dsn) as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            asset = _asset(cur, document_id)
            if not asset:
                return {'chunk_count': 0, 'index_state': INDEX_FAILED,
                        'error_code': 'UPLOAD_ASSET_MISSING'}
            asset = dict(asset)
            if claim is not None and not _claim_current(cur, claim):
                return {'chunk_count': 0, 'index_state': INDEX_SUPERSEDED, 'error_code': None}
            blocks = contract_blocks(cur, document_id)
            chunks = chunks_for(document_id, blocks) if blocks else []
            if not chunks:
                return {'chunk_count': 0, 'index_state': INDEX_DEFERRED, 'error_code': None}
            # No transaction or row lock is held while embedding or using Qdrant.
            conn.commit()
            model = embedder if embedder is not None else embedding_model()
            vectors = list(model.embed([chunk['text_for_embedding'] for chunk in chunks]))
            if len(vectors) != len(chunks):
                raise ValueError('UPLOAD_EMBEDDING_COUNT_MISMATCH')

            generation = uuid.uuid4().hex
            _generation_chunks(chunks, generation)
            points = _points(chunks, vectors, document_id=document_id,
                             title=asset['title'] or document_id,
                             collection=asset['collection'] or 'demo_kb',
                             origin=asset['origin'] or 'upload', generation=generation)
            # This early fence avoids needless work; the later locked fence remains
            # necessary because a re-upload may race the Qdrant request itself.
            if claim is not None and not _claim_current(cur, claim):
                return {'chunk_count': 0, 'index_state': INDEX_SUPERSEDED, 'error_code': None}
            conn.commit()
            qdrant = client if client is not None else _qdrant_client()
            try:
                ensure_collection(qdrant)
                qdrant.upsert(COLLECTION, points)
                if claim is not None:
                    current = _claim_current(cur, claim, lock=True)
                else:
                    current = _unchanged_asset(cur, document_id, asset, lock=True)
                if not current:
                    # This generation was never published. Never delete by document ID:
                    # another generation may already have installed its own vectors.
                    conn.rollback()
                    cleanup_error = None
                    try:
                        _delete_point_ids(qdrant, [point.id for point in points])
                    except Exception:
                        cleanup_error = 'UPLOAD_INDEX_CLEANUP_FAILED'
                    return {'chunk_count': 0, 'index_state': INDEX_SUPERSEDED,
                            'error_code': None, 'cleanup_error_code': cleanup_error}
                cur.execute('SELECT vector_id FROM chunks WHERE document_id=%s', (document_id,))
                old_ids = [str(row['vector_id']) for row in cur.fetchall() if row['vector_id']]
                written = _write_chunks(cur, document_id, chunks, quality_score=asset['quality_score'])
                conn.commit()
                cleanup_error = None
                try:
                    _delete_point_ids(qdrant, old_ids)
                except Exception:
                    # The active DB generation is already committed and query filtering
                    # excludes these old IDs. Do not lie that the index write failed.
                    cleanup_error = 'UPLOAD_INDEX_CLEANUP_FAILED'
                return {'chunk_count': written, 'index_state': INDEX_EMBEDDED,
                        'error_code': None, 'cleanup_error_code': cleanup_error}
            finally:
                if client is None:
                    qdrant.close()


def _qdrant_client():
    from qdrant_client import QdrantClient
    return QdrantClient(url=_qdrant_url(), timeout=5, trust_env=False)


def _delete_point_ids(qdrant, ids):
    """Remove only the exact known obsolete generation; never delete a document filter."""
    if not ids:
        return
    from qdrant_client.models import PointIdsList
    qdrant.delete(COLLECTION, points_selector=PointIdsList(points=list(ids)), wait=True)


def ensure_collection(qdrant):
    """Create the collection and its payload indexes when they are missing.

    The knowledge-base ingest creates the collection itself; an upload that arrives before
    any ingest has run would otherwise write into a non-existent collection. Creating it
    with the same parameters keeps both paths in one collection.
    """
    from qdrant_client.models import Distance, VectorParams
    if not qdrant.collection_exists(COLLECTION):
        qdrant.create_collection(COLLECTION,
                                 vectors_config=VectorParams(size=EMBED_DIM,
                                                             distance=Distance.COSINE))
    qdrant.create_payload_index(COLLECTION, "document_id", "keyword")
    qdrant.create_payload_index(COLLECTION, "chunk_id", "keyword")
    qdrant.create_payload_index(COLLECTION, "chunk_type", "keyword")
