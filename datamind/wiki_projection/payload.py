"""Wiki projection payload extraction, locator construction, and provenance_incomplete markers."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
import json
import re

from .primitives import (
    DOC_NODE_TYPES,
    HEX64,
    MISSING_EDGE_FIELDS,
    REASON_EDGE_COLUMNS_ABSENT,
    REASON_NODE_BINDING_NOT_PERSISTED,
    REASON_SOURCE_SNAPSHOT_ABSENT,
    RECORD_ID_FIELDS,
    SOURCE_SHA_FIELDS,
    SQL_NODE_TYPES,
    digest64,
)

# ================================================================ payload reading helpers
#
# The real field names, from frontend/src/components/stargraph/NodeDetail.vue:22-46. Nothing here
# guesses a key: a missing key yields None and the caller records the gap.

def node_payload(node) -> dict:
    """The node's ``payload`` as a plain dict, tolerating a raw ``evidence_nodes`` row."""
    if node is None:
        return {}
    if isinstance(node, dict):
        payload = node.get('payload')
        return payload if isinstance(payload, dict) else {}
    payload = getattr(node, 'payload', None)
    return payload if isinstance(payload, dict) else {}


def payload_binding(payload: dict) -> dict | None:
    """``payload.binding`` when the cross-source writer stored one.

    Measured: **zero** of 2760 nodes carry this key (WIKI_API.md 12.2), so a projection that finds
    None must say ``NODE_BINDING_NOT_PERSISTED`` rather than fall back to a guess.
    """
    binding = payload.get('binding') if isinstance(payload, dict) else None
    return binding if isinstance(binding, dict) else None


def _first_present(mapping: dict, keys) -> tuple:
    """``(key, value)`` of the first key present with a non-empty value, else ``(None, None)``."""
    for key in keys:
        value = mapping.get(key)
        if value is not None and str(value).strip() != '':
            return key, value
    return None, None


def source_snapshot(payload: dict, node_type: str | None) -> tuple:
    """``(source_sha256, field_used)`` for a node, ``(None, None)`` when no snapshot is named.

    WIKI_DOMAIN.md 4.2 rule 1 fixes the field order and requires the document half to be
    ``COALESCE(document_sha256, source_sha256)``: the two are mutually exclusive in this database,
    so reading only one would silently degrade 186 or 35 nodes to run-scoped identity.
    """
    payload = payload if isinstance(payload, dict) else {}
    for key in SOURCE_SHA_FIELDS.get(node_type or '', ()):  # type: ignore[arg-type]
        value = payload.get(key)
        if value is not None and str(value).strip():
            return str(value), key
    # The cross-source writer puts ``source_sha256`` on the node and ALSO in its binding.
    binding = payload_binding(payload)
    if binding and str(binding.get('source_sha256') or '').strip():
        return str(binding['source_sha256']), 'binding.source_sha256'
    return None, None


def source_ref_for(payload: dict, node_type: str | None = None, ref_key=None) -> str | None:
    """``source_ref`` of WIKI_DOMAIN.md 4.2: the ``source_id`` (SQL) or the ``document_id`` (doc).

    Returns ``None`` -- never a fabricated value -- for the node types that genuinely do not name
    a source of their own (``claim``, ``verification_check``): a claim's source is the run, and
    that is what ``wiki_provenance_links.run_id`` is for.
    """
    payload = payload if isinstance(payload, dict) else {}
    _, value = _first_present(payload, ('source_ref', 'document_id', 'source_id'))
    if value is not None:
        return str(value)
    binding = payload_binding(payload)
    if binding and str(binding.get('source_ref') or '').strip():
        return str(binding['source_ref'])
    return None


def source_kind_for(payload: dict, node_type: str | None) -> str | None:
    """``'sql'`` / ``'doc'``, or ``None`` when the node type does not say.

    A payload that declares ``source_kind`` wins (the cross-source writer always sets it); then
    the node type decides (WIKI_DOMAIN.md 4.2's table). A node that names neither gets ``None``
    and the caller has to report ``SOURCE_SNAPSHOT_ABSENT`` instead of picking a side.
    """
    payload = payload if isinstance(payload, dict) else {}
    declared = str(payload.get('source_kind') or '').strip().lower()
    if declared in ('sql', 'doc'):
        return declared
    if node_type in SQL_NODE_TYPES:
        return 'sql'
    if node_type in DOC_NODE_TYPES:
        return 'doc'
    return None


