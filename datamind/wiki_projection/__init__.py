"""Wiki knowledge graph P2: the projection / adaptation layer.

This module turns the *existing* evidence tables into the shapes the eight ``wiki_*`` tables of
``db/migrations/021_wiki_knowledge.sql`` demand, without writing anything and without inventing
anything. It is pure: every function takes rows (or payloads) and returns a dict or a dataclass,
so the whole layer is testable without a database.

The three contracts it implements are, in priority order, ``docs/WIKI_DOMAIN.md`` (identity rules
of section 4, relation vocabulary of sections 3.2-3.5, the two conflict paths of 3.5),
``docs/WIKI_API.md`` (the ``provenance_incomplete`` semantics of section 6, the unified conflict
object of 7.4, the field names actually rendered) and the migration above (the real CHECK
constraints: id formats, closed vocabularies, ``run_scoped = (source_sha256 IS NULL)``,
``supported = (relation_type IS NOT NULL)``, ``supported = (unsupported_reason IS NULL)``).

WHAT IS PROJECTED, AND FROM WHERE
---------------------------------
``evidence_nodes`` has six columns in the deployed database (``evidence_id``, ``run_id``,
``node_type``, ``ref_key``, ``payload``, ``created_at``) -- the migration's ``source_sha256`` /
``version`` / ``unit`` / ``time_scope`` / ``binding`` columns do **not** exist there. Everything
therefore has to come out of ``payload``, whose real key names are taken from
``frontend/src/components/stargraph/NodeDetail.vue`` (the one place that already handles all nine
node types). Two writers with different payload shapes exist for the same node types:

* the industrial writer (``datamind/agent.py::_record_industrial_evidence``) -- ``SQLRow`` is a
  *flat* row (``part_id`` / ``batch_id`` / ``measurement_id`` / ``operation_no`` / ``metric`` /
  ``value`` / ``unit`` / ``measured_at`` / ``method`` / ``quality_id`` / ``report_id``);
* the SQL writer (``datamind/agent.py::_record_evidence``) -- ``SQLRow`` is ``{columns, rows,
  row_count}``. Both are live (350 flat rows, 94 nested ones), so both are projected.

``evidence_edges`` has six columns too (``edge_id``, ``run_id``, ``src_evidence_id``,
``dst_evidence_id``, ``edge_type``, ``weight``): the justification, the binding type and the
confidence of an edge were **never persisted**. That is exactly what
:data:`MISSING_EDGE_FIELDS` records, and why every projected relation carries
``provenance_incomplete`` with ``applies: true`` -- guessing them back is forbidden
(``docs/WIKI_API.md`` section 6.3 rule 2).

THE TWO CONFLICT PATHS
----------------------
``docs/WIKI_DOMAIN.md`` section 3.5: the industrial path writes the ``conflict_records`` table
(175 rows live) and the cross-source path writes **nothing at all** -- its conflicts only reach
``trace_events.output_summary.cross_source_result`` (``datamind/agent.py:195-202``). This database
has zero cross-source runs, so :func:`conflict_from_cross_source` is covered by synthetic tests
only. :func:`conflict_from_industrial_row` reads both the ``payload`` snapshot and the table's own
columns and never prefers one silently.

THE JSONB JSON-``null`` TRAP
----------------------------
``conflict_records.selected_fact_ref`` stores the JSON literal ``null`` in all 175 rows, so
``WHERE selected_fact_ref IS NOT NULL`` matches every row. :func:`jsonb_absent` treats SQL NULL,
the JSON literal ``null`` and an absent key as the same "unsupplied", and
:func:`conflict_from_industrial_row` applies it to ``selected_fact_ref``, ``left_fact_refs``,
``right_fact_refs`` and ``normalized_values`` alike. On the way *out* the module never emits a
JSON ``null`` literal for an unsupplied value: SQL NULL is the only representation the wiki_*
schema accepts.

CONNECTION CONVENTION (same as ``datamind/settings_store.py:31-33`` and
``datamind/sql_engine.py:353-357``): writes go through ``datamind_app``, reads through
``readonly_user``, both DSNs default to the local development cluster and are overridable by
environment variable. This module holds no connection of its own -- the callables are here so the
build layer and the tests agree on one spelling, and so a missing ``psycopg2`` degrades to a
clear error instead of an import crash.
"""
from __future__ import annotations

