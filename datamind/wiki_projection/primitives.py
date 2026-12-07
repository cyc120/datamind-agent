"""Wiki projection primitives: DSNs, ID formats, vocabularies, digests, and type normalization."""
from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
import unicodedata
from decimal import Decimal, InvalidOperation

from ..common.db import (
    DEFAULT_META_READ_DSN as DEFAULT_READ_DSN,
    DEFAULT_META_WRITE_DSN as DEFAULT_WRITE_DSN,
    meta_read_dsn,
    meta_write_dsn,
)
from ..common.errors import canonical_json as _common_canonical_json, sha256_text
from ..display_labels import CLAIM_TEXT_ZH, localize_enum_tokens

PROJECTION_VERSION = 'wiki-projection-v1'
DERIVATION_RULE_VERSION = 'wiki-derive-v1'

def write_dsn() -> str:
    """DSN for the Wiki tables (owner ``datamind_app``, the role ``db/migrate.py`` runs as)."""
    return meta_write_dsn(env_keys=('DATAMIND_WIKI_WRITE_DSN',))


def read_dsn() -> str:
    """DSN for reading the evidence tables (``readonly_user``, which may SELECT 43 tables)."""
    return meta_read_dsn(env_keys=('DATAMIND_WIKI_READ_DSN',))


# ---------------------------------------------------------------- id formats (WIKI_API.md 1)
#
# The migration constrains every id with a regular expression, so these are not decoration:
# ``wiki_relations.src_id ~ '^(wiki|wassert|wev)-[0-9a-f]{24}$'`` alone refuses a single wrong
# character. One table of patterns, used by both :func:`allocate_id` and :func:`validate_id`.
ID_PREFIXES = {
    'entry': 'wiki', 'revision': 'wrev', 'evidence_ref': 'wev', 'provenance_link': 'wprov',
    'relation': 'wrel', 'review_event': 'wevt', 'build_job': 'wjob', 'space': 'wsp',
    'assertion': 'wassert',
}
ID_PATTERNS = {kind: re.compile('^%s-[0-9a-f]{24}$' % prefix) for kind, prefix in ID_PREFIXES.items()}
HEX64 = re.compile('^[a-f0-9]{64}$')
RELATION_ENDPOINT = re.compile('^(wiki|wassert|wev)-[0-9a-f]{24}$')
#: ``wiki_relations.raw_type`` is ``VARCHAR(32)``; a longer raw value has to be clipped or the
#: insert fails. The clip is recorded in ``basis`` so nothing is lost silently.
RAW_TYPE_MAX = 32

# ---------------------------------------------------------------- vocabularies (WIKI_DOMAIN.md 3)
#
# The union of ``evidence_graph.py:30-31`` (new) and ``db/migrations/019_evidence_graph.sql:86-89``
# (legacy, which is where ``derived_from`` / ``retrieved_from`` come from). ``supports`` is in both;
# it is one word with one meaning, not two.
NEW_EDGE_TYPES = ('entity_match', 'version_scope', 'unit_equivalent', 'time_overlap', 'supports',
                  'conflicts')
LEGACY_EDGE_TYPES = ('derived_from', 'retrieved_from', 'maps_to', 'contradicts', 'verified_by',
                     'repaired_from', 'resolved_by')
EDGE_TYPE_VOCABULARY = NEW_EDGE_TYPES + LEGACY_EDGE_TYPES

#: WIKI_DOMAIN.md 3.2 #1-#13: the 13 relation types that come from an existing edge. They keep
#: ``origin='projected'`` and the original word in ``raw_type``. ``contradicts`` is projected *as*
#: ``conflicts`` (3.3) with ``contradicts`` preserved in ``raw_type``.
PROJECTED_RELATION_TYPES = frozenset((
    'entity_match', 'version_scope', 'unit_equivalent', 'time_overlap', 'supports', 'conflicts',
    'derived_from', 'retrieved_from', 'maps_to', 'contradicts', 'verified_by', 'repaired_from',
    'resolved_by'))