def record_id_for(payload: dict, node_type: str | None, ref_key=None) -> str | None:
    """The named record this node speaks about (``evidence_graph.record_scope`` semantics).

    ``measurement_id`` first, then the other real ids; failing all of them a SQL-side node falls
    back to its ``ref_key`` (which *is* its row identity, ``evidence_graph.py:360-361``), and a
    document-side node stays ``None`` rather than borrowing the document id.
    """
    payload = payload if isinstance(payload, dict) else {}
    key, value = _first_present(payload, RECORD_ID_FIELDS)
    if value is not None:
        return str(value)
    if node_type in SQL_NODE_TYPES and ref_key is not None and str(ref_key).strip():
        return str(ref_key)
    return None


def value_of(payload: dict) -> str | None:
    """The comparable value of a node as a decimal string, or ``None``.

    Reads ``value`` then ``normalized_value``; a live SQL row carries ``Decimal`` and the JP
    convention is a stringified decimal, so everything is stringified here and never floated.
    """
    payload = payload if isinstance(payload, dict) else {}
    _, raw = _first_present(payload, ('value', 'normalized_value'))
    if raw is None:
        return None
    try:
        number = Decimal(str(raw))
    except (InvalidOperation, ArithmeticError, ValueError):
        return None
    return format(number, 'f') if number.is_finite() else None


def unit_of(payload: dict) -> str | None:
    """The node's unit, preferring the raw one (``raw_unit`` is what the document wrote)."""
    payload = payload if isinstance(payload, dict) else {}
    _, raw = _first_present(payload, ('unit', 'raw_unit', 'normalized_unit'))
    return None if raw is None else str(raw)


def excerpt_of(payload: dict, node_type: str | None) -> str:
    """The quotable source text, or ``''``.

    WIKI_API.md 11.4: 5 retrieved chunks in ``run-28ebd0921f8f43a5`` have an empty ``quote``. Empty
    means empty -- neighbouring text or a summary must never be substituted, so this returns the
    empty string and the caller keeps it visible.
    """
    payload = payload if isinstance(payload, dict) else {}
    if node_type == 'doc_block':
        _, quote = _first_present(payload, ('quote', 'text', 'excerpt'))
        return '' if quote is None else str(quote)
    if node_type == 'document_fact':
        raw = payload.get('raw_value')
        unit = payload.get('raw_unit')
        if raw in (None, ''):
            return ''
        return ('%s %s' % (raw, unit)).strip() if unit else str(raw)
    if node_type == 'measurement':
        value, unit = payload.get('value'), payload.get('unit')
        if value in (None, ''):
            return ''
        return ('%s %s' % (value, unit)).strip() if unit else str(value)
    if node_type == 'document':
        _, title = _first_present(payload, ('title',))
        return '' if title is None else str(title)
    _, text = _first_present(payload, ('text',))
    return '' if text is None else str(text)


# ================================================================ locator (WIKI_DOMAIN.md 4.2)

def _bbox_of(payload: dict) -> list | None:
    """The first usable bbox: ``locators[0].locator.bbox``, ``source_blocks[0].bbox``, ``bbox``."""
    for entry in payload.get('locators') or []:
        if isinstance(entry, dict):
            locator = entry.get('locator')
            if isinstance(locator, dict) and isinstance(locator.get('bbox'), list):
                return locator['bbox']
    for block in payload.get('source_blocks') or []:
        if isinstance(block, dict) and isinstance(block.get('bbox'), list):
            return block['bbox']
    for ref in payload.get('evidence_refs') or []:
        if isinstance(ref, dict) and isinstance(ref.get('bbox'), list):
            return ref['bbox']
    bbox = payload.get('bbox')
    return bbox if isinstance(bbox, list) else None


def _page_of(payload: dict) -> int | None:
    for entry in payload.get('locators') or []:
        if isinstance(entry, dict):
            locator = entry.get('locator')
            if isinstance(locator, dict) and locator.get('page_no') is not None:
                return locator['page_no']
    for source in (payload, ) + tuple(
            block for block in (payload.get('source_blocks') or []) if isinstance(block, dict)):
        for key in ('page_no', 'page_start'):
            if source.get(key) is not None:
                return source[key]
    for ref in payload.get('evidence_refs') or []:
        if isinstance(ref, dict) and ref.get('page_no') is not None:
            return ref['page_no']
    return None


