"""Change-aware Blast-Radius Radar & Counterfactual Replay engine (impact-radar-v1).

Implements the P3-9 impact-analysis boundary (``docs/QUERY_GOVERNANCE_PLAN.md``)
plus deterministic counterfactual replay over existing DataMind evidence:

1. ``spec_revision``: Counterfactually substitute an industrial process
   requirement (bounds, unit, validity window, approval status, or per-measurement
   authority overrides) in memory and re-evaluate all matching production
   measurements using :mod:`datamind.industrial_rules` and :mod:`datamind.authority`,
   then trace downstream affected historical runs, authority rules, and
   authorized Wiki entries.
2. ``document_version``: Simulate a version bump (or scan live version drift)
   on any published document asset and trace affected ``wiki_evidence_refs``,
   authorized Wiki entries (with ``current -> stale`` projection), historical
   runs, and authority rule bases.
3. ``schema_column``: Statically trace ``(source_id, table_name, column_name)``
   changes across ``business_metrics`` and historical ``SQLQuery`` runs via
   :func:`datamind.lineage.column_lineage`, plus linked Wiki entries.

Hard honesty & safety invariants:
- Strictly read-only: never writes to business tables, metadata, authority rules,
  or Wiki tables. Human operators remain the sole authority for review/approval.
- Pure-logic helpers require neither ``psycopg2`` nor an LLM, keeping the module
  importable and verifiable offline.
- Objects whose provenance or SQL lineage cannot be resolved (``unknowns``,
  ``statement_unresolved``, ``run_scoped``, ``provenance_incomplete``) are always
  surfaced in ``unknown_impact`` rather than silently dropped.
- Empty affected lists state "no affected objects found within visible evidence",
  never claiming "zero impact".
"""
from __future__ import annotations

import copy
from datetime import datetime
from decimal import Decimal
import hashlib
import json
import logging
from pathlib import Path
import re
from typing import Any, Callable

from .binding import inclusive_range_status, timestamp, version_applies
from .common.db import db_cursor, meta_read_dsn, meta_write_dsn
from .common.errors import canonical_json, raise_api_error, sha256_json
from .conversation_verify import _decimals_in_text, _strip_markdown_list_ordinals
from .industrial_rules import RULE_VERSION as INDUSTRIAL_RULE_VERSION, evaluate as evaluate_industrial, temperature

IMPACT_ENGINE_VERSION = "impact-radar-v1"
ROOT = Path(__file__).resolve().parents[1]

#: Severity ordering for deterministic graph/list presentation.
SEVERITY_ORDER = {"critical": 0, "warning": 1, "improved": 2, "info": 3, "unknown": 4}

#: Status ranks used to classify compliance flips as worsened vs improved.
_COMPLIANCE_RANK = {
    "within_range": 3,
    "needs_review": 2,
    "insufficient_evidence": 1,
    "out_of_range": 0,
}
_AGREEMENT_RANK = {
    "agreed": 4,
    "resolved_equivalent": 4,
    "resolved_by_authority": 3,
    "needs_review": 2,
    "insufficient_evidence": 1,
    "unresolved": 0,
}

_BATCH_OR_MEAS_RE = re.compile(r"\b(?:B\d{3,}|M\d{3,}-\d+)\b")

_BOUNDARIES = {
    "no_database_mutation": True,
    "human_review_required": True,
    "empty_list_means": "未在当前可见证据与静态血缘范围内发现受影响对象，不代表绝对无影响。",
    "lineage_is_static": True,
}

_NARRATIVE_SYSTEM_PROMPT = """你是 DataMind 变更影响分析助手。下方提供的是系统已经通过确定性规则与血缘计算出的 JSON 影响报告。
请用 3~5 句简洁、客观的中文总结：
1. 核心变化是什么、哪些批次/指标/词条发生翻转或受影响；
2. 优先需要人工复核的顺序；
3. 如果存在 unknown_impact（无法判定对象），必须明确提醒不可忽略。
硬性约束：只能引用报告里真实出现的数字、批次号、测量号和数量，严禁编造任何未出现的数据，也不要声称系统已自动修改或批准任何记录。直接输出中文正文。"""


def fail(code: str, status: int = 422, *, message: str | None = None, hint: str | None = None):
    raise_api_error(code, status, message=message, hint=hint)


def _plain(value: Any) -> Any:
    return json.loads(
        json.dumps(
            value,
            ensure_ascii=False,
            default=lambda item: str(item) if isinstance(item, Decimal) else (
                item.isoformat() if isinstance(item, datetime) else str(item)
            ),
        )
    )


def _range_expression_from_eval(evaluated: dict) -> str | None:
    for rule in evaluated.get("rules") or []:
        if rule.get("rule_id") == "inclusive_temperature_range":
            return rule.get("expression")
    return None


def _issue_reasons(evaluated: dict) -> list[str]:
    return sorted({
        str(issue.get("reason"))
        for issue in (evaluated.get("issues") or [])
        if issue.get("reason")
    })


# ---------------------------------------------------------------------------
# 1. Pure Logic: Counterfactual Spec Diff & Industrial Replay
# ---------------------------------------------------------------------------

def diff_spec_requirement(baseline_fact: dict, proposed: dict) -> tuple[dict, dict]:
    """Validate proposed requirement edits and return ``(virtual_fact, diff_dict)``.

    Pure function — never mutates ``baseline_fact``.
    """
    if not isinstance(baseline_fact, dict) or baseline_fact.get("fact_kind") != "requirement":
        fail("IMPACT_SPEC_INVALID", 422, hint="target fact must be an industrial requirement")
    if not isinstance(proposed, dict):
        fail("IMPACT_SPEC_INVALID", 422, hint="proposed changes must be a JSON object")

    virtual = copy.deepcopy(baseline_fact)
    old_range = baseline_fact.get("normalized_range") or {}
    old_unit = str(baseline_fact.get("raw_unit") or baseline_fact.get("normalized_unit") or "degC")
    new_unit = str(proposed.get("unit") if proposed.get("unit") is not None else old_unit).strip()
    if new_unit not in ("degC", "K"):
        fail("IMPACT_SPEC_INVALID", 422, hint=f"unsupported temperature unit: {new_unit}")

    raw_lower = proposed.get("lower")
    raw_upper = proposed.get("upper")
    if raw_lower is None:
        # Derive default lower in the requested unit from normalized degC if unit stayed degC.
        base_low = old_range.get("min")
        if base_low is None:
            fail("IMPACT_SPEC_INVALID", 422, hint="lower bound is required")
        low_degc = Decimal(str(base_low))
        low_raw = format(low_degc + Decimal("273.15") if new_unit == "K" else low_degc, "f")
    else:
        low_raw = str(raw_lower).strip()
        try:
            low_degc = temperature(low_raw, new_unit)
        except ValueError as exc:
            fail("IMPACT_SPEC_INVALID", 422, hint=f"invalid lower bound: {exc}")

    if raw_upper is None:
        base_high = old_range.get("max")
        if base_high is None:
            fail("IMPACT_SPEC_INVALID", 422, hint="upper bound is required")
        high_degc = Decimal(str(base_high))
        high_raw = format(high_degc + Decimal("273.15") if new_unit == "K" else high_degc, "f")
    else:
        high_raw = str(raw_upper).strip()
        try:
            high_degc = temperature(high_raw, new_unit)
        except ValueError as exc:
            fail("IMPACT_SPEC_INVALID", 422, hint=f"invalid upper bound: {exc}")

    if low_degc > high_degc:
        fail("IMPACT_SPEC_INVALID", 422, hint="lower bound must not exceed upper bound")

    new_valid_from = (
        str(proposed["valid_from"]).strip()
        if "valid_from" in proposed and proposed["valid_from"] is not None
        else baseline_fact.get("valid_from")
    )
    if "valid_to" in proposed:
        raw_to = proposed["valid_to"]
        new_valid_to = None if raw_to is None or str(raw_to).strip() in ("", "无", "null") else str(raw_to).strip()
    else:
        new_valid_to = baseline_fact.get("valid_to")

    try:
        vf_dt = timestamp(new_valid_from)
        vt_dt = timestamp(new_valid_to) if new_valid_to is not None else None
    except (ValueError, TypeError):
        fail("IMPACT_SPEC_INVALID", 422, hint="valid_from / valid_to must be valid ISO-8601 timestamps with timezone")
    if vt_dt is not None and vt_dt <= vf_dt:
        fail("IMPACT_SPEC_INVALID", 422, hint="valid_to must be strictly later than valid_from")

    new_approval = (
        str(proposed["approval_status"]).strip()
        if proposed.get("approval_status") is not None
        else str(baseline_fact.get("approval_status") or "approved")
    )
    if new_approval not in ("approved", "unapproved"):
        fail("IMPACT_SPEC_INVALID", 422, hint="approval_status must be 'approved' or 'unapproved'")

    new_label = str(proposed.get("revision_label") or "").strip() or (
        f"{baseline_fact.get('source_revision')}-SIM"
    )
    virtual["source_revision"] = new_label
    virtual["raw_unit"] = new_unit
    virtual["raw_value"] = f"{low_raw} .. {high_raw}"
    virtual["normalized_unit"] = "degC"
    virtual["normalized_range"] = {
        "min": format(low_degc, "f"),
        "max": format(high_degc, "f"),
        "min_inclusive": True,
        "max_inclusive": True,
    }
    virtual["valid_from"] = vf_dt.isoformat()
    virtual["valid_to"] = vt_dt.isoformat() if vt_dt is not None else None
    virtual["approval_status"] = new_approval
    virtual["_hypothetical"] = True

    changes: list[dict] = []
    comparisons = [
        ("lower_degC", old_range.get("min"), format(low_degc, "f")),
        ("upper_degC", old_range.get("max"), format(high_degc, "f")),
        ("unit", old_unit, new_unit),
        ("valid_from", baseline_fact.get("valid_from"), virtual["valid_from"]),
        ("valid_to", baseline_fact.get("valid_to"), virtual["valid_to"]),
        ("approval_status", baseline_fact.get("approval_status"), virtual["approval_status"]),
    ]
    for field, before, after in comparisons:
        if before != after:
            changes.append({"field": field, "before": before, "after": after})

    diff = {
        "revision_id": baseline_fact.get("source_revision"),
        "simulated_revision_id": new_label,
        "part_id": baseline_fact.get("entity_id"),
        "operation_no": baseline_fact.get("operation_no"),
        "metric": baseline_fact.get("metric"),
        "before": {
            "lower_degC": old_range.get("min"),
            "upper_degC": old_range.get("max"),
            "unit": old_unit,
            "valid_from": baseline_fact.get("valid_from"),
            "valid_to": baseline_fact.get("valid_to"),
            "approval_status": baseline_fact.get("approval_status"),
        },
        "after": {
            "lower_degC": format(low_degc, "f"),
            "upper_degC": format(high_degc, "f"),
            "unit": new_unit,
            "valid_from": virtual["valid_from"],
            "valid_to": virtual["valid_to"],
            "approval_status": virtual["approval_status"],
        },
        "changed_fields": changes,
    }
    return virtual, diff