#: WIKI_DOMAIN.md 3.2 #14-#21: the eight derived relation types. They come from no edge at all, so
#: ``raw_type`` must be NULL and they must be ``origin='wiki_derived'`` with a derivation record.
DERIVED_RELATION_TYPES = frozenset((
    'measures', 'applies_to', 'scoped_by', 'threshold_of', 'about', 'justified_by', 'supersedes',
    'restates'))

ALL_RELATION_TYPES = PROJECTED_RELATION_TYPES | DERIVED_RELATION_TYPES

#: WIKI_DOMAIN.md 3.2: undirected types. ``wiki_relations`` stores these in canonical endpoint
#: order and the migration's CHECK spells the same five out.
SYMMETRIC_RELATION_TYPES = frozenset(
    ('entity_match', 'unit_equivalent', 'time_overlap', 'conflicts', 'contradicts'))

#: WIKI_DOMAIN.md 3.3: the two words with one meaning. The projection always emits ``conflicts``.
RELATION_RAW_ALIASES = {'contradicts': 'conflicts'}

UNSUPPORTED_TYPE_REASON = 'TYPE_NOT_IN_WIKI_VOCABULARY'

#: WIKI_API.md 6.4: the reason codes for a provenance gap. ``recoverable`` is false for all of
#: them -- a field that was never persisted cannot be recovered by inference.
REASON_EDGE_COLUMNS_ABSENT = 'EDGE_COLUMNS_ABSENT_IN_DEPLOYED_SCHEMA'
REASON_NODE_BINDING_NOT_PERSISTED = 'NODE_BINDING_NOT_PERSISTED'
REASON_SOURCE_SNAPSHOT_ABSENT = 'SOURCE_SNAPSHOT_ABSENT'
REASON_TRACE_EVENT_PRUNED = 'TRACE_EVENT_PRUNED'
REASON_REVISION_PREDATES_PROJECTION = 'REVISION_PREDATES_PROJECTION'

#: The three edge columns migration 019 declares and the deployed table does not have. Read from
#: ``information_schema`` by :func:`missing_edge_columns` when a caller wants to prove it live;
#: hard-coded here only as the documented expectation.
MISSING_EDGE_FIELDS = ('edge.evidence', 'edge.binding_type', 'edge.confidence')

#: WIKI_API.md 7.4: how a raw resolution value is normalised. ``CONFLICT_UNRESOLVED`` is the
#: in-memory spelling of ``evidence_graph.detect_conflicts``.
RESOLUTION_NORMALIZATION = {
    'CONFLICT_UNRESOLVED': 'unresolved',
    'unresolved': 'unresolved',
    'needs_review': 'needs_review',
    'resolved_equivalent': 'resolved_equivalent',
    'resolved_by_registered_authority': 'resolved_by_authority',
    'resolved_by_authority': 'resolved_by_authority',
}
#: Only ``unresolved`` means "undecided conflict". ``needs_review`` and ``resolved_equivalent``
#: both mean "there is a difference record but it is not an adjudicated contradiction" -- reading
#: them as unresolved is the mistake WIKI_DOMAIN.md 1.4 warns about by name.
UNRESOLVED_RESOLUTION = 'unresolved'

CONFLICT_PATH_INDUSTRIAL = 'industrial_table'
CONFLICT_PATH_CROSS_SOURCE = 'cross_source_trace'

#: The four entry types of WIKI_DOMAIN.md 2, matching ``wiki_entries.entry_type``'s CHECK.
ENTRY_TYPES = ('business_entity', 'metric', 'norm', 'conclusion')