def _block_of(payload: dict) -> str | None:
    for entry in payload.get('locators') or []:
        if isinstance(entry, dict) and str(entry.get('block_id') or '').strip():
            return str(entry['block_id'])
    for block in payload.get('source_blocks') or []:
        if isinstance(block, dict) and str(block.get('block_id') or '').strip():
            return str(block['block_id'])
    for ref in payload.get('evidence_refs') or []:
        if isinstance(ref, dict) and str(ref.get('block_id') or '').strip():
            return str(ref['block_id'])
    _, value = _first_present(payload, ('block_id',))
    return None if value is None else str(value)


def locator_for(payload: dict, node_type: str | None, source_ref=None,
                ref_key=None) -> tuple:
    """``(locator_kind, locator)`` for a node, or ``(None, None)`` when it cannot be built.

    The migration's per-kind CHECKs are the reason this is not a free-form dict:

    * ``pdf_region`` requires ``page_no`` **and** ``bbox`` **and** ``block_id``;
    * ``text_span`` requires ``block_id``;
    * ``sql_record`` / ``sql_aggregate`` require ``sql_hash``.

    A node that names only part of a PDF region therefore projects as ``text_span`` -- the truth
    about what is known -- instead of a ``pdf_region`` that would fail the insert. Returning
    ``(None, None)`` is the honest outcome when not even one of those keys exists, and the caller
    reports ``WIKI_LOCATOR_UNAVAILABLE``.
    """
    payload = payload if isinstance(payload, dict) else {}
    kind = str(payload.get('locator_kind') or '').strip()
    sql_hash = str(payload.get('sql_hash') or '').strip() or (
        '' if ref_key is None else str(ref_key).strip())
    if node_type in SQL_NODE_TYPES:
        if sql_hash:
            nested = isinstance(payload.get('rows'), list)
            _, row_count = _first_present(payload, ('row_count',))
            named_record = payload.get('measurement_id') not in (None, '')
            # A nested {columns, rows} payload is an aggregate result; a flat named row is a
            # record. WIKI_DOMAIN.md 4.2's locator_kind table draws exactly this line.
            locator_kind = 'sql_record' if named_record else (
                'sql_aggregate' if (nested or row_count is not None) else 'sql_record')
            locator = {'sql_hash': sql_hash}
            for key in ('row_count', 'columns', 'source_snapshot_id', 'source_id'):
                value = payload.get(key)
                if value not in (None, '', []):
                    locator[key] = value
            if payload.get('measurement_id') not in (None, ''):
                locator['measurement_id'] = payload['measurement_id']
            elif payload.get('ref') not in (None, ''):
                locator['ref'] = payload['ref']
            return locator_kind, locator
        return None, None
    if node_type in ('document_fact', ) or kind == 'pdf_region' or node_type == 'document':
        page, bbox, block = _page_of(payload), _bbox_of(payload), _block_of(payload)
        if page is not None and bbox is not None and block is not None:
            locator = {'page_no': page, 'bbox': bbox, 'block_id': block}
            for key in ('document_id', 'source_revision', 'contract_version', 'coordinate_system',
                        'unit'):
                value = payload.get(key)
                if value not in (None, '', []):
                    locator[key] = value
            return 'pdf_region', locator
        if block is not None:
            locator = {'block_id': block}
            if page is not None:
                locator['page_no'] = page
            if bbox is not None:
                locator['bbox'] = bbox
            if source_ref is not None:
                locator['document_id'] = source_ref
            return 'text_span', locator
        return None, None
    if node_type == 'doc_block':
        page, bbox, block = _page_of(payload), _bbox_of(payload), _block_of(payload)
        if page is not None and bbox is not None and block is not None:
            locator = {'page_no': page, 'bbox': bbox, 'block_id': block}
            for key in ('document_id', 'page_start', 'page_end', 'section_path', 'contract_version',
                        'content_hash', 'parser_version'):
                value = payload.get(key)
                if value not in (None, '', []):
                    locator[key] = value
            return 'pdf_region', locator
        if block is not None:
            locator = {'block_id': block}
            if page is not None:
                locator['page_no'] = page
            if source_ref is not None:
                locator['document_id'] = source_ref
            return 'text_span', locator
        return None, None
    return None, None