def _classify_flip(
    before_compliance: str,
    after_compliance: str,
    before_agreement: str,
    after_agreement: str,
) -> tuple[bool, str, str]:
    """Return ``(flipped, direction, severity)`` for one measurement diff."""
    comp_changed = before_compliance != after_compliance
    agr_changed = before_agreement != after_agreement
    if not comp_changed and not agr_changed:
        return False, "unchanged", "info"

    if comp_changed:
        b_rank = _COMPLIANCE_RANK.get(before_compliance, 1)
        a_rank = _COMPLIANCE_RANK.get(after_compliance, 1)
        if after_compliance == "out_of_range" and before_compliance != "out_of_range":
            return True, "worsened", "critical"
        if a_rank < b_rank:
            return True, "worsened", "warning"
        if a_rank > b_rank:
            return True, "improved", "improved"
        return True, "changed", "warning"

    b_rank = _AGREEMENT_RANK.get(before_agreement, 1)
    a_rank = _AGREEMENT_RANK.get(after_agreement, 1)
    if a_rank < b_rank:
        return True, "worsened", "warning"
    if a_rank > b_rank:
        return True, "improved", "improved"
    return True, "changed", "info"


def _apply_counterfactual_authority(
    evaluated: dict,
    row: dict,
    report: dict | None,
    selected_source: str,
) -> dict:
    """Apply an in-memory hypothetical authority choice to an unresolved value conflict."""
    if evaluated.get("agreement") != "unresolved" or not report:
        return evaluated
    issue = next((i for i in evaluated.get("issues") or [] if i.get("kind") == "value_conflict"), None)
    if not issue:
        return evaluated
    if selected_source not in ("production", "report"):
        return evaluated
    chosen_value = (
        evaluated.get("normalized_value")
        if selected_source == "production"
        else issue.get("right_value")
    )
    evaluated["agreement"] = "resolved_by_authority"
    evaluated["selected_value"] = chosen_value
    evaluated["selected_unit"] = "degC"
    evaluated["hypothetical_authority_override"] = selected_source
    issue["status"] = "resolved_by_authority"
    issue["reason"] = "COUNTERFACTUAL_AUTHORITY_OVERRIDE"
    return evaluated


def replay_industrial_counterfactual(
    sql_rows: list[dict],
    requirements: list[dict],
    reports: list[dict],
    dataset: dict,
    authority_rules: list[dict],
    *,
    target_revision_id: str,
    proposed_changes: dict,
    authority_overrides: dict[str, str] | None = None,
) -> dict:
    """Run deterministic baseline vs counterfactual evaluation across all supplied measurements.

    Pure function (zero DB I/O, zero LLM calls).
    """
    from .authority import resolve as resolve_authority

    target_fact = next(
        (f for f in requirements if f.get("source_revision") == target_revision_id),
        None,
    )
    if target_fact is None:
        fail("IMPACT_TARGET_NOT_FOUND", 404, hint=f"requirement revision {target_revision_id!r} not found")

    virtual_fact, spec_diff = diff_spec_requirement(target_fact, proposed_changes)
    cf_requirements = [
        virtual_fact if f.get("fact_id") == target_fact.get("fact_id") else copy.deepcopy(f)
        for f in requirements
    ]
    overrides = {
        str(k): str(v)
        for k, v in (authority_overrides or {}).items()
        if str(v) in ("production", "report")
    }
    if overrides:
        spec_diff["authority_overrides"] = overrides

    diffs: list[dict] = []
    for raw_row in sorted(sql_rows, key=lambda r: (str(r.get("batch_id")), str(r.get("measurement_id")))):
        base = evaluate_industrial(raw_row, requirements, reports)
        if base.get("report"):
            resolve_authority(base, raw_row, base["report"], dataset, authority_rules)

        after = evaluate_industrial(raw_row, cf_requirements, reports)
        if after.get("report"):
            resolve_authority(after, raw_row, after["report"], dataset, authority_rules)
            if raw_row["measurement_id"] in overrides:
                _apply_counterfactual_authority(
                    after, raw_row, after["report"], overrides[raw_row["measurement_id"]]
                )

        flipped, direction, severity = _classify_flip(
            base["compliance"],
            after["compliance"],
            base["agreement"],
            after["agreement"],
        )
        diffs.append({
            "measurement_id": raw_row["measurement_id"],
            "batch_id": raw_row["batch_id"],
            "part_id": raw_row["part_id"],
            "operation_no": raw_row["operation_no"],
            "produced_at": raw_row.get("produced_at"),
            "measured_at": raw_row.get("measured_at"),
            "raw_value": str(raw_row.get("value")),
            "raw_unit": raw_row.get("unit"),
            "normalized_value": base.get("normalized_value"),
            "normalized_unit": base.get("normalized_unit") or "degC",
            "flipped": flipped,
            "direction": direction,
            "severity": severity,
            "before": {
                "compliance": base["compliance"],
                "agreement": base["agreement"],
                "applicable_revision": base.get("applicable_revision"),
                "expression": _range_expression_from_eval(base),
                "issue_reasons": _issue_reasons(base),
            },
            "after": {
                "compliance": after["compliance"],
                "agreement": after["agreement"],
                "applicable_revision": after.get("applicable_revision"),
                "expression": _range_expression_from_eval(after),
                "issue_reasons": _issue_reasons(after),
            },
        })

    return {
        "target_fact": target_fact,
        "virtual_fact": virtual_fact,
        "spec_diff": spec_diff,
        "measurement_diffs": diffs,
    }


# ---------------------------------------------------------------------------
# 2. Pure Logic: Static Column Impact on Metrics & Historical SQL Runs
# ---------------------------------------------------------------------------

def _metric_referenced_columns(expression_sql: str, catalog) -> tuple[set[tuple[str, str]], list[str]]:
    """Parse a ``business_metrics.expression_sql`` snippet into static ``(table, column)`` refs.

    Returns ``(matched_pairs, unknown_reasons)``. Never guesses an ambiguous bare column
    that exists on multiple tables — those are flagged as unknown instead.
    """
    from sqlglot import exp, parse_one
    from sqlglot.errors import ParseError

    expr_text = (expression_sql or "").strip()
    if not expr_text:
        return set(), ["METRIC_EXPRESSION_EMPTY"]
    try:
        tree = parse_one(expr_text, read="postgres")
    except ParseError:
        return set(), ["METRIC_EXPRESSION_PARSE_FAILED"]

    known_tables = set(getattr(catalog, "tables", {}).keys())
    known_columns = set(getattr(catalog, "columns", {}).keys())
    cols_by_name: dict[str, set[str]] = {}
    for tbl, col in known_columns:
        cols_by_name.setdefault(col, set()).add(tbl)

    alias_map: dict[str, str] = {}
    for tbl_node in tree.find_all(exp.Table):
        tname = tbl_node.name
        if tname in known_tables:
            alias_map[tname] = tname
            if tbl_node.alias:
                alias_map[tbl_node.alias] = tname

    matched: set[tuple[str, str]] = set()
    unknowns: list[str] = []
    for col_node in tree.find_all(exp.Column):
        cname = col_node.name
        tref = col_node.table or ""
        if tref:
            resolved_table = alias_map.get(tref)
            if resolved_table is None and tref in known_tables:
                resolved_table = tref
            if resolved_table is None:
                # Common single-letter alias heuristic is forbidden unless unique in catalog.
                owners = cols_by_name.get(cname, set())
                if len(owners) == 1:
                    matched.add((next(iter(owners)), cname))
                else:
                    unknowns.append(f"UNQUALIFIED_ALIAS:{tref}.{cname}")
            elif (resolved_table, cname) in known_columns:
                matched.add((resolved_table, cname))
            else:
                unknowns.append(f"UNKNOWN_COLUMN:{resolved_table}.{cname}")
        else:
            owners = cols_by_name.get(cname, set())
            if len(owners) == 1:
                matched.add((next(iter(owners)), cname))
            elif len(owners) > 1:
                unknowns.append(f"AMBIGUOUS_COLUMN:{cname}")
            else:
                unknowns.append(f"UNCATALOGUED_COLUMN:{cname}")

    return matched, sorted(set(unknowns))