# ---------------------------------------------------------------- node type adaptation (3.4)
#
# Requirement document section 41 / WIKI_DOMAIN.md 3.4 rules 1-5: an unknown type keeps its raw
# value, gets ``supported=false`` and the reason ``TYPE_NOT_IN_WIKI_VOCABULARY``, is still shown,
# and never takes part in the derivation of the eight Wiki-derived relations (3.4 rule 4).
#
# ``node_type_norm`` is the Wiki-recognised form of a raw node type. For the four closed-set
# vocabulary words of ``evidence_graph.py:29`` it IS the raw word, because
# ``datamind/cross_source.py:308-309`` really does write ``measurement`` / ``sql_row`` into
# ``evidence_nodes.node_type`` when a cross-source run persists its graph.
NODE_TYPE_NORMALIZATION = {
    # closed vocabulary (evidence_graph.py:29) -- already the Wiki spelling
    'sql_row': 'sql_row',
    'doc_block': 'doc_block',
    'measurement': 'measurement',
    'spec_clause': 'spec_clause',
    # the nine node types that actually exist in this database (2760 rows, zero closed-set rows)
    'Claim': 'claim',
    'SQLQuery': 'sql_query',
    'SQLRow': 'sql_row',
    'Chunk': 'doc_block',
    'Document': 'document',
    'DocumentFact': 'document_fact',
    'VerificationCheck': 'verification_check',
    'ConflictRecord': 'conflict_record',
    'AuthorityRule': 'authority_rule',
}

#: Which entry type (WIKI_DOMAIN.md 2) a node type feeds, when it feeds one at all. A node type
#: absent from this table produces an evidence reference but no entry -- ``document`` and
#: ``doc_block`` are evidence carriers, ``sql_query`` / ``verification_check`` are provenance, and
#: ``conflict_record`` is already the unified conflict object. Inventing an entry for them would
#: mean inventing a business key.
NODE_TYPE_ENTRY_TYPES = {
    'measurement': 'metric',
    'document_fact': 'metric',   # provisional: 'requirement' fact_kind is a norm, see below
    'claim': 'conclusion',
}
#: ``DocumentFact.payload.fact_kind`` splits the industrial facts in two (315 ``measurement``,
#: 70 ``requirement``) and WIKI_DOMAIN.md 2.3 says the requirement half is a ``norm``.
FACT_KIND_ENTRY_TYPES = {'measurement': 'metric', 'requirement': 'norm'}

#: WIKI_DOMAIN.md 4.2: which payload field carries the source snapshot for each node type, in
#: ``COALESCE`` order. The document half is mandatory because ``document_sha256`` and
#: ``source_sha256`` are mutually exclusive in this database (186 vs 35 rows, never both).
SOURCE_SHA_FIELDS = {
    'document': ('document_sha256', 'source_sha256'),
    'doc_block': ('document_sha256', 'source_sha256'),
    'document_fact': ('source_sha256', 'document_sha256'),
    'sql_row': ('source_sha256', 'evidence_sha256', 'source_snapshot_id'),
    'measurement': ('source_sha256', 'evidence_sha256', 'source_snapshot_id'),
    'sql_query': ('source_sha256', 'evidence_sha256', 'source_snapshot_id'),
    'spec_clause': ('source_sha256', 'document_sha256'),
}

#: WIKI_DOMAIN.md 4.2 ``source_kind``: 'doc' for the document half, 'sql' for the data half.
SQL_NODE_TYPES = frozenset(('sql_row', 'measurement', 'sql_query'))
DOC_NODE_TYPES = frozenset(('doc_block', 'document', 'document_fact', 'spec_clause'))

#: The locator kinds the migration allows.
LOCATOR_KINDS = ('sql_record', 'sql_aggregate', 'pdf_region', 'text_span')

#: Which payload field each node type names its record with, in order. ``measurement_id`` first
#: because it is the named record WIKI_DOMAIN.md 4.3 compares on.
RECORD_ID_FIELDS = ('measurement_id', 'row_id', 'record_id', 'fact_id', 'block_id', 'chunk_id')


class ProjectionError(ValueError):
    """A projection input that cannot be projected without inventing a value.

    ``code`` is stable so the build layer can map it onto a ``WIKI_*`` error code instead of
    turning it into a 500.
    """

    def __init__(self, code: str, detail: str = ''):
        super().__init__(code + (':' + detail if detail else ''))
        self.code = code
        self.detail = detail


# ================================================================ primitives

def canonical_json(payload) -> str:
    """The one serialisation used for every fingerprint and for ``payload_sha256``.

    Same recipe as ``evidence_graph.py:63-65`` (sorted keys, no whitespace, non-ASCII kept
    verbatim, ``default=str`` so a live ``Decimal`` / ``datetime`` still serialises), so a
    fingerprint computed here over the same object equals one computed there.
    """
    return _common_canonical_json(payload, allow_nan=True, default=str)