def record_sha256_for(payload: dict, node_type: str | None, excerpt: str = '') -> str:
    """``record_sha256``: the content digest of the record itself.

    Preference order is the source's own digest (``content_hash`` for a parsed block,
    ``payload_sha256`` for an industrial fact) and only then a digest computed over the payload.
    A computed digest is a digest of *what was persisted*, not a claim that it is the source's
    own -- and it is stable, which is what the fingerprint needs.
    """
    payload = payload if isinstance(payload, dict) else {}
    for key in ('content_hash', 'payload_sha256', 'document_sha256', 'source_sha256'):
        value = payload.get(key)
        if value is None:
            continue
        text = str(value).strip().lower()
        if HEX64.match(text):
            return text
    if excerpt:
        return digest64({'excerpt': excerpt})
    return digest64({'payload': payload})



# ================================================================ provenance_incomplete (API 6)

def provenance_incomplete(*, applies: bool, missing_fields=(), reason_code=None,
                          detected_at=None) -> dict:
    """The ``provenance_incomplete`` object of WIKI_API.md 6.4.

    ``applies=false`` is ``{"applies": false}`` and nothing else: the migration makes this column
    ``NOT NULL`` and requires an object carrying ``applies``, and it explicitly contrasts it with
    ``conflict_records.selected_fact_ref`` by forbidding the JSON ``null`` literal here. So
    "nothing is missing" is a *stated* false, never an absent value.

    ``recoverable`` is false for every reason code in 6.4: a field that was never persisted cannot
    be inferred back, and the whole point of the marker is that guessing is forbidden.
    """
    if not applies:
        return {'applies': False}
    payload = {'applies': True, 'missing_fields': sorted(set(missing_fields)),
               'reason_code': reason_code, 'recoverable': False}
    if detected_at is not None:
        payload['detected_at'] = detected_at
    return payload


def edge_provenance_incomplete(*, detected_at=None) -> dict:
    """The marker every projected relation carries: the deployed ``evidence_edges`` has 6 columns.

    Measured: ``edge_id | run_id | src_evidence_id | dst_evidence_id | edge_type | weight``. The
    justification, the binding type and the confidence that migration 019 declares and
    ``evidence_graph.py:215-225`` accepts in memory are **not there**, so any field that depends
    on them is missing and stays missing.
    """
    return provenance_incomplete(applies=True, missing_fields=MISSING_EDGE_FIELDS,
                                 reason_code=REASON_EDGE_COLUMNS_ABSENT, detected_at=detected_at)


def node_provenance_incomplete(payload: dict, *, node_type=None, detected_at=None) -> dict:
    """The marker for one evidence node: an absent binding, an absent snapshot, or both."""
    payload = payload if isinstance(payload, dict) else {}
    missing, reasons = [], []
    if payload_binding(payload) is None:
        missing.append('node.binding')
        reasons.append(REASON_NODE_BINDING_NOT_PERSISTED)
    snapshot, _ = source_snapshot(payload, node_type)
    if snapshot is None:
        missing.append('node.source_sha256')
        reasons.append(REASON_SOURCE_SNAPSHOT_ABSENT)
    if not missing:
        return provenance_incomplete(applies=False)
    # One reason code per marker (the response shape is a single object), so the first gap in
    # contract order wins and every gap is still listed in missing_fields.
    return provenance_incomplete(applies=True, missing_fields=missing, reason_code=reasons[0],
                                 detected_at=detected_at)


def missing_edge_columns(column_names) -> list:
    """Which of migration 019's three edge metadata columns a live ``evidence_edges`` lacks.

    The projection must work on the narrow deployed shape (WIKI_API.md 10 constraint 6), so this
    is how a caller proves *at runtime* that ``provenance_incomplete`` applies instead of trusting
    the module's constant.
    """
    present = {str(name) for name in column_names or ()}
    return [field.split('.', 1)[1] for field in MISSING_EDGE_FIELDS
            if field.split('.', 1)[1] not in present]