def classify_metric_column_impact(
    metrics: list[dict],
    catalog,
    *,
    table_name: str,
    column_name: str,
) -> tuple[list[dict], list[dict]]:
    """Classify ``business_metrics`` rows against a ``(table_name, column_name)`` change.

    Also propagates deterministically to composite metrics whose expression references an
    impacted metric's short identifier (e.g. ``net_sales = sales_amount - refund_amount``).
    Unresolvable or ambiguous references are preserved in ``unknown_impact``.
    """
    affected: list[dict] = []
    unknowns: list[dict] = []
    target = (table_name, column_name)
    sorted_metrics = sorted(metrics, key=lambda m: str(m.get("metric_id") or ""))
    metric_short_names = {
        str(m.get("metric_id") or "").split(".")[-1]: m
        for m in sorted_metrics
        if m.get("metric_id")
    }

    parsed_by_id: dict[str, tuple[set[tuple[str, str]], list[str]]] = {}
    affected_ids: set[str] = set()
    affected_short_names: set[str] = set()

    for metric in sorted_metrics:
        mid = str(metric.get("metric_id") or "")
        refs, reasons = _metric_referenced_columns(metric.get("expression_sql") or "", catalog)
        parsed_by_id[mid] = (refs, reasons)
        if target in refs:
            affected_ids.add(mid)
            affected_short_names.add(mid.split(".")[-1])
            affected.append({
                "metric_id": mid,
                "name": metric.get("name"),
                "source_id": metric.get("source_id"),
                "unit": metric.get("unit"),
                "grain": metric.get("grain"),
                "expression_sql": metric.get("expression_sql"),
                "match_reason": f"表达式静态引用了 {table_name}.{column_name}",
            })

    # Fixed-point propagation across composite metrics (e.g. net_sales -> sales_amount).
    changed = True
    while changed:
        changed = False
        for metric in sorted_metrics:
            mid = str(metric.get("metric_id") or "")
            if mid in affected_ids:
                continue
            _, reasons = parsed_by_id[mid]
            ref_metric_names = [
                r.split(":", 1)[1]
                for r in reasons
                if r.startswith("UNCATALOGUED_COLUMN:") and r.split(":", 1)[1] in affected_short_names
            ]
            if ref_metric_names:
                affected_ids.add(mid)
                affected_short_names.add(mid.split(".")[-1])
                affected.append({
                    "metric_id": mid,
                    "name": metric.get("name"),
                    "source_id": metric.get("source_id"),
                    "unit": metric.get("unit"),
                    "grain": metric.get("grain"),
                    "expression_sql": metric.get("expression_sql"),
                    "match_reason": f"复合指标间接依赖受影响指标 {', '.join(sorted(set(ref_metric_names)))}",
                })
                changed = True

    for metric in sorted_metrics:
        mid = str(metric.get("metric_id") or "")
        if mid in affected_ids:
            continue
        _, reasons = parsed_by_id[mid]
        residual = [
            r for r in reasons
            if not (r.startswith("UNCATALOGUED_COLUMN:") and r.split(":", 1)[1] in metric_short_names)
        ]
        if residual:
            unknowns.append({
                "object_kind": "business_metric",
                "object_id": mid,
                "label": metric.get("name") or mid,
                "reason_code": "LINEAGE_UNKNOWN",
                "detail": f"指标表达式存在无法静态归属的引用：{', '.join(residual)}",
            })

    affected.sort(key=lambda m: str(m.get("metric_id") or ""))
    return affected, unknowns


def classify_sql_runs_column_impact(
    sql_runs: list[dict],
    catalog,
    *,
    table_name: str,
    column_name: str,
) -> tuple[list[dict], list[dict]]:
    """Classify historical SQL runs using :func:`datamind.lineage.column_lineage`."""
    from .lineage import LineageError, column_lineage

    affected: list[dict] = []
    unknowns: list[dict] = []
    seen_runs: set[str] = set()
    for item in sorted(sql_runs, key=lambda r: (str(r.get("run_id") or ""), str(r.get("evidence_id") or ""))):
        run_id = str(item.get("run_id") or "")
        if not run_id or run_id in seen_runs:
            continue
        sql = str(item.get("sql") or "").strip()
        if not sql:
            seen_runs.add(run_id)
            unknowns.append({
                "object_kind": "run",
                "object_id": run_id,
                "label": item.get("question") or run_id,
                "reason_code": "SQL_TEXT_MISSING",
                "detail": "历史 SQL 证据节点缺少可解析的 SQL 文本。",
            })
            continue
        try:
            lin = column_lineage(sql, catalog)
        except LineageError as exc:
            seen_runs.add(run_id)
            unknowns.append({
                "object_kind": "run",
                "object_id": run_id,
                "label": item.get("question") or run_id,
                "reason_code": exc.reason,
                "detail": f"静态血缘解析失败（{exc.reason}），无法判定是否受该列变更影响。",
            })
            continue

        matched_outputs: list[dict] = []
        for out_col, sources in sorted(lin.columns.items()):
            for src in sources:
                if src.table == table_name and src.column == column_name:
                    matched_outputs.append({"output_column": out_col, "kind": src.kind})
        if matched_outputs:
            seen_runs.add(run_id)
            affected.append({
                "run_id": run_id,
                "question": item.get("question") or "",
                "status": item.get("status") or "",
                "started_at": item.get("started_at"),
                "sql_hash": item.get("sql_hash"),
                "matched_outputs": matched_outputs,
                "reason": (
                    f"输出列 {', '.join(m['output_column'] for m in matched_outputs)} "
                    f"静态来源于 {table_name}.{column_name}"
                ),
            })
        elif lin.statement_unresolved or lin.unknowns or not lin.columns or lin.contradictions:
            seen_runs.add(run_id)
            reason_code = (
                "STATEMENT_LINEAGE_UNRESOLVED"
                if lin.statement_unresolved
                else "EMPTY_OR_STAR_PROJECTION"
                if not lin.columns
                else "LINEAGE_CONTRADICTS_CATALOG"
                if lin.contradictions and not lin.unknowns
                else "OUTPUT_LINEAGE_UNKNOWN"
            )
            unknowns.append({
                "object_kind": "run",
                "object_id": run_id,
                "label": item.get("question") or run_id,
                "reason_code": reason_code,
                "detail": (
                    f"静态血缘存在未解析输出列（{', '.join(lin.unknowns or lin.contradictions) or '整句或 SELECT *'}），"
                    "按保守原则纳入无法判定分组。"
                ),
            })
    return affected, unknowns


# ---------------------------------------------------------------------------
# 3. Pure Logic: Blast-Radius Graph Builder & Narrative Verification
# ---------------------------------------------------------------------------

