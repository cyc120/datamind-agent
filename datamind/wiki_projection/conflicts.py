"""Wiki projection conflict adapters for industrial conflict_records and cross-source results."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

from .payload import provenance_incomplete
from .primitives import (
    CONFLICT_PATH_CROSS_SOURCE,
    CONFLICT_PATH_INDUSTRIAL,
    PROJECTION_VERSION,
    ProjectionError,
    REASON_EDGE_COLUMNS_ABSENT,
    RESOLUTION_NORMALIZATION,
    UNRESOLVED_RESOLUTION,
    digest64,
    jsonb_absent,
    jsonb_present,
)

# ================================================================ conflicts (3.5 / API 7.4)

def normalize_resolution(raw_status) -> str | None:
    """The resolution normalisation table of WIKI_API.md 7.4, applied and nothing more.

    ``needs_review`` and ``resolved_equivalent`` survive as themselves on purpose: both mean
    "there is a difference record", not "there is an undecided conflict". Only ``unresolved``
    (including the in-memory ``CONFLICT_UNRESOLVED``) is an undecided conflict.
    """
    if raw_status is None:
        return None
    return RESOLUTION_NORMALIZATION.get(str(raw_status).strip(), str(raw_status).strip())


def is_unresolved_conflict(conflict: dict) -> bool:
    """True only for an undecided conflict -- the single predicate the ``conflicted`` state uses."""
    return (conflict or {}).get('resolution') == UNRESOLVED_RESOLUTION


def _normalized_values_side(normalized_values: dict, side: str) -> tuple:
    """``(value, unit)`` for one side of an industrial record's ``normalized_values``.

    The real key names are ``production`` (the SQL side), ``report_raw`` and ``report_unit``
    (the document side) -- reading them as ``left`` / ``right`` would silently produce nothing,
    which is how a conflict ends up displayed without its values.
    """
    if not isinstance(normalized_values, dict):
        return None, None
    if side == 'production':
        return normalized_values.get('production'), normalized_values.get('production_unit')
    return normalized_values.get('report_raw'), normalized_values.get('report_unit')


def conflict_side(*, side, value, unit, normalized_value, normalized_unit, refs, node_id=None,
                  source_sha256=None, version=None, record_scope=None, source_kind=None,
                  source_ref=None, node_type=None) -> dict:
    """One side of a conflict: **both** the original value and the normalised one are kept.

    WIKI_DOMAIN.md 3.5 and requirement section 3.3 line 65 require every conflict to show both
    sides' values, sources and adjudication basis, and the industrial side genuinely has them
    (``left_fact_refs`` + ``right_fact_refs`` + ``normalized_values``), as does the cross-source
    side (``left`` / ``right``, ``evidence_graph.py:377-385``). Nothing is recomputed here: the
    unit conversions already happened in the rules engine.
    """
    return {'side': side, 'node_id': node_id, 'source_kind': source_kind, 'source_ref': source_ref,
            'node_type': node_type,
            'value': None if value is None else str(value),
            'unit': unit,
            'normalized_value': None if normalized_value is None else str(normalized_value),
            'normalized_unit': normalized_unit,
            'refs': [ref for ref in (refs or []) if jsonb_present(ref)],
            'source_sha256': source_sha256, 'version': version, 'record_scope': record_scope}


def _selected_ref(selected) -> dict | None:
    """The selected side's reference, or ``None``. Never picks a side.

    ``conflict_records.selected_fact_ref`` is a JSON ``null`` in all 175 rows, so this is the one
    place where the JSON-``null`` trap decides between "no side was selected" and "this row names
    a winner". Reading it with ``IS NOT NULL`` would claim every conflict was adjudicated.
    """
    if jsonb_absent(selected):
        return None
    if isinstance(selected, dict):
        return dict(selected)
    if isinstance(selected, list):
        first = selected[0]
        return dict(first) if isinstance(first, dict) else {'ref': selected}
    return {'ref': selected}


def conflict_from_industrial_row(row: dict) -> dict:
    """Normalise one ``conflict_records`` row (industrial path) onto the unified shape.

    Both representations are read: the table's own columns (``entity_key``, ``metric``, ``rule_id``,
    ``resolution_status``, ``left_fact_refs``, ``right_fact_refs``, ``normalized_values``,
    ``comparison_context``, ``selected_fact_ref``) **and** the ``payload`` snapshot, which carries
    the same record plus ``reason`` / ``rule_version`` / ``repair_attempt_refs``. The payload wins
    only where the column is absent -- neither source is preferred silently, so a row whose column
    and payload disagree still shows the column value that was actually indexed.
    """
    row = row if isinstance(row, dict) else {}
    payload = row.get('payload') if isinstance(row.get('payload'), dict) else {}
    conflict_id = row.get('conflict_id') or payload.get('conflict_id')
    if not conflict_id:
        raise ProjectionError('WIKI_CONFLICT_ID_MISSING', 'neither the row nor its payload has one')
    entity_key = row.get('entity_key') if jsonb_present(row.get('entity_key')) else \
        payload.get('entity_key')
    metric = row.get('metric') or payload.get('metric')
    left_refs = row.get('left_fact_refs') if jsonb_present(row.get('left_fact_refs')) else \
        payload.get('left_fact_refs')
    right_refs = row.get('right_fact_refs') if jsonb_present(row.get('right_fact_refs')) else \
        payload.get('right_fact_refs')
    # Both sides' original values, from whichever representation actually carries them.
    if jsonb_absent(row.get('normalized_values')) and jsonb_absent(payload.get('normalized_values')):
        normalized_values = {}
    else:
        normalized_values = (row.get('normalized_values')
                             if jsonb_present(row.get('normalized_values'))
                             else payload.get('normalized_values')) or {}
    context = row.get('comparison_context') if jsonb_present(row.get('comparison_context')) else \
        payload.get('comparison_context')
    context = context if isinstance(context, dict) else {}
    left_value, left_unit = _normalized_values_side(normalized_values, 'production')
    right_value, right_unit = _normalized_values_side(normalized_values, 'report')
    # `normalized_values` names a unit for the report side only (`report_unit`); the production
    # side's unit is the comparison unit, because the industrial rules compare the two sides in
    # that one unit (`comparison_context.unit`). Reading it from anywhere else would be a guess.
    comparison_unit = context.get('unit')
    if left_unit is None:
        left_unit = comparison_unit
    if right_unit is None:
        right_unit = comparison_unit
    rule_id = row.get('rule_id') or payload.get('rule_id')
    resolution = normalize_resolution(row.get('resolution_status')
                                      or payload.get('resolution_status'))

    # The industrial record's three-state vocabulary maps onto the five conflict types of
    # WIKI_DOMAIN.md 3.5 unchanged: `unit_equivalence` is "converted equal, not a contradiction",
    # `measurement_context` / `version_overlap` are "recorded, a human has to look".
    conflict_type = row.get('conflict_type') or payload.get('conflict_type')
    context_type = context.get('kind') if isinstance(context.get('kind'), str) else None
    if conflict_type is None and resolution == 'resolved_equivalent':
        conflict_type = 'unit_equivalence'
    if conflict_type is None:
        conflict_type = context_type

    comparison_material = {
        'entity_key': entity_key if isinstance(entity_key, dict) else {},
        'metric': metric,
        'conflict_type': conflict_type,
        'rule_version': payload.get('rule_version'),
        'comparison_context': context,
    }
    authority = payload.get('authority') if isinstance(payload.get('authority'), dict) else None
    return {
        'conflict_id': str(conflict_id),
        'source_path': CONFLICT_PATH_INDUSTRIAL,
        'source_locator': {'table': 'conflict_records', 'run_id': row.get('run_id'),
                           'columns_read': sorted(key for key in row
                                                  if key != 'payload')},
        'comparison_key': digest64(comparison_material),
        'entity_key': entity_key if isinstance(entity_key, dict) else {},
        'metric': metric,
        'conflict_type': conflict_type,
        'resolution': resolution,
        'raw_resolution_status': row.get('resolution_status') or payload.get('resolution_status'),
        'rule_id': rule_id,
        'authority_rule_id': ((authority or {}).get('rule_id')
                              or payload.get('authority_rule_id')
                              or (rule_id if payload.get('authority') else None)),
        'authority_rule_ids': payload.get('authority_rule_ids') or [],
        'rule_version': payload.get('rule_version'),
        'reason': row.get('reason') or payload.get('reason'),
        'left': conflict_side(side='production', value=left_value, unit=left_unit,
                              normalized_value=left_value, normalized_unit=left_unit,
                              refs=left_refs, source_kind='sql',
                              source_ref=context.get('source_ref'),
                              record_scope={'measurement_id': (entity_key or {}).get(
                                  'measurement_id')} if isinstance(entity_key, dict) and
                              (entity_key or {}).get('measurement_id') else None),
        'right': conflict_side(side='report', value=right_value, unit=right_unit,
                               normalized_value=right_value, normalized_unit=right_unit,
                               refs=right_refs, source_kind='doc', source_ref=None,
                               record_scope=None),
        'selected': _selected_ref(row.get('selected_fact_ref')
                                  if 'selected_fact_ref' in row
                                  else payload.get('selected_fact_ref')),
        'comparison_context': context,
        'normalized_values': normalized_values if isinstance(normalized_values, dict) else {},
        'left_fact_refs': left_refs or [], 'right_fact_refs': right_refs or [],
        'repair_attempt_refs': payload.get('repair_attempt_refs') or [],
        'provenance_incomplete': provenance_incomplete(
            applies=jsonb_absent(row.get('comparison_context')) or jsonb_absent(
                row.get('normalized_values')),
            missing_fields=[field for field, value in (
                ('conflict.left_fact_refs', left_refs), ('conflict.right_fact_refs', right_refs),
                ('conflict.normalized_values', normalized_values),
                ('conflict.comparison_context', context)) if jsonb_absent(value)],
            reason_code=REASON_EDGE_COLUMNS_ABSENT),
        'projection_version': PROJECTION_VERSION,
    }


def conflict_from_cross_source(record: dict, *, run_id=None, event_id=None,
                               event_type=None) -> dict:
    """Normalise one ``cross_source_result.conflicts[i]`` record (cross-source path).

    This path writes **no table at all** (WIKI_DOMAIN.md 3.5): the record only exists inside
    ``trace_events.output_summary.cross_source_result``, so the locator points at that event and
    the caller must read the terminal event. The record's own shape is
    ``evidence_graph.detect_conflicts`` (``evidence_graph.py:454-476``): each side already carries
    ``node_id`` / ``value`` / ``unit`` / ``normalized_value`` / ``normalized_unit`` /
    ``source_sha256`` / ``version`` / ``record_scope``.

    This database has **zero** cross-source runs, so this function is covered by synthetic data
    only -- it must not be claimed as validated against real data.
    """
    record = record if isinstance(record, dict) else {}
    conflict_id = record.get('conflict_id')
    if not conflict_id:
        raise ProjectionError('WIKI_CONFLICT_ID_MISSING', 'cross-source record has no conflict_id')

    def side_of(raw, fallback_side):
        raw = raw if isinstance(raw, dict) else {}
        unit = raw.get('unit')
        return conflict_side(side=str(raw.get('side') or raw.get('target') or fallback_side),
                             value=raw.get('value'), unit=unit,
                             normalized_value=raw.get('normalized_value'),
                             normalized_unit=raw.get('normalized_unit'),
                             refs=[{'node_id': raw.get('node_id')}] if raw.get('node_id') else [],
                             node_id=raw.get('node_id'), source_kind=raw.get('source_kind'),
                             source_ref=raw.get('source_ref'),
                             node_type=raw.get('node_type'),
                             source_sha256=raw.get('source_sha256'),
                             version=raw.get('version'),
                             record_scope=raw.get('record_scope'))

    entity_id = record.get('entity_id')
    entity_label = record.get('entity_label')
    entity_key = {'entity_id': entity_id} if entity_id not in (None, '') else {}
    if entity_label:
        entity_key['entity_label'] = entity_label
    if entity_key:
        entity_key['confirmation'] = 'pending'
    left_raw, right_raw = record.get('left'), record.get('right')
    left_scope = (left_raw or {}).get('record_scope') if isinstance(left_raw, dict) else None
    right_scope = (right_raw or {}).get('record_scope') if isinstance(right_raw, dict) else None
    selected_node_id = record.get('selected_node_id')
    comparison_material = {
        'entity_id': entity_id, 'metric': record.get('metric'), 'version': record.get('version'),
        'record_scope': {'left': left_scope, 'right': right_scope},
    }
    conflict = {
        'conflict_id': str(conflict_id),
        'source_path': CONFLICT_PATH_CROSS_SOURCE,
        'source_locator': {'table': None, 'event_type': event_type, 'event_id': event_id,
                           'run_id': run_id,
                           'output_summary_key': 'cross_source_result.conflicts'},
        'comparison_key': digest64(comparison_material),
        'entity_key': entity_key,
        'metric': record.get('metric'),
        'conflict_type': record.get('conflict_type'),
        'resolution': normalize_resolution(record.get('resolution_status')),
        'raw_resolution_status': record.get('resolution_status'),
        'rule_id': record.get('rule_id'),
        'authority_rule_id': record.get('authority_rule_id'),
        'authority_rule_ids': [],
        'rule_version': record.get('rule_version') or record.get('version'),
        'reason': record.get('reason') or record.get('rule_id'),
        'left': side_of(left_raw, 'production'),
        'right': side_of(right_raw, 'report'),
        'selected': ({'node_id': selected_node_id} if selected_node_id else None),
        'comparison_context': {'metric': record.get('metric'), 'version': record.get('version'),
                               'entity_label': entity_label},
        'normalized_values': {},
        'left_fact_refs': [], 'right_fact_refs': [],
        'repair_attempt_refs': [],
        # The cross-source record is complete in memory (both sides, both normalised values); what
        # is missing is that it was never persisted anywhere but the trace event.
        'provenance_incomplete': {'applies': False},
        'projection_version': PROJECTION_VERSION,
    }
    # `graph_digest` is a cross-source-only field, and the object shape must stay identical
    # between the two paths, so it is added only when the record actually carries one.
    if record.get('graph_digest'):
        conflict['graph_digest'] = record['graph_digest']
    return conflict


def cross_source_result_conflicts(output_summary: dict) -> dict:
    """Split a terminal event's ``cross_source_result`` into conflicts and unresolved conflicts.

    ``agent.py:195-202`` puts the whole cross-source result under ``cross_source_result``, and
    ``cross_source.py:1026-1027`` fills ``conflicts`` and ``unresolved_conflicts`` from the same
    list. ``unresolved_conflicts`` is recomputed here from the normalised ``resolution`` rather
    than trusted as a pre-filtered list, because a list that was filtered elsewhere is exactly the
    kind of value that silently changes meaning.

    A payload without the key returns ``present: False`` -- and an empty result is *not* the same
    statement as a missing one, so the two are distinguished.
    """
    summary = output_summary if isinstance(output_summary, dict) else {}
    raw = summary.get('cross_source_result')
    if not isinstance(raw, dict):
        return {'present': False, 'conflicts': [], 'unresolved_conflicts': [], 'declared_count': None,
                'declared_unresolved_count': None}
    records = [record for record in (raw.get('conflicts') or []) if isinstance(record, dict)]
    conflicts = [conflict_from_cross_source(record) for record in records]
    return {
        'present': True,
        'conflicts': conflicts,
        'unresolved_conflicts': [c for c in conflicts if is_unresolved_conflict(c)],
        'declared_count': len(records),
        'declared_unresolved_count': len(raw.get('unresolved_conflicts') or []),
        'status': raw.get('status'),
        'error_code': raw.get('error_code'),
        'graph_digest': (raw.get('graph_summary') or {}).get('graph_digest')
        if isinstance(raw.get('graph_summary'), dict) else None,
    }


def industrial_conflicts_unresolved(row: dict) -> bool:
    """The single predicate for "this run has an undecided conflict" (WIKI_API.md 7.3/7.4).

    ``conflict_records`` has 175 rows and only 35 of them are ``unresolved``; the other 140 are
    ``needs_review`` (105) or ``resolved_equivalent`` (35). Reading "there is a conflict_records
    row" as "there is an undecided conflict" would mark 5x too many claims conflicted.
    """
    row = row if isinstance(row, dict) else {}
    return normalize_resolution(row.get('resolution_status')) == UNRESOLVED_RESOLUTION


def conflicts_for_run(industrial_rows=(), output_summaries=(), *, run_id=None) -> dict:
    """Read both conflict paths for one run and return them in one structure.

    The return value keeps the two paths *labelled* rather than merged into one undifferentiated
    list: ``industrial`` rows come from ``conflict_records``, ``cross_source`` from the terminal
    trace events. Merging them is the caller's presentation decision, and the ``source_path``
    field on every conflict keeps it answerable afterwards.
    """
    industrial = [conflict_from_industrial_row(row) for row in industrial_rows or ()]
    cross_source = []
    events = []
    for summary in output_summaries or ():
        split = cross_source_result_conflicts(summary)
        events.append(split)
        cross_source.extend(split['conflicts'])
    conflicts = industrial + cross_source
    return {
        'run_id': run_id,
        'industrial': industrial,
        'cross_source': cross_source,
        'cross_source_events': events,
        'conflicts': conflicts,
        'unresolved_conflicts': [c for c in conflicts if is_unresolved_conflict(c)],
        'has_unresolved_conflict': any(is_unresolved_conflict(c) for c in conflicts),
        'counts': {'industrial': len(industrial), 'cross_source': len(cross_source),
                   'unresolved': sum(1 for c in conflicts if is_unresolved_conflict(c)),
                   'needs_review': sum(1 for c in conflicts
                                       if c['resolution'] == 'needs_review'),
                   'resolved_equivalent': sum(1 for c in conflicts
                                              if c['resolution'] == 'resolved_equivalent')},
    }


