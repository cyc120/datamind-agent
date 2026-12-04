"""Generation-safe vector publication, in disposable PostgreSQL and local Qdrant."""
import concurrent.futures
import contextlib
import hashlib
import threading
import unittest
import uuid
from unittest.mock import patch

import numpy as np
import psycopg2
from psycopg2 import sql
from psycopg2.extras import Json, RealDictCursor
from qdrant_client import QdrantClient, models

from datamind import knowledge
from ingestion import upload_index


ADMIN_DSN = 'host=127.0.0.1 port=5432 dbname=postgres user=postgres password=datamind_dev connect_timeout=2'


class Embedder:
    def embed(self, texts):
        for _ in texts:
            yield np.array([1.0] + [0.0] * (upload_index.EMBED_DIM - 1))


class BlockingClient:
    def __init__(self, inner, block):
        self.inner, self.block = inner, block
        self.entered, self.release = threading.Event(), threading.Event()

    def upsert(self, *args, **kwargs):
        if self.block == 'upsert':
            self.entered.set()
            if not self.release.wait(8):
                raise TimeoutError('test upsert not released')
        return self.inner.upsert(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.block == 'delete':
            self.entered.set()
            if not self.release.wait(8):
                raise TimeoutError('test delete not released')
        return self.inner.delete(*args, **kwargs)


class VectorFenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.admin = psycopg2.connect(ADMIN_DSN)
            cls.admin.autocommit = True
        except psycopg2.Error:
            raise unittest.SkipTest('local PostgreSQL administrator unavailable')
        cls.name = 'test_vector_' + uuid.uuid4().hex
        try:
            with cls.admin.cursor() as cur:
                cur.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(cls.name)))
        except psycopg2.Error:
            cls.admin.close()
            raise unittest.SkipTest('cannot create disposable test database')
        cls.dsn = f'host=127.0.0.1 port=5432 dbname={cls.name} user=postgres password=datamind_dev'
        try:
            with psycopg2.connect(cls.dsn) as conn, conn.cursor() as cur:
                cur.execute('''CREATE TABLE document_assets (
                  document_id text PRIMARY KEY,title text,collection text,origin text,status text,
                  needs_review boolean,quality_score float,acl text[],parser_version text,sha256 text,quality_detail jsonb);
                  CREATE TABLE ingest_jobs(job_id text PRIMARY KEY,document_id text,status text);
                  CREATE TABLE ingest_job_claims(job_id text PRIMARY KEY,attempt int,claim_token text);
                  CREATE TABLE document_contract_blocks(document_id text,block_id text,block_type text,text text,
                    reading_order int,page_no int,heading_level int,table_cells jsonb,formula_latex text,
                    ocr_confidence float,bbox jsonb);
                  CREATE TABLE chunks(chunk_id text PRIMARY KEY,document_id text,document_version int,chunk_index int,
                    chunk_type text,section_path text[],page_start int,page_end int,block_ids text[],
                    text_for_embedding text,exact_text text,table_json jsonb,token_count int,
                    quality_score float,acl text[],embedding_model text,vector_id uuid,content_hash text);''')
        except Exception:
            with cls.admin.cursor() as cur:
                cur.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(cls.name)))
            cls.admin.close()
            raise

    @classmethod
    def tearDownClass(cls):
        with cls.admin.cursor() as cur:
            cur.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(cls.name)))
        cls.admin.close()

    def setUp(self):
        self.doc = 'doc-' + uuid.uuid4().hex
        self.job = 'job-' + uuid.uuid4().hex
        self.old_id = str(uuid.uuid4())
        self.claim1 = {'job_id': self.job, 'document_id': self.doc, 'attempt': 1}
        self.qdrant = QdrantClient(':memory:')
        self.addCleanup(self.qdrant.close)
        self.qdrant.create_collection(upload_index.COLLECTION,
            vectors_config=models.VectorParams(size=upload_index.EMBED_DIM, distance=models.Distance.COSINE))
        self.qdrant.upsert(upload_index.COLLECTION, [models.PointStruct(id=self.old_id,
            vector=[1.0] + [0.0] * (upload_index.EMBED_DIM - 1),
            payload={'document_id': self.doc, 'chunk_id': 'legacy'})])
        with psycopg2.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute('INSERT INTO document_assets VALUES (%s,%s,%s,%s,%s,true,1,%s,%s,%s,%s)',
                (self.doc, 'test', 'demo_kb', 'upload', 'parsed', ['public'], 'v1', 'a' * 64,
                 Json({'index': {'index_state': 'pending', 'attempt': 1}})))
            cur.execute('INSERT INTO ingest_jobs VALUES (%s,%s,%s)', (self.job, self.doc, 'succeeded'))
            cur.execute('INSERT INTO ingest_job_claims VALUES (%s,1,NULL)', (self.job,))
            cur.execute("INSERT INTO document_contract_blocks VALUES (%s,%s,'paragraph',%s,0,1,NULL,NULL,NULL,NULL,%s)",
                        (self.doc, 'block', 'first generation text', Json([10, 10, 100, 20])))
            cur.execute('INSERT INTO chunks(chunk_id,document_id,vector_id) VALUES (%s,%s,%s)',
                        ('legacy-' + self.doc, self.doc, self.old_id))

    def next_generation(self):
        with psycopg2.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute('UPDATE ingest_job_claims SET attempt=2 WHERE job_id=%s', (self.job,))
            cur.execute('UPDATE document_assets SET quality_detail=%s WHERE document_id=%s',
                        (Json({'index': {'index_state': 'pending', 'attempt': 2}}), self.doc))
            cur.execute("UPDATE document_contract_blocks SET text='second generation text' WHERE document_id=%s",
                        (self.doc,))
        return {'job_id': self.job, 'document_id': self.doc, 'attempt': 2}

    def row(self):
        with psycopg2.connect(self.dsn) as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute('SELECT chunk_id,vector_id,exact_text FROM chunks WHERE document_id=%s', (self.doc,))
            return dict(cur.fetchone())

    def index(self, claim, client):
        return upload_index.index_document(self.dsn, self.doc, claim=claim,
                                           client=client, embedder=Embedder())

    def test_late_old_upsert_cannot_replace_new_generation_after_lock_loss(self):
        blocked = BlockingClient(self.qdrant, 'upsert')
        # Simulate an advisory lock connection disappearing while its request is in
        # flight: identifiers and the final row fence must remain sufficient.
        with patch.object(upload_index, '_document_index_lock', side_effect=lambda *a, **k: contextlib.nullcontext()), \
             patch.object(upload_index, 'ensure_collection'), \
             concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            old = pool.submit(self.index, self.claim1, blocked)
            self.assertTrue(blocked.entered.wait(5))
            claim2 = self.next_generation()
            newer = self.index(claim2, self.qdrant)
            self.assertEqual(newer['index_state'], upload_index.INDEX_EMBEDDED)
            current = self.row()
            blocked.release.set()
            self.assertEqual(old.result(timeout=8)['index_state'], upload_index.INDEX_SUPERSEDED)
        self.assertEqual(self.row(), current)
        self.assertIn('second generation', current['exact_text'])
        self.assertEqual(len(self.qdrant.retrieve(upload_index.COLLECTION, [str(current['vector_id'])])), 1)

    def test_late_cleanup_never_deletes_newer_generation(self):
        blocked = BlockingClient(self.qdrant, 'delete')
        with patch.object(upload_index, '_document_index_lock', side_effect=lambda *a, **k: contextlib.nullcontext()), \
             patch.object(upload_index, 'ensure_collection'), \
             concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            old = pool.submit(self.index, self.claim1, blocked)
            self.assertTrue(blocked.entered.wait(5))  # old DB commit completed; cleanup paused
            claim2 = self.next_generation()
            self.assertEqual(self.index(claim2, self.qdrant)['index_state'], upload_index.INDEX_EMBEDDED)
            current = self.row()
            blocked.release.set()
            self.assertEqual(old.result(timeout=8)['index_state'], upload_index.INDEX_EMBEDDED)
        self.assertEqual(self.row(), current)
        self.assertEqual(len(self.qdrant.retrieve(upload_index.COLLECTION, [str(current['vector_id'])])), 1)

    def test_advisory_lock_serializes_live_index_writers(self):
        with upload_index._document_index_lock(self.dsn, self.doc):
            with self.assertRaises(TimeoutError):
                with upload_index._document_index_lock(self.dsn, self.doc, timeout_s=.1):
                    pass

    def test_claimless_reindex_remains_compatible(self):
        with patch.object(upload_index, 'ensure_collection'):
            result = self.index(None, self.qdrant)
        self.assertEqual(result['index_state'], upload_index.INDEX_EMBEDDED)
        self.assertTrue(self.row()['exact_text'])
        self.assertFalse(self.qdrant.retrieve(upload_index.COLLECTION, [self.old_id]))

    def test_cleanup_failure_does_not_downgrade_committed_new_index(self):
        class CannotDelete(BlockingClient):
            def delete(self, *args, **kwargs):
                raise RuntimeError('cleanup unavailable')
        with patch.object(upload_index, 'ensure_collection'):
            result = self.index(self.claim1, CannotDelete(self.qdrant, None))
        self.assertEqual(result['index_state'], upload_index.INDEX_EMBEDDED)
        self.assertIsNone(result['error_code'])
        self.assertEqual(result['cleanup_error_code'], 'UPLOAD_INDEX_CLEANUP_FAILED')
        self.assertIn('first generation', self.row()['exact_text'])
        self.assertTrue(self.qdrant.retrieve(upload_index.COLLECTION, [self.old_id]))