def build_blast_graph(
    *,
    kind: str,
    trigger_title: str,
    trigger_subtitle: str,
    measurement_diffs: list[dict] = (),
    affected_metrics: list[dict] = (),
    affected_runs: list[dict] = (),
    affected_wiki_entries: list[dict] = (),
    affected_authority_rules: list[dict] = (),
    unknown_impact: list[dict] = (),
) -> dict:
    """Build a deterministic 4-layer directed blast-radius graph for SVG rendering.

    Layers:
      0: Change trigger root
      1: Direct deterministic impacts (flipped measurements / metrics / version drift summary)
      2: Affected historical runs
      3: Affected Wiki entries, authority rules, and explicit unknown_impact bucket
    """
    nodes: list[dict] = []
    edges: list[dict] = []
    node_ids: set[str] = set()

    def add_node(node: dict) -> None:
        if node["id"] not in node_ids:
            node_ids.add(node["id"])
            nodes.append(node)

    def add_edge(src: str, dst: str, relation: str, label: str) -> None:
        eid = f"edge:{src}->{dst}:{relation}"
        edges.append({"id": eid, "src": src, "dst": dst, "relation": relation, "label": label})

    root_id = f"trigger:{kind}"
    add_node({
        "id": root_id,
        "layer": 0,
        "kind": "trigger",
        "label": trigger_title,
        "subtitle": trigger_subtitle,
        "severity": "info",
        "link": None,
        "meta": {"trigger_kind": kind},
    })

    # Layer 1: direct impacts
    layer1_ids: list[str] = []
    flipped_meas = [m for m in measurement_diffs if m.get("flipped")]
    for m in flipped_meas[:12]:
        nid = f"meas:{m['measurement_id']}"
        layer1_ids.append(nid)
        add_node({
            "id": nid,
            "layer": 1,
            "kind": "measurement",
            "label": f"{m['batch_id']} / {m['measurement_id']}",
            "subtitle": f"{m['before']['compliance']} → {m['after']['compliance']}",
            "severity": m["severity"],
            "link": None,
            "meta": m,
        })
        add_edge(root_id, nid, "counterfactual_flip",
                 "新超限" if m["severity"] == "critical" else "状态翻转")

    for metric in affected_metrics[:12]:
        nid = f"metric:{metric['metric_id']}"
        layer1_ids.append(nid)
        add_node({
            "id": nid,
            "layer": 1,
            "kind": "business_metric",
            "label": metric.get("name") or metric["metric_id"],
            "subtitle": f"指标 · {metric.get('source_id') or ''}",
            "severity": "warning",
            "link": None,
            "meta": metric,
        })
        add_edge(root_id, nid, "column_lineage", "列级血缘命中")

    # Layer 2: affected historical runs
    run_node_ids: list[str] = []
    for run in affected_runs[:10]:
        nid = f"run:{run['run_id']}"
        run_node_ids.append(nid)
        q_text = str(run.get("question") or run["run_id"])
        short_q = q_text if len(q_text) <= 28 else q_text[:27] + "…"
        add_node({
            "id": nid,
            "layer": 2,
            "kind": "run",
            "label": short_q,
            "subtitle": f"运行 {run['run_id'][:14]}",
            "severity": "warning",
            "link": "/runs",
            "meta": run,
        })
        parent_id = layer1_ids[0] if (kind == "spec_revision" and layer1_ids) else root_id
        add_edge(parent_id, nid, "evidence_depends_on", "历史证据依赖")

    # Layer 3: Wiki entries & authority rules
    for entry in affected_wiki_entries[:12]:
        nid = f"wiki:{entry['entry_id']}"
        proj = entry.get("projected_validity") or entry.get("current_validity") or "stale"
        sev = "critical" if proj == "unavailable" else "warning" if proj == "stale" else "info"
        add_node({
            "id": nid,
            "layer": 3,
            "kind": "wiki_entry",
            "label": entry.get("title") or entry["entry_id"],
            "subtitle": f"{entry.get('current_validity') or '未评估'} → {proj}",
            "severity": sev,
            "link": f"/wiki/{entry['entry_id']}",
            "meta": entry,
        })
        linked_run_ids = [f"run:{rid}" for rid in (entry.get("linked_run_ids") or []) if f"run:{rid}" in node_ids]
        if linked_run_ids:
            add_edge(linked_run_ids[0], nid, "wiki_provenance", "知识引用失效")
        elif layer1_ids:
            add_edge(layer1_ids[0], nid, "wiki_provenance", "关联词条待复核")
        else:
            add_edge(root_id, nid, "wiki_provenance", "引用版本漂移")

    for rule in affected_authority_rules[:8]:
        nid = f"authority:{rule['rule_id']}"
        add_node({
            "id": nid,
            "layer": 3,
            "kind": "authority_rule",
            "label": f"权威规则 {rule['rule_id'][:16]}",
            "subtitle": f"采信 {rule.get('selected_source') or '—'} · 需复核",
            "severity": "warning",
            "link": "/governance?tab=authority",
            "meta": rule,
        })
        anchor = layer1_ids[0] if layer1_ids else root_id
        add_edge(anchor, nid, "authority_basis", "裁决上下文变化")

    if unknown_impact:
        unk_id = "unknown:bucket"
        add_node({
            "id": unk_id,
            "layer": 3,
            "kind": "unknown_bucket",
            "label": f"无法判定 ({len(unknown_impact)} 项)",
            "subtitle": "血缘未知或出处不完整，须人工排查",
            "severity": "unknown",
            "link": None,
            "meta": {"count": len(unknown_impact), "items": unknown_impact[:10]},
        })
        add_edge(root_id, unk_id, "unknown_lineage", "无法静态判定")

    return {"nodes": nodes, "edges": edges}


def _deterministic_headline(
    *,
    kind: str,
    target_label: str,
    summary: dict,
) -> str:
    if kind == "spec_revision":
        flipped = summary["flipped_count"]
        if flipped == 0 and summary["affected_runs_count"] == 0 and summary["affected_wiki_entries_count"] == 0:
            return (
                f"对 {target_label} 执行反事实重放（评估 {summary['total_evaluated']} 条测量）："
                "未发现合规状态翻转；在当前可见证据范围内未发现受影响的运行或 Wiki 词条（不代表绝对无影响）。"
            )
        return (
            f"对 {target_label} 执行反事实重放（评估 {summary['total_evaluated']} 条测量）："
            f"共 {flipped} 条测量状态翻转（恶化 {summary['worsened_count']}、改善 {summary['improved_count']}），"
            f"波及 {summary['affected_runs_count']} 次历史运行、{summary['affected_wiki_entries_count']} 条 Wiki 词条"
            f"与 {summary['affected_authority_rules_count']} 条权威规则"
            + (f"，另有 {summary['unknown_count']} 项无法判定需人工排查。" if summary["unknown_count"] else "。")
        )
    if kind == "document_version":
        if summary["affected_runs_count"] == 0 and summary["affected_wiki_entries_count"] == 0 and summary["affected_authority_rules_count"] == 0:
            return (
                f"文档「{target_label}」换版影响扫描完成："
                "在当前可见证据范围内未发现受影响的运行、权威规则或 Wiki 词条（不代表绝对无影响）。"
            )
        return (
            f"文档「{target_label}」换版影响扫描完成："
            f"波及 {summary['affected_wiki_entries_count']} 条 Wiki 词条（将变为陈旧待复核）、"
            f"{summary['affected_runs_count']} 次历史运行与 {summary['affected_authority_rules_count']} 条权威规则"
            + (f"，另有 {summary['unknown_count']} 项无法判定。" if summary["unknown_count"] else "。")
        )
    # schema_column
    if summary["affected_metrics_count"] == 0 and summary["affected_runs_count"] == 0 and summary["affected_wiki_entries_count"] == 0:
        return (
            f"数据列 {target_label} 静态血缘扫描完成："
            "在当前可见范围未发现直接依赖对象（不代表绝对无影响）"
            + (f"，另有 {summary['unknown_count']} 项血缘无法解析需人工确认。" if summary["unknown_count"] else "。")
        )
    return (
        f"数据列 {target_label} 静态血缘扫描完成："
        f"命中 {summary['affected_metrics_count']} 个业务指标、{summary['affected_runs_count']} 次历史 SQL 运行"
        f"与 {summary['affected_wiki_entries_count']} 条关联 Wiki 词条"
        + (f"，另有 {summary['unknown_count']} 项血缘无法解析需人工确认。" if summary["unknown_count"] else "。")
    )


def verify_impact_narrative(text: str, report: dict) -> tuple[bool, str | None]:
    """Verify an optional LLM narrative invents no numbers or batch/measurement IDs."""
    body = (text or "").strip()
    if not body:
        return False, "EMPTY_NARRATIVE"

    report_text = canonical_json(report, allow_nan=True, default=str)
    allowed_nums = _decimals_in_text(report_text, include_embedded=True) | {
        Decimal(0).normalize(), Decimal(1).normalize(), Decimal(2).normalize(),
        Decimal(3).normalize(), Decimal(4).normalize(), Decimal(5).normalize(),
    }
    cleaned = _strip_markdown_list_ordinals(body, 10)
    used_nums = _decimals_in_text(cleaned, include_embedded=False)
    ungrounded_nums = [n for n in used_nums if n not in allowed_nums]
    if ungrounded_nums:
        return False, f"UNGROUNDED_IMPACT_NUMBER:{ungrounded_nums[0]}"

    allowed_ids = set(_BATCH_OR_MEAS_RE.findall(report_text))
    used_ids = set(_BATCH_OR_MEAS_RE.findall(body))
    invented_ids = sorted(used_ids - allowed_ids)
    if invented_ids:
        return False, f"INVENTED_IMPACT_ID:{invented_ids[0]}"
    return True, None


def _build_narrative(
    report_body: dict,
    *,
    summarize_with_llm: bool = False,
    llm_caller: Callable | None = None,
) -> dict:
    deterministic = report_body["summary"]["headline"]
    if not summarize_with_llm:
        return {
            "text": deterministic,
            "source": "deterministic",
            "grounded": True,
            "model": None,
            "fallback_reason": None,
        }

    compact = {
        "kind": report_body["kind"],
        "target": report_body["target"],
        "diff": report_body["diff"],
        "summary": report_body["summary"],
        "flipped_measurements": [
            {
                "batch_id": m["batch_id"],
                "measurement_id": m["measurement_id"],
                "before": m["before"]["compliance"],
                "after": m["after"]["compliance"],
                "value": f"{m['raw_value']} {m['raw_unit']}",
            }
            for m in report_body.get("measurement_diffs") or []
            if m.get("flipped")
        ][:10],
        "affected_metrics": [m.get("name") for m in (report_body.get("affected_metrics") or [])[:10]],
        "affected_wiki_titles": [w.get("title") for w in (report_body.get("affected_wiki_entries") or [])[:10]],
        "unknown_count": len(report_body.get("unknown_impact") or []),
    }
    payload = json.dumps(compact, ensure_ascii=False, default=str)

    if llm_caller is not None:
        try:
            candidate = llm_caller(payload)
            ok, reason = verify_impact_narrative(str(candidate or ""), report_body)
            if ok:
                return {
                    "text": str(candidate).strip(),
                    "source": "llm",
                    "grounded": True,
                    "model": "injected",
                    "fallback_reason": None,
                }
            return {
                "text": deterministic,
                "source": "llm_fallback",
                "grounded": False,
                "model": "injected",
                "fallback_reason": reason,
            }
        except Exception as exc:
            return {
                "text": deterministic,
                "source": "llm_fallback",
                "grounded": True,
                "model": None,
                "fallback_reason": str(exc) or type(exc).__name__,
            }

    from .conversation import live_profile
    from .providers import chat as provider_chat

    profile = live_profile()
    if profile is None:
        return {
            "text": deterministic,
            "source": "deterministic",
            "grounded": True,
            "model": None,
            "fallback_reason": "NO_ACTIVE_MODEL_PROFILE",
        }
    reply = provider_chat(profile, _NARRATIVE_SYSTEM_PROMPT, payload, temperature=0.2)
    if not reply.get("ok"):
        return {
            "text": deterministic,
            "source": "llm_fallback",
            "grounded": True,
            "model": reply.get("model"),
            "fallback_reason": str(reply.get("error_code") or "IMPACT_LLM_ERROR"),
        }
    ok, reason = verify_impact_narrative(reply.get("text") or "", report_body)
    if not ok:
        logging.warning("Impact narrative failed grounding (%s); falling back", reason)
        return {
            "text": deterministic,
            "source": "llm_fallback",
            "grounded": False,
            "model": reply.get("model"),
            "fallback_reason": reason,
        }
    return {
        "text": reply["text"].strip(),
        "source": "llm",
        "grounded": True,
        "model": reply.get("model"),
        "fallback_reason": None,
    }