def digest64(payload) -> str:
    """Bare lowercase sha256 hex -- no ``sha256:`` prefix; the API layer adds that (WIKI_API.md 1)."""
    return sha256_text(canonical_json(payload))


def allocate_id(kind: str, *, seed=None) -> str:
    """A contract-shaped id: ``<prefix>-`` + 24 hex.

    ``seed`` makes the id reproducible (tests, and any caller that wants a deterministic
    projection of a frozen fixture). Without a seed the id is freshly allocated, which is what
    WIKI_DOMAIN.md 4.1 means by "allocated, not derivable" for ``entry_id``: identity is carried
    by ``business_key``, never by the id.
    """
    if kind not in ID_PREFIXES:
        raise ProjectionError('WIKI_ID_KIND_UNKNOWN', str(kind))
    hex24 = (hashlib.sha256(str(seed).encode('utf-8')).hexdigest() if seed is not None
             else uuid.uuid4().hex)[:24]
    return '%s-%s' % (ID_PREFIXES[kind], hex24)


def validate_id(kind: str, value) -> bool:
    """True when ``value`` satisfies the migration's CHECK for this id kind."""
    pattern = ID_PATTERNS.get(kind)
    return bool(pattern and isinstance(value, str) and pattern.match(value))


def jsonb_absent(value) -> bool:
    """True when a JSONB value was never supplied -- SQL NULL, JSON ``null``, or an empty string.

    This is the ``selected_fact_ref`` trap of ``db/migrations/021_wiki_knowledge.sql:69-77``: 175
    of 175 rows store the JSON literal ``null``, so ``IS NOT NULL`` matches every one of them. The
    JSON ``null`` arrives from psycopg2 either as Python ``None`` or as the *string* ``'null'``
    depending on how the column was read, so both spellings are refused here. An empty collection
    counts as unsupplied too: an empty conflict side is not a side.
    """
    if value is None:
        return True
    if isinstance(value, str) and value.strip() in ('', 'null'):
        return True
    if isinstance(value, (list, tuple, dict)) and len(value) == 0:
        return True
    return False


def jsonb_present(value) -> bool:
    """The exact negation of :func:`jsonb_absent`. Read every JSONB column through one of these."""
    return not jsonb_absent(value)


def unsupported_node_type(raw_type) -> dict:
    """The verdict object for a node type Wiki does not recognise (WIKI_DOMAIN.md 3.4 rules 3/5)."""
    return {'raw_type': raw_type, 'node_type': None, 'supported': False,
            'unsupported_reason': UNSUPPORTED_TYPE_REASON}


def normalize_node_type(raw_type) -> dict:
    """Map a raw ``evidence_nodes.node_type`` onto the Wiki spelling, or refuse to.

    Returns ``{'raw_type', 'node_type', 'supported', 'unsupported_reason'}``. ``raw_type`` is
    always the original value (3.4 rule 1); ``node_type`` is ``None`` exactly when
    ``supported`` is false, mirroring the migration's ``supported = (relation_type IS NOT NULL)``
    discipline.
    """
    raw = '' if raw_type is None else str(raw_type)
    normalized = NODE_TYPE_NORMALIZATION.get(raw)
    if normalized is None:
        return unsupported_node_type(raw)
    return {'raw_type': raw, 'node_type': normalized, 'supported': True,
            'unsupported_reason': None}


def raw_node_types_for(raw_types) -> list:
    """``wiki_evidence_refs.raw_node_types``.

    The migration requires a non-empty array with no blank element whenever ``supported`` is
    false, so a blank raw type becomes the explicit ``'<unknown>'`` marker rather than an empty
    string (an empty element would fail ``CHECK (NOT ('' = ANY (raw_node_types)))``).
    """
    values = [raw_types] if isinstance(raw_types, str) else list(raw_types or [])
    cleaned = [str(value) for value in values if value is not None and str(value).strip()]
    return cleaned or ['<unknown>']