from .primitives import (
    annotations,
    Decimal,
    InvalidOperation,
    DEFAULT_READ_DSN,
    DEFAULT_WRITE_DSN,
    meta_read_dsn,
    meta_write_dsn,
    CLAIM_TEXT_ZH,
    localize_enum_tokens,
    PROJECTION_VERSION,
    DERIVATION_RULE_VERSION,
    write_dsn,
    read_dsn,
    ID_PREFIXES,
    ID_PATTERNS,
    HEX64,
    RELATION_ENDPOINT,
    RAW_TYPE_MAX,
    NEW_EDGE_TYPES,
    LEGACY_EDGE_TYPES,
    EDGE_TYPE_VOCABULARY,
    PROJECTED_RELATION_TYPES,
    DERIVED_RELATION_TYPES,
    ALL_RELATION_TYPES,
    SYMMETRIC_RELATION_TYPES,
    RELATION_RAW_ALIASES,
    UNSUPPORTED_TYPE_REASON,
    REASON_EDGE_COLUMNS_ABSENT,
    REASON_NODE_BINDING_NOT_PERSISTED,
    REASON_SOURCE_SNAPSHOT_ABSENT,
    REASON_TRACE_EVENT_PRUNED,
    REASON_REVISION_PREDATES_PROJECTION,
    MISSING_EDGE_FIELDS,
    RESOLUTION_NORMALIZATION,
    UNRESOLVED_RESOLUTION,
    CONFLICT_PATH_INDUSTRIAL,
    CONFLICT_PATH_CROSS_SOURCE,
    ENTRY_TYPES,
    NODE_TYPE_NORMALIZATION,
    NODE_TYPE_ENTRY_TYPES,
    FACT_KIND_ENTRY_TYPES,
    SOURCE_SHA_FIELDS,
    SQL_NODE_TYPES,
    DOC_NODE_TYPES,
    LOCATOR_KINDS,
    RECORD_ID_FIELDS,
    ProjectionError,
    canonical_json,
    digest64,
    allocate_id,
    validate_id,
    jsonb_absent,
    jsonb_present,
    unsupported_node_type,
    normalize_node_type,
    raw_node_types_for,
)
from .payload import (
    node_payload,
    payload_binding,
    _first_present,
    source_snapshot,
    source_ref_for,
    source_kind_for,
    record_id_for,
    value_of,
    unit_of,
    excerpt_of,
    _bbox_of,
    _page_of,
    _block_of,
    locator_for,
    record_sha256_for,
    provenance_incomplete,
    edge_provenance_incomplete,
    node_provenance_incomplete,
    missing_edge_columns,
)
from .identity import (
    entity_key_part,
    metric_key_part,
    norm_key_part,
    conclusion_key_part,
    entry_identity,
    entry_type_for_node,
    _clean_title,
    entry_key_part_for_node,
    entry_title_for_node,
    entry_summary_for_node,
    project_entry,
    evidence_identity,
    comparison_key,
    _time_scope_of,
    _applicability_of,
    _record_scope_of,
    _statistic_of,
    assertion_identity,
    FULL_SEMANTIC_ENTAILMENT_NOT_VERIFIED,
    build_verification_accounting,
    verification_for_claim,
    verification_for_check,
    _version_of,
    project_evidence_ref,
    render_for_node,
    RENDER_FIELDS,
)
from .relations import (
    relation_type_for,
    is_symmetric,
    canonical_endpoints,
    endpoint_kind,
    project_relation,
    _relation_basis_note,
    project_run_relations,
    project_derived_relation,
)
from .conflicts import (
    normalize_resolution,
    is_unresolved_conflict,
    _normalized_values_side,
    conflict_side,
    _selected_ref,
    conflict_from_industrial_row,
    conflict_from_cross_source,
    cross_source_result_conflicts,
    industrial_conflicts_unresolved,
    conflicts_for_run,
)
from .derive import (
    _entry_key_for_entity,
    _metric_key_for,
    plan_wiki_derived_relations,
    RESTATES_TEXT_FIELD,
    RESTATES_TEXT_NORMALISATION,
    claim_text_key,
    conclusion_key_parts,
    plan_restates_relations,
    _plan_counts,
    projection_summary,
    deferred_derivation_summary,
)