def _finalize_report(
    *,
    kind: str,
    hypothetical: bool,
    target: dict,
    target_label: str,
    trigger_subtitle: str,
    diff: dict,
    total_evaluated: int,
    measurement_diffs: list[dict],
    affected_metrics: list[dict],
    affected_runs: list[dict],
    affected_wiki_entries: list[dict],
    affected_authority_rules: list[dict],
    unknown_impact: list[dict],
    summarize_with_llm: bool = False,
    llm_caller: Callable | None = None,
) -> dict:
    flipped_count = sum(1 for m in measurement_diffs if m.get("flipped"))
    worsened_count = sum(1 for m in measurement_diffs if m.get("direction") == "worsened")
    improved_count = sum(1 for m in measurement_diffs if m.get("direction") == "improved")

    summary = {
        "total_evaluated": total_evaluated,
        "flipped_count": flipped_count,
        "worsened_count": worsened_count,
        "improved_count": improved_count,
        "affected_runs_count": len(affected_runs),
        "affected_wiki_entries_count": len(affected_wiki_entries),
        "affected_metrics_count": len(affected_metrics),
        "affected_authority_rules_count": len(affected_authority_rules),
        "unknown_count": len(unknown_impact),
        "headline": "",
    }
    summary["headline"] = _deterministic_headline(
        kind=kind, target_label=target_label, summary=summary
    )
    blast_graph = build_blast_graph(
        kind=kind,
        trigger_title=target_label,
        trigger_subtitle=trigger_subtitle,
        measurement_diffs=measurement_diffs,
        affected_metrics=affected_metrics,
        affected_runs=affected_runs,
        affected_wiki_entries=affected_wiki_entries,
        affected_authority_rules=affected_authority_rules,
        unknown_impact=unknown_impact,
    )
    body = {
        "engine_version": IMPACT_ENGINE_VERSION,
        "kind": kind,
        "read_only": True,
        "hypothetical": hypothetical,
        "target": target,
        "diff": diff,
        "summary": summary,
        "measurement_diffs": measurement_diffs,
        "affected_metrics": affected_metrics,
        "affected_runs": affected_runs,
        "affected_wiki_entries": affected_wiki_entries,
        "affected_authority_rules": affected_authority_rules,
        "unknown_impact": unknown_impact,
        "blast_graph": blast_graph,
        "boundaries": _BOUNDARIES,
    }
    body["report_sha256"] = sha256_json(body, allow_nan=True, default=str)
    body["narrative"] = _build_narrative(
        body, summarize_with_llm=summarize_with_llm, llm_caller=llm_caller
    )
    return _plain(body)


# ---------------------------------------------------------------------------
# 4. Read-Only Database Helpers (Authorized Wiki Space + Public/Readonly Data)
# ---------------------------------------------------------------------------

def _load_industrial_context(read_dsn: str) -> dict:
    """Load industrial manifest, verified requirement/report PDF facts, SQL rows, and authority rules."""
    from .authority import basis_valid, load as load_authority
    from .field_store import read_verified_facts
    from .visibility import published_document_sql

    with db_cursor(read_dsn, isolation_level="REPEATABLE READ", readonly=True) as cur:
        cur.execute("SET LOCAL statement_timeout='5s'")
        cur.execute(
            "SELECT dataset_version,seed_sha256,pdf_sha256,provenance "
            "FROM demo_industrial.dataset_manifest WHERE dataset_version='industrial-demo-v1'"
        )
        manifest = cur.fetchone()
        if not manifest:
            fail("INDUSTRIAL_DATA_NOT_READY", 503, hint="industrial demo dataset is not seeded")

        gate = published_document_sql("document_assets", ("industrial_demo",))
        cur.execute(
            f"SELECT * FROM document_assets WHERE {gate.text} ORDER BY document_id",
            gate.params,
        )
        docs = [dict(d) for d in cur.fetchall()]

        facts: list[dict] = []
        for doc in docs:
            path = Path(doc.get("object_uri") or "").resolve()
            if (
                not path.is_relative_to(ROOT / "data/industrial_demo")
                or not path.is_file()
                or hashlib.sha256(path.read_bytes()).hexdigest() != doc["sha256"]
            ):
                continue
            for fact in read_verified_facts(doc, path, read_dsn, usable_only=True):
                if fact.get("metric") == "holding_temperature":
                    facts.append({**fact, "title": doc["title"], "collection": doc["collection"]})

        cur.execute("""
            SELECT b.batch_id, b.part_id, b.produced_at, b.recorded_revision,
                   m.measurement_id, m.operation_no, m.metric, m.value, m.unit,
                   m.measured_at, m.method, q.quality_id, q.report_id, q.method AS quality_method
            FROM demo_industrial.production_batches b
            JOIN demo_industrial.process_measurements m USING(batch_id)
            LEFT JOIN demo_industrial.quality_records q USING(measurement_id)
            WHERE m.metric = 'holding_temperature'
            ORDER BY b.batch_id, m.measurement_id
            LIMIT 1000
        """)
        raw_rows = _plain([dict(r) for r in cur.fetchall()])
        authority_rules = load_authority(cur)
        for rule in authority_rules:
            rule["basis_valid"] = rule["payload_valid"] and basis_valid(cur, rule["payload"]["basis"])

    return {
        "manifest": dict(manifest),
        "docs": docs,
        "requirements": [f for f in facts if f.get("fact_kind") == "requirement"],
        "reports": [f for f in facts if f.get("fact_kind") == "measurement"],
        "sql_rows": raw_rows,
        "authority_rules": authority_rules,
    }