class DenseFilterTest(unittest.TestCase):
    def test_orphans_do_not_occupy_qdrant_top_k(self):
        q = QdrantClient(':memory:')
        self.addCleanup(q.close)
        q.create_collection(upload_index.COLLECTION,
            vectors_config=models.VectorParams(size=upload_index.EMBED_DIM, distance=models.Distance.COSINE))
        vector = [1.0] + [0.0] * (upload_index.EMBED_DIM - 1)
        def point(chunk, vec):
            return models.PointStruct(id=str(uuid.uuid4()), vector=vec,
                payload={'chunk_id': chunk, 'collection': 'demo_kb', 'acl': ['public'],
                         'embedding_model': knowledge.EMBED_MODEL})
        # Thirty-five closer stale points would crowd the only valid point out if the
        # eligibility filter were applied after Qdrant's top-30 response.
        points = [point('orphan-' + str(i), vector) for i in range(35)]
        points.append(point('current', [.9, .1] + [0.0] * (upload_index.EMBED_DIM - 2)))
        q.upsert(upload_index.COLLECTION, points)
        with patch.object(knowledge, 'embedding_model', return_value=Embedder()), \
             patch('qdrant_client.QdrantClient', return_value=q), \
             patch.object(q, 'close'):
            hits = knowledge.KnowledgeRetriever(mode='hybrid')._dense('test', ['demo_kb'], ['current'])
        self.assertEqual([key for key, _ in hits], ['current'])

    def test_maximum_scope_and_public_acl_are_applied_inside_qdrant(self):
        q = QdrantClient(':memory:')
        self.addCleanup(q.close)
        q.create_collection(upload_index.COLLECTION,
            vectors_config=models.VectorParams(size=upload_index.EMBED_DIM, distance=models.Distance.COSINE))
        vector = [1.0] + [0.0] * (upload_index.EMBED_DIM - 1)
        base = {'collection': 'demo_kb', 'embedding_model': knowledge.EMBED_MODEL}
        q.upsert(upload_index.COLLECTION, [
            models.PointStruct(id=str(uuid.uuid4()), vector=vector,
                payload={**base, 'chunk_id': 'allowed', 'acl': ['public']}),
            models.PointStruct(id=str(uuid.uuid4()), vector=vector,
                payload={**base, 'chunk_id': 'private', 'acl': ['private']}),
        ])
        allowed = ['allowed', 'private'] + [f'missing-{i}' for i in range(knowledge.MAX_SCOPE_CHUNKS - 2)]
        with patch.object(knowledge, 'embedding_model', return_value=Embedder()), \
             patch('qdrant_client.QdrantClient', return_value=q), patch.object(q, 'close'):
            hits = knowledge.KnowledgeRetriever(mode='hybrid')._dense('test', ['demo_kb'], allowed)
        self.assertEqual([key for key, _ in hits], ['allowed'])


if __name__ == '__main__':
    unittest.main()