def _authorized_wiki_impact(
    write_dsn: str,
    identity: dict,
    *,
    document_ids: set[str] | None = None,
    target_doc_version: int | None = None,
    run_ids: set[str] | None = None,
    source_id: str | None = None,
    entity_tokens: set[str] | None = None,
    scan_current_drift: bool = False,
) -> tuple[list[dict], list[dict]]:
    """Trace affected Wiki entries strictly within the caller's authorized Wiki space.

    Uses ``wiki_query.authorized_scope`` & ``entry_authorization_predicate`` so private
    entries of other users are never exposed or counted.
    """
    from . import wiki_query

    scope = wiki_query.authorized_scope(identity)
    auth_sql = wiki_query.entry_authorization_predicate(scope, alias="e")
    auth_params = wiki_query.authorization_params(scope)

    with db_cursor(write_dsn, isolation_level="REPEATABLE READ") as cur:
        cur.execute(
            f"""SELECT e.entry_id, e.entry_type, e.title, e.key_part, e.publication_status,
                       e.head_revision_id, e.updated_at,
                       {wiki_query.view_revision_sql('e')} AS view_revision_id
                FROM wiki_entries e
                WHERE e.space_id = %(space)s AND {auth_sql} AND e.publication_status <> 'archived'
                ORDER BY e.updated_at DESC, e.entry_id
                LIMIT 500""",
            {"space": scope["space_id"], **auth_params},
        )
        entries = [dict(r) for r in cur.fetchall()]
        if not entries:
            return [], []

        rev_ids = [e["view_revision_id"] for e in entries if e.get("view_revision_id")]
        rev_citations: dict[str, set[str]] = {}
        if rev_ids:
            cur.execute(
                """SELECT r.revision_id, citation ->> 'evidence_ref_id' AS evidence_ref_id
                   FROM wiki_revisions r, jsonb_array_elements(r.citations) AS citation
                   WHERE r.revision_id = ANY(%s)""",
                (rev_ids,),
            )
            for row in cur.fetchall():
                if row["evidence_ref_id"]:
                    rev_citations.setdefault(row["revision_id"], set()).add(row["evidence_ref_id"])

        all_ref_ids = sorted({ref for refs in rev_citations.values() for ref in refs})
        refs_by_id: dict[str, dict] = {}
        ref_runs: dict[str, set[str]] = {}
        if all_ref_ids:
            cur.execute(
                """SELECT * FROM wiki_evidence_refs
                   WHERE space_id = %s AND evidence_ref_id = ANY(%s)""",
                (scope["space_id"], all_ref_ids),
            )
            refs_by_id = {r["evidence_ref_id"]: dict(r) for r in cur.fetchall()}
            cur.execute(
                """SELECT evidence_ref_id, run_id FROM wiki_provenance_links
                   WHERE evidence_ref_id = ANY(%s) AND run_id IS NOT NULL""",
                (all_ref_ids,),
            )
            for row in cur.fetchall():
                ref_runs.setdefault(row["evidence_ref_id"], set()).add(row["run_id"])

        ref_rows = list(refs_by_id.values())
        documents, sources, snapshots = wiki_query._source_states(cur, ref_rows)

    affected_entries: list[dict] = []
    unknowns: list[dict] = []
    doc_id_set = set(document_ids or ())
    run_id_set = set(run_ids or ())
    token_set = {t.lower() for t in (entity_tokens or ()) if t}

    for entry in entries:
        rev_id = entry.get("view_revision_id")
        cited_ids = sorted(rev_citations.get(rev_id, ()))
        entry_refs = [refs_by_id[rid] for rid in cited_ids if rid in refs_by_id]

        current_verdicts: list[str] = []
        projected_verdicts: list[str] = []
        matched_reasons: list[str] = []
        linked_runs: set[str] = set()
        matched_refs: list[dict] = []
        has_incomplete_or_scoped = False

        for ref in entry_refs:
            rid = ref["evidence_ref_id"]
            r_runs = ref_runs.get(rid, set())
            if ref.get("run_scoped") and ref.get("run_scoped_run_id"):
                r_runs = r_runs | {ref["run_scoped_run_id"]}

            doc_state = documents.get(ref.get("source_ref"))
            cur_v = wiki_query.source_validity_verdict(
                ref,
                document_state=doc_state,
                source_state=(ref.get("source_ref") in sources) if ref.get("source_kind") == "sql" else None,
                snapshot_ids=snapshots,
            )
            current_verdicts.append(cur_v)

            proj_v = cur_v
            hit = False

            if doc_id_set and ref.get("source_kind") == "doc" and ref.get("source_ref") in doc_id_set:
                if scan_current_drift:
                    if cur_v in ("stale", "unavailable"):
                        hit = True
                        matched_reasons.append(
                            f"引用文档 {ref['source_ref']} 已漂移（当前状态 {cur_v}）"
                        )
                else:
                    sim_doc = dict(doc_state or {"doc_version": (ref.get("document_version") or 1)})
                    sim_doc["doc_version"] = (
                        int(target_doc_version)
                        if target_doc_version is not None
                        else int(sim_doc.get("doc_version") or 1) + 1
                    )
                    proj_v = wiki_query.source_validity_verdict(ref, document_state=sim_doc)
                    hit = True
                    matched_reasons.append(
                        f"引用文档 {ref['source_ref']} v{ref.get('document_version') or '?'} → 模拟 v{sim_doc['doc_version']}"
                    )

            if run_id_set and (r_runs & run_id_set):
                hit = True
                linked_runs |= (r_runs & run_id_set)
                matched_reasons.append(
                    f"溯源依赖受影响运行 {', '.join(sorted(r_runs & run_id_set)[:3])}"
                )
                if proj_v == "current":
                    proj_v = "stale"

            if source_id and ref.get("source_kind") == "sql" and ref.get("source_ref") == source_id:
                if ref.get("run_scoped"):
                    has_incomplete_or_scoped = True

            if token_set:
                haystack = f"{entry.get('title', '')} {entry.get('key_part', '')} {ref.get('excerpt', '')}".lower()
                hit_tokens = sorted(t for t in token_set if t in haystack)
                if hit_tokens and (ref.get("source_kind") == "sql" or ref.get("source_ref") in doc_id_set):
                    hit = True
                    matched_reasons.append(f"提及受影响对象 {', '.join(hit_tokens[:3])}")
                    if proj_v == "current":
                        proj_v = "stale"

            projected_verdicts.append(proj_v)
            if hit:
                matched_refs.append({
                    "evidence_ref_id": rid,
                    "source_kind": ref.get("source_kind"),
                    "source_ref": ref.get("source_ref"),
                    "document_version": ref.get("document_version"),
                    "current_validity": cur_v,
                    "projected_validity": proj_v,
                })
            elif ref.get("run_scoped") and (
                (doc_id_set and ref.get("source_kind") == "doc")
                or (source_id and ref.get("source_kind") == "sql")
            ):
                has_incomplete_or_scoped = True

        # Entry-level token match even when citations are empty or run-scoped.
        if not matched_reasons and token_set:
            entry_text = f"{entry.get('title', '')} {entry.get('key_part', '')}".lower()
            hit_tokens = sorted(t for t in token_set if t in entry_text)
            if hit_tokens:
                matched_reasons.append(f"词条身份匹配受影响对象 {', '.join(hit_tokens[:3])}")
                projected_verdicts.append("stale")

        if matched_reasons:
            affected_entries.append({
                "entry_id": entry["entry_id"],
                "entry_type": entry["entry_type"],
                "title": entry["title"],
                "publication_status": entry["publication_status"],
                "current_validity": wiki_query.aggregate_source_validity(current_verdicts),
                "projected_validity": wiki_query.aggregate_source_validity(projected_verdicts) or "stale",
                "reasons": sorted(set(matched_reasons)),
                "linked_run_ids": sorted(linked_runs),
                "matched_refs": matched_refs,
            })
        elif has_incomplete_or_scoped:
            unknowns.append({
                "object_kind": "wiki_entry",
                "object_id": entry["entry_id"],
                "label": entry["title"],
                "reason_code": "RUN_SCOPED_EVIDENCE_REF",
                "detail": "词条引用了缺少来源快照的 run_scoped 证据，无法自动确认是否受此次变更影响。",
            })

    affected_entries.sort(key=lambda e: (e["entry_id"],))
    return affected_entries, unknowns


def _find_document_runs(read_dsn: str, document_ids: set[str]) -> list[dict]:
    if not document_ids:
        return []
    with db_cursor(read_dsn, readonly=True) as cur:
        cur.execute(
            """SELECT DISTINCT r.run_id, r.question, r.status, r.started_at,
                      n.node_type, n.payload ->> 'document_version' AS recorded_version
               FROM evidence_nodes n
               JOIN runs r USING(run_id)
               WHERE (n.node_type = 'Document' AND n.ref_key = ANY(%s))
                  OR (n.node_type IN ('Document', 'Chunk', 'DocumentFact')
                      AND n.payload ->> 'document_id' = ANY(%s))
               ORDER BY r.started_at DESC, r.run_id DESC
               LIMIT 100""",
            (sorted(document_ids), sorted(document_ids)),
        )
        rows = [dict(r) for r in cur.fetchall()]
    by_run: dict[str, dict] = {}
    for row in rows:
        rid = row["run_id"]
        if rid not in by_run:
            by_run[rid] = {
                "run_id": rid,
                "question": row.get("question") or "",
                "status": row.get("status") or "",
                "started_at": row.get("started_at"),
                "recorded_version": row.get("recorded_version"),
                "reason": f"证据节点（{row['node_type']}）引用了该文档",
            }
    return sorted(by_run.values(), key=lambda x: x["run_id"])


def _find_industrial_runs(
    read_dsn: str,
    *,
    document_ids: set[str],
    part_id: str,
    affected_measurement_ids: set[str],
) -> list[dict]:
    with db_cursor(read_dsn, readonly=True) as cur:
        cur.execute(
            """SELECT DISTINCT r.run_id, r.question, r.status, r.started_at, n.node_type, n.ref_key
               FROM evidence_nodes n
               JOIN runs r USING(run_id)
               WHERE (n.node_type = 'VerificationCheck'
                      AND (n.ref_key = ANY(%s) OR n.payload ->> 'part_id' = %s))
                  OR (n.node_type = 'Document' AND n.ref_key = ANY(%s))
                  OR (n.node_type = 'DocumentFact' AND n.payload ->> 'entity_id' = %s)
               ORDER BY r.started_at DESC, r.run_id DESC
               LIMIT 100""",
            (sorted(affected_measurement_ids), part_id, sorted(document_ids), part_id),
        )
        rows = [dict(r) for r in cur.fetchall()]
    by_run: dict[str, dict] = {}
    for row in rows:
        rid = row["run_id"]
        is_direct_meas = row["node_type"] == "VerificationCheck" and row["ref_key"] in affected_measurement_ids
        if rid not in by_run:
            by_run[rid] = {
                "run_id": rid,
                "question": row.get("question") or "",
                "status": row.get("status") or "",
                "started_at": row.get("started_at"),
                "reason": (
                    f"直接核验了翻转测量 {row['ref_key']}"
                    if is_direct_meas
                    else f"引用了零件 {part_id} 工艺规范/核验证据"
                ),
            }
    return sorted(by_run.values(), key=lambda x: x["run_id"])


def _summarize_authority_rules(rules: list[dict], *, document_ids: set[str] | None = None,
                               part_id: str | None = None,
                               measurement_ids: set[str] | None = None) -> list[dict]:
    affected: list[dict] = []
    doc_ids = set(document_ids or ())
    meas_ids = set(measurement_ids or ())
    for rule in rules:
        payload = rule.get("payload") or {}
        ctx = payload.get("context") or {}
        scope = ctx.get("scope") or {}
        basis = payload.get("basis") or {}
        reasons: list[str] = []
        if doc_ids and basis.get("document_id") in doc_ids:
            reasons.append(f"依据文档 {basis.get('document_id')} 发生变更")
        if part_id and scope.get("part_id") == part_id:
            reasons.append(f"作用于零件 {part_id}")
        if meas_ids and scope.get("measurement_id") in meas_ids:
            reasons.append(f"绑定测量 {scope.get('measurement_id')} 状态发生变化")
        if reasons:
            affected.append({
                "rule_id": rule.get("rule_id"),
                "decision": rule.get("decision") or "pending",
                "selected_source": payload.get("selected_source"),
                "part_id": scope.get("part_id"),
                "measurement_id": scope.get("measurement_id"),
                "basis_document_id": basis.get("document_id"),
                "reasons": reasons,
            })
    affected.sort(key=lambda r: str(r.get("rule_id") or ""))
    return affected


# ---------------------------------------------------------------------------
# 5. Public Orchestrators (Called by FastAPI Router)
# ---------------------------------------------------------------------------

def list_targets(
    *,
    read_dsn: str | None = None,
    write_dsn: str | None = None,
    identity: dict | None = None,
) -> dict:
    """Return real selectable targets and one-click presets for the Impact Radar UI."""
    r_dsn = read_dsn or meta_read_dsn()
    from .visibility import published_document_sql
    from .knowledge import COLLECTIONS

    spec_revisions: list[dict] = []
    industrial_available = False
    try:
        ind = _load_industrial_context(r_dsn)
        industrial_available = True
        for req in sorted(ind["requirements"], key=lambda r: str(r.get("source_revision") or "")):
            rng = req.get("normalized_range") or {}
            spec_revisions.append({
                "revision_id": req.get("source_revision"),
                "fact_id": req.get("fact_id"),
                "document_id": req.get("document_id"),
                "part_id": req.get("entity_id"),
                "operation_no": req.get("operation_no"),
                "metric": req.get("metric"),
                "lower": rng.get("min"),
                "upper": rng.get("max"),
                "unit": req.get("raw_unit") or "degC",
                "valid_from": req.get("valid_from"),
                "valid_to": req.get("valid_to"),
                "approval_status": req.get("approval_status"),
            })
    except Exception:
        industrial_available = False

    documents: list[dict] = []
    sources: list[dict] = []
    with db_cursor(r_dsn, readonly=True) as cur:
        gate = published_document_sql("document_assets", sorted(COLLECTIONS))
        cur.execute(
            f"""SELECT document_id, title, collection, doc_version, file_type, status
                FROM document_assets
                WHERE {gate.text}
                ORDER BY collection, title
                LIMIT 200""",
            gate.params,
        )
        documents = [dict(r) for r in cur.fetchall()]

        cur.execute(
            """SELECT DISTINCT ON (s.source_id) s.source_id, s.snapshot_id, s.catalog_version,
                      d.name, d.description, d.schema_allowlist, d.table_allowlist
               FROM schema_snapshots s
               JOIN data_sources d USING (source_id)
               WHERE d.access_mode = 'readonly'
               ORDER BY s.source_id, s.catalog_version DESC"""
        )
        snaps = [dict(r) for r in cur.fetchall()]
        for snap in snaps:
            schemas = set(snap.get("schema_allowlist") or ())
            allow_tables = set(snap.get("table_allowlist") or ())
            cur.execute(
                """SELECT table_name, schema_name, column_name, data_type, business_name, sensitivity
                   FROM schema_columns
                   WHERE snapshot_id = %s
                   ORDER BY table_name, ordinal, column_name""",
                (snap["snapshot_id"],),
            )
            tables_map: dict[str, list[dict]] = {}
            for col in cur.fetchall():
                if schemas and col["schema_name"] not in schemas:
                    continue
                if allow_tables and col["table_name"] not in allow_tables:
                    continue
                if col["sensitivity"] == "restricted":
                    continue
                tables_map.setdefault(col["table_name"], []).append({
                    "column_name": col["column_name"],
                    "data_type": col["data_type"],
                    "business_name": col.get("business_name") or "",
                })
            sources.append({
                "source_id": snap["source_id"],
                "name": snap.get("name") or snap["source_id"],
                "snapshot_id": snap["snapshot_id"],
                "catalog_version": snap["catalog_version"],
                "tables": [
                    {"table_name": tname, "columns": cols}
                    for tname, cols in sorted(tables_map.items())
                ],
            })

    presets: list[dict] = []
    if any(r["revision_id"] == "A102-V2" for r in spec_revisions):
        presets.append({
            "id": "preset-a102-tighten-upper",
            "title": "A102-V2 温度上限收紧 5°C（860 → 855°C）",
            "description": "模拟工艺规范收紧上限：精准识别原本踩在 860°C 边界的批次 B011 翻转为超限，并追踪下游运行与 Wiki 词条。",
            "payload": {
                "kind": "spec_revision",
                "revision_id": "A102-V2",
                "lower": "840",
                "upper": "855",
                "unit": "degC",
                "valid_from": "2026-09-01T00:00:00+08:00",
                "valid_to": None,
                "approval_status": "approved",
                "summarize_with_llm": False,
            },
        })
        presets.append({
            "id": "preset-a102-resolve-overlap",
            "title": "消除 A102-V2 / V3 有效期重叠（V2 截止 9/15）",
            "description": "模拟给 A102-V2 补齐失效时间：验证原本因版本重叠处于待复核的批次 B004 立即改善为合规。",
            "payload": {
                "kind": "spec_revision",
                "revision_id": "A102-V2",
                "lower": "840",
                "upper": "860",
                "unit": "degC",
                "valid_from": "2026-09-01T00:00:00+08:00",
                "valid_to": "2026-09-15T00:00:00+08:00",
                "approval_status": "approved",
                "summarize_with_llm": False,
            },
        })
    if any(
        s["source_id"] == "demo_retail"
        and any(
            t["table_name"] == "order_items"
            and any(c["column_name"] == "quantity" for c in t["columns"])
            for t in s["tables"]
        )
        for s in sources
    ):
        presets.append({
            "id": "preset-retail-order-items-quantity",
            "title": "零售库 order_items.quantity 列口径变更血缘追踪",
            "description": "通过静态列级血缘反查引用 order_items.quantity 的销售额/销量/净销售额指标、历史 SQL 运行与关联 Wiki 词条。",
            "payload": {
                "kind": "schema_column",
                "source_id": "demo_retail",
                "table_name": "order_items",
                "column_name": "quantity",
                "change_kind": "definition_change",
                "summarize_with_llm": False,
            },
        })

    return _plain({
        "engine_version": IMPACT_ENGINE_VERSION,
        "industrial_available": industrial_available,
        "spec_revisions": spec_revisions,
        "documents": documents,
        "sources": sources,
        "presets": presets,
    })


def analyze_spec_revision(
    payload: dict,
    *,
    identity: dict,
    read_dsn: str | None = None,
    write_dsn: str | None = None,
    llm_caller: Callable | None = None,
) -> dict:
    """Trigger A: counterfactual industrial spec revision replay + downstream propagation."""
    r_dsn = read_dsn or meta_read_dsn()
    w_dsn = write_dsn or meta_write_dsn()
    revision_id = str(payload.get("revision_id") or "").strip()
    if not revision_id:
        fail("IMPACT_REQUEST_INVALID", 422, hint="revision_id is required")

    ind = _load_industrial_context(r_dsn)
    replay = replay_industrial_counterfactual(
        ind["sql_rows"],
        ind["requirements"],
        ind["reports"],
        ind["manifest"],
        ind["authority_rules"],
        target_revision_id=revision_id,
        proposed_changes=payload,
        authority_overrides=payload.get("authority_overrides"),
    )
    target_fact = replay["target_fact"]
    spec_diff = replay["spec_diff"]
    meas_diffs = replay["measurement_diffs"]
    part_id = str(target_fact.get("entity_id") or "")
    doc_ids = {str(target_fact["document_id"])} if target_fact.get("document_id") else set()
    flipped_meas_ids = {m["measurement_id"] for m in meas_diffs if m["flipped"]}
    flipped_batch_ids = {m["batch_id"] for m in meas_diffs if m["flipped"]}

    affected_runs = _find_industrial_runs(
        r_dsn,
        document_ids=doc_ids,
        part_id=part_id,
        affected_measurement_ids=flipped_meas_ids,
    )
    affected_rules = _summarize_authority_rules(
        ind["authority_rules"],
        document_ids=doc_ids,
        part_id=part_id,
        measurement_ids=flipped_meas_ids,
    )
    affected_wiki, wiki_unknowns = _authorized_wiki_impact(
        w_dsn,
        identity,
        document_ids=doc_ids,
        run_ids={r["run_id"] for r in affected_runs},
        source_id="demo_industrial",
        entity_tokens={part_id, revision_id, *flipped_batch_ids, *flipped_meas_ids},
    )

    before_rng = f"{spec_diff['before']['lower_degC']}..{spec_diff['before']['upper_degC']} degC"
    after_rng = f"{spec_diff['after']['lower_degC']}..{spec_diff['after']['upper_degC']} degC"
    return _finalize_report(
        kind="spec_revision",
        hypothetical=True,
        target={
            "revision_id": revision_id,
            "part_id": part_id,
            "operation_no": target_fact.get("operation_no"),
            "metric": target_fact.get("metric"),
            "document_id": target_fact.get("document_id"),
        },
        target_label=f"{revision_id}（{part_id} 工序 {target_fact.get('operation_no')}）",
        trigger_subtitle=f"{before_rng} → {after_rng}",
        diff=spec_diff,
        total_evaluated=len(meas_diffs),
        measurement_diffs=meas_diffs,
        affected_metrics=[],
        affected_runs=affected_runs,
        affected_wiki_entries=affected_wiki,
        affected_authority_rules=affected_rules,
        unknown_impact=wiki_unknowns,
        summarize_with_llm=bool(payload.get("summarize_with_llm")),
        llm_caller=llm_caller,
    )


def analyze_document_version(
    payload: dict,
    *,
    identity: dict,
    read_dsn: str | None = None,
    write_dsn: str | None = None,
    llm_caller: Callable | None = None,
) -> dict:
    """Trigger B: document version bump simulation or live drift scan."""
    r_dsn = read_dsn or meta_read_dsn()
    w_dsn = write_dsn or meta_write_dsn()
    document_id = str(payload.get("document_id") or "").strip()
    if not document_id:
        fail("IMPACT_REQUEST_INVALID", 422, hint="document_id is required")

    from .authority import load as load_authority
    from .visibility import is_published

    with db_cursor(r_dsn, readonly=True) as cur:
        cur.execute("SELECT * FROM document_assets WHERE document_id=%s", (document_id,))
        doc = cur.fetchone()
        if not is_published(doc):
            fail("IMPACT_TARGET_NOT_FOUND", 404, hint=f"published document {document_id!r} not found")
        doc = dict(doc)
        authority_rules = load_authority(cur)

    scan_drift = bool(payload.get("scan_current_drift"))
    current_version = int(doc.get("doc_version") or 1)
    target_version = (
        current_version
        if scan_drift
        else int(payload.get("target_version") or (current_version + 1))
    )
    if not scan_drift and target_version <= current_version:
        fail("IMPACT_REQUEST_INVALID", 422, hint="target_version must exceed current document version")

    affected_runs = _find_document_runs(r_dsn, {document_id})
    affected_rules = _summarize_authority_rules(authority_rules, document_ids={document_id})
    affected_wiki, wiki_unknowns = _authorized_wiki_impact(
        w_dsn,
        identity,
        document_ids={document_id},
        target_doc_version=target_version,
        run_ids=set() if scan_drift else {r["run_id"] for r in affected_runs},
        scan_current_drift=scan_drift,
    )

    diff = {
        "document_id": document_id,
        "title": doc["title"],
        "collection": doc["collection"],
        "mode": "current_drift_scan" if scan_drift else "simulated_version_bump",
        "before_version": current_version,
        "after_version": target_version,
    }
    subtitle = (
        f"当前 v{current_version} 实时漂移扫描"
        if scan_drift
        else f"模拟换版 v{current_version} → v{target_version}"
    )
    return _finalize_report(
        kind="document_version",
        hypothetical=not scan_drift,
        target={
            "document_id": document_id,
            "title": doc["title"],
            "collection": doc["collection"],
            "doc_version": current_version,
        },
        target_label=doc["title"],
        trigger_subtitle=subtitle,
        diff=diff,
        total_evaluated=len(affected_runs) + len(affected_wiki) + len(affected_rules),
        measurement_diffs=[],
        affected_metrics=[],
        affected_runs=affected_runs,
        affected_wiki_entries=affected_wiki,
        affected_authority_rules=affected_rules,
        unknown_impact=wiki_unknowns,
        summarize_with_llm=bool(payload.get("summarize_with_llm")),
        llm_caller=llm_caller,
    )


def analyze_schema_column(
    payload: dict,
    *,
    identity: dict,
    read_dsn: str | None = None,
    write_dsn: str | None = None,
    llm_caller: Callable | None = None,
) -> dict:
    """Trigger C: static column-level lineage blast-radius scan (P3-9)."""
    r_dsn = read_dsn or meta_read_dsn()
    w_dsn = write_dsn or meta_write_dsn()
    source_id = str(payload.get("source_id") or "").strip()
    table_name = str(payload.get("table_name") or "").strip()
    column_name = str(payload.get("column_name") or "").strip()
    change_kind = str(payload.get("change_kind") or "definition_change").strip()
    if not source_id or not table_name or not column_name:
        fail("IMPACT_REQUEST_INVALID", 422, hint="source_id, table_name, and column_name are required")

    from .authority import load as load_authority
    from .catalog import Catalog

    try:
        catalog = Catalog(r_dsn, source_id)
    except ValueError:
        fail("IMPACT_SOURCE_NOT_FOUND", 404, hint=f"readonly catalog {source_id!r} not found")

    if (table_name, column_name) not in catalog.columns:
        fail("IMPACT_TARGET_NOT_FOUND", 404, hint=f"column {table_name}.{column_name} not in catalog {source_id}")

    col_meta = catalog.columns[(table_name, column_name)]
    affected_metrics, metric_unknowns = classify_metric_column_impact(
        catalog.metrics, catalog, table_name=table_name, column_name=column_name
    )

    with db_cursor(r_dsn, readonly=True) as cur:
        if source_id == "demo_industrial":
            cur.execute(
                """SELECT n.evidence_id, r.run_id, r.question, r.status, r.started_at,
                          n.payload ->> 'sql' AS sql, n.payload ->> 'sql_hash' AS sql_hash
                   FROM evidence_nodes n
                   JOIN runs r USING(run_id)
                   WHERE n.node_type = 'SQLQuery'
                     AND (n.payload ->> 'source_id' = %s OR n.payload ->> 'sql' ILIKE '%demo_industrial%')
                   ORDER BY r.started_at DESC, r.run_id DESC
                   LIMIT 200""",
                (source_id,),
            )
        else:
            cur.execute(
                """SELECT n.evidence_id, r.run_id, r.question, r.status, r.started_at,
                          n.payload ->> 'sql' AS sql, n.payload ->> 'sql_hash' AS sql_hash
                   FROM evidence_nodes n
                   JOIN runs r USING(run_id)
                   WHERE n.node_type = 'SQLQuery'
                     AND (n.payload ->> 'source_id' = %s
                          OR (n.payload ->> 'source_id' IS NULL AND n.payload ->> 'source_snapshot_id' LIKE %s))
                   ORDER BY r.started_at DESC, r.run_id DESC
                   LIMIT 200""",
                (source_id, f"snap-{source_id}-%"),
            )
        sql_runs = [dict(r) for r in cur.fetchall()]
        authority_rules = load_authority(cur) if source_id == "demo_industrial" else []

    affected_runs, run_unknowns = classify_sql_runs_column_impact(
        sql_runs, catalog, table_name=table_name, column_name=column_name
    )
    affected_wiki, wiki_unknowns = _authorized_wiki_impact(
        w_dsn,
        identity,
        run_ids={r["run_id"] for r in affected_runs},
        source_id=source_id,
    )
    affected_rules = (
        _summarize_authority_rules(authority_rules, part_id=None)
        if source_id == "demo_industrial" and table_name in ("process_measurements", "production_batches")
        else []
    )
    if source_id == "demo_industrial" and table_name in ("process_measurements", "production_batches"):
        # Include all registered industrial authority rules as impacted by measurement table schema change.
        affected_rules = [
            {
                "rule_id": rule.get("rule_id"),
                "decision": rule.get("decision") or "pending",
                "selected_source": (rule.get("payload") or {}).get("selected_source"),
                "part_id": ((rule.get("payload") or {}).get("context") or {}).get("scope", {}).get("part_id"),
                "measurement_id": ((rule.get("payload") or {}).get("context") or {}).get("scope", {}).get("measurement_id"),
                "basis_document_id": ((rule.get("payload") or {}).get("basis") or {}).get("document_id"),
                "reasons": [f"工业生产表 {table_name}.{column_name} 发生结构/口径变更"],
            }
            for rule in sorted(authority_rules, key=lambda r: str(r.get("rule_id") or ""))
        ]

    unknowns = [*metric_unknowns, *run_unknowns, *wiki_unknowns]
    diff = {
        "source_id": source_id,
        "snapshot_id": catalog.snapshot_id,
        "catalog_version": catalog.version,
        "table_name": table_name,
        "column_name": column_name,
        "data_type": col_meta.get("data_type"),
        "business_name": col_meta.get("business_name"),
        "change_kind": change_kind,
    }
    change_labels = {
        "definition_change": "口径变更",
        "type_change": "数据类型变更",
        "unit_change": "计量单位变更",
        "rename_or_drop": "重命名或下线",
    }
    return _finalize_report(
        kind="schema_column",
        hypothetical=True,
        target={
            "source_id": source_id,
            "table_name": table_name,
            "column_name": column_name,
            "snapshot_id": catalog.snapshot_id,
        },
        target_label=f"{source_id}.{table_name}.{column_name}",
        trigger_subtitle=f"{change_labels.get(change_kind, change_kind)} · {col_meta.get('data_type') or ''}",
        diff=diff,
        total_evaluated=len(catalog.metrics) + len(sql_runs),
        measurement_diffs=[],
        affected_metrics=affected_metrics,
        affected_runs=affected_runs,
        affected_wiki_entries=affected_wiki,
        affected_authority_rules=affected_rules,
        unknown_impact=unknowns,
        summarize_with_llm=bool(payload.get("summarize_with_llm")),
        llm_caller=llm_caller,
    )


def analyze(
    payload: dict,
    *,
    identity: dict,
    read_dsn: str | None = None,
    write_dsn: str | None = None,
    llm_caller: Callable | None = None,
) -> dict:
    """Unified dispatch entry point for ``POST /v1/impact/analyze``."""
    kind = str((payload or {}).get("kind") or "").strip()
    if kind == "spec_revision":
        return analyze_spec_revision(
            payload, identity=identity, read_dsn=read_dsn, write_dsn=write_dsn, llm_caller=llm_caller
        )
    if kind == "document_version":
        return analyze_document_version(
            payload, identity=identity, read_dsn=read_dsn, write_dsn=write_dsn, llm_caller=llm_caller
        )
    if kind == "schema_column":
        return analyze_schema_column(
            payload, identity=identity, read_dsn=read_dsn, write_dsn=write_dsn, llm_caller=llm_caller
        )
    fail("IMPACT_KIND_UNSUPPORTED", 422, hint=f"unsupported impact kind: {kind!r}")
