"""Tests for the change-aware Blast-Radius Radar & Counterfactual Replay engine.

Covers four verification layers:
1. Pure-logic offline tests (zero DB, zero LLM): counterfactual spec flips on real
   ``seed_v1.json`` fixtures (boundary tighten, Kelvin conversion, validity overlap
   resolution, authority override), invalid input fail-closed errors, static column
   lineage on metrics & SQL runs (including explicit ``unknown_impact``), deterministic
   ``report_sha256`` idempotency, and grounded narrative verification.
2. Default-deny API security tests: anonymous 401, missing CSRF / cross-origin 403,
   and ``Cache-Control: no-store`` enforcement on ``/v1/impact/*``.
3. Database-backed end-to-end tests (isolated PostgreSQL): ``list_targets``, all three
   triggers (``spec_revision``, ``document_version``, ``schema_column``), zero DB
   mutation guarantee, and strict Wiki space isolation across users.
4. Frontend static contract tests: ``GovernancePage.vue`` tab wiring, ``/impact`` route,
   read-only boundary notice, and ``unknown_impact`` rendering.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from datamind import api as api_module
from datamind import impact, wiki
from datamind.auth import DEMO_CSRF
from datamind.common.db import db_cursor, meta_read_dsn, meta_write_dsn

ROOT = Path(__file__).resolve().parents[1]
SEED_PATH = ROOT / "data" / "industrial_demo" / "seed_v1.json"


def _seed_industrial_fixtures():
    """Convert real ``seed_v1.json`` rows into ``industrial_rules.evaluate`` input shapes."""
    seed = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    batches = {b["batch_id"]: b for b in seed["batches"]}
    qualities = {q["measurement_id"]: q for q in seed["quality_records"]}
    sql_rows = []
    for m in seed["measurements"]:
        b = batches[m["batch_id"]]
        q = qualities.get(m["measurement_id"])
        sql_rows.append({
            "batch_id": m["batch_id"],
            "part_id": b["part_id"],
            "produced_at": b["produced_at"],
            "recorded_revision": b["recorded_revision"],
            "measurement_id": m["measurement_id"],
            "operation_no": m["operation_no"],
            "metric": m["metric"],
            "value": m["value"],
            "unit": m["unit"],
            "measured_at": m["measured_at"],
            "method": m["method"],
            "quality_id": q["quality_id"] if q else None,
            "report_id": q["report_id"] if q else None,
            "quality_method": q["method"] if q else None,
        })
    requirements = []
    for rev in seed["revisions"]:
        requirements.append({
            "fact_id": f"ifact-{rev['revision_id']}",
            "document_id": "doc-industrial-demo",
            "document_version": 1,
            "fact_kind": "requirement",
            "entity_id": rev["part_id"],
            "operation_no": rev["operation_no"],
            "metric": rev["metric"],
            "source_revision": rev["revision_id"],
            "approval_status": rev["approval_status"],
            "valid_from": rev["valid_from"],
            "valid_to": rev["valid_to"],
            "raw_unit": rev["unit"],
            "normalized_unit": "degC",
            "normalized_range": {
                "min": str(rev["lower"]),
                "max": str(rev["upper"]),
                "min_inclusive": True,
                "max_inclusive": True,
            },
            "method": rev["method"],
        })
    reports = []
    for rep in seed.get("report_measurements", []):
        reports.append({
            "fact_id": f"ifact-rep-{rep['measurement_id']}",
            "document_id": "doc-industrial-demo",
            "document_version": 1,
            "fact_kind": "measurement",
            "entity_id": rep["part_id"],
            "operation_no": rep["operation_no"],
            "batch_id": rep["batch_id"],
            "measurement_id": rep["measurement_id"],
            "report_id": rep["report_id"],
            "metric": rep["metric"],
            "measured_at": rep["measured_at"],
            "method": rep["method"],
            "raw_value": str(rep["value"]),
            "raw_unit": rep["unit"],
            "approval_status": rep.get("approval_status", "approved"),
        })
    dataset = {
        "dataset_version": seed["dataset_version"],
        "seed_sha256": "0" * 64,
        "pdf_sha256": "1" * 64,
    }
    return sql_rows, requirements, reports, dataset


def _fake_retail_catalog():
    return SimpleNamespace(
        source_id="demo_retail",
        snapshot_id="snap-demo_retail-test",
        version=1,
        tables={
            "orders": {"table_name": "orders", "schema_name": "public"},
            "customers": {"table_name": "customers", "schema_name": "public"},
        },
        columns={
            ("orders", "order_id"): {"data_type": "integer", "business_name": "订单ID"},
            ("orders", "customer_id"): {"data_type": "integer", "business_name": "客户ID"},
            ("orders", "amount"): {"data_type": "numeric", "business_name": "订单金额"},
            ("orders", "status"): {"data_type": "text", "business_name": "订单状态"},
            ("customers", "customer_id"): {"data_type": "integer", "business_name": "客户ID"},
            ("customers", "region"): {"data_type": "text", "business_name": "大区"},
        },
    )


def _db_available() -> bool:
    try:
        with db_cursor(meta_read_dsn(), readonly=True) as cur:
            cur.execute("SELECT 1")
            return cur.fetchone() is not None
    except Exception:
        return False


DB = _db_available()


class ImpactPureLogicTests(unittest.TestCase):
    """Zero-DB, zero-LLM deterministic tests for counterfactual replay & static lineage."""

    def test_tighten_upper_bound_flips_exact_boundary_batch_b011(self):
        sql_rows, requirements, reports, dataset = _seed_industrial_fixtures()
        out = impact.replay_industrial_counterfactual(
            sql_rows, requirements, reports, dataset, [],
            target_revision_id="A102-V2",
            proposed_changes={"lower": "840", "upper": "855", "unit": "degC"},
        )
        by_id = {d["measurement_id"]: d for d in out["measurement_diffs"]}
        # B011 / M011-1 is measured at 860 degC: within_range under [840, 860], flips to out_of_range under [840, 855].
        m011 = by_id["M011-1"]
        self.assertTrue(m011["flipped"])
        self.assertEqual(m011["direction"], "worsened")
        self.assertEqual(m011["severity"], "critical")
        self.assertEqual(m011["before"]["compliance"], "within_range")
        self.assertEqual(m011["after"]["compliance"], "out_of_range")
        self.assertIn("860 <= 855", m011["after"]["expression"])
        # B002 / M002-1 is 1123.15 K (= 850 degC): stays within_range under [840, 855].
        self.assertFalse(by_id["M002-1"]["flipped"])

    def test_tighten_upper_below_850_also_flips_kelvin_converted_batch_b002(self):
        sql_rows, requirements, reports, dataset = _seed_industrial_fixtures()
        out = impact.replay_industrial_counterfactual(
            sql_rows, requirements, reports, dataset, [],
            target_revision_id="A102-V2",
            proposed_changes={"lower": "840", "upper": "848", "unit": "degC"},
        )
        by_id = {d["measurement_id"]: d for d in out["measurement_diffs"]}
        m002 = by_id["M002-1"]
        self.assertEqual(m002["raw_unit"], "K")
        self.assertTrue(m002["flipped"])
        self.assertEqual(m002["before"]["compliance"], "within_range")
        self.assertEqual(m002["after"]["compliance"], "out_of_range")

    def test_resolving_v2_v3_validity_overlap_improves_b004_to_within_range(self):
        sql_rows, requirements, reports, dataset = _seed_industrial_fixtures()
        out = impact.replay_industrial_counterfactual(
            sql_rows, requirements, reports, dataset, [],
            target_revision_id="A102-V2",
            proposed_changes={"valid_to": "2026-09-15T00:00:00+08:00"},
        )
        by_id = {d["measurement_id"]: d for d in out["measurement_diffs"]}
        m004 = by_id["M004-1"]
        self.assertTrue(m004["flipped"])
        self.assertEqual(m004["direction"], "improved")
        self.assertEqual(m004["severity"], "improved")
        self.assertEqual(m004["before"]["compliance"], "needs_review")
        self.assertEqual(m004["after"]["compliance"], "within_range")
        self.assertEqual(m004["after"]["applicable_revision"], "A102-V3")

    def test_invalid_spec_changes_fail_closed_with_stable_error_code(self):
        _, requirements, _, _ = _seed_industrial_fixtures()
        base = next(r for r in requirements if r["source_revision"] == "A102-V2")
        for bad in (
            {"lower": "900", "upper": "850", "unit": "degC"},
            {"lower": "840", "upper": "860", "unit": "sensorX"},
            {"valid_from": "2026-10-01T00:00:00+08:00", "valid_to": "2026-09-01T00:00:00+08:00"},
            {"approval_status": "magic"},
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(HTTPException) as caught:
                    impact.diff_spec_requirement(base, bad)
                self.assertEqual(caught.exception.status_code, 422)
                self.assertEqual(caught.exception.detail["error_code"], "IMPACT_SPEC_INVALID")

    def test_static_column_lineage_classifies_affected_and_preserves_unknowns(self):
        catalog = _fake_retail_catalog()
        metrics = [
            {"metric_id": "m-gmv", "name": "销售额", "source_id": "demo_retail", "expression_sql": "SUM(orders.amount)"},
            {"metric_id": "m-cnt", "name": "订单数", "source_id": "demo_retail", "expression_sql": "COUNT(orders.order_id)"},
            {"metric_id": "m-bad", "name": "未知口径", "source_id": "demo_retail", "expression_sql": "SUM(mystery_col)"},
        ]
        affected_m, unknown_m = impact.classify_metric_column_impact(
            metrics, catalog, table_name="orders", column_name="amount"
        )
        self.assertEqual([m["metric_id"] for m in affected_m], ["m-gmv"])
        self.assertEqual([u["object_id"] for u in unknown_m], ["m-bad"])

        sql_runs = [
            {
                "evidence_id": "ev-1",
                "run_id": "run-hit",
                "question": "各区域销售额",
                "status": "COMPLETED",
                "sql": "SELECT c.region AS region, SUM(o.amount) AS total_sales FROM orders o JOIN customers c ON o.customer_id = c.customer_id GROUP BY c.region",
                "sql_hash": "h1",
            },
            {
                "evidence_id": "ev-2",
                "run_id": "run-miss",
                "question": "各区域订单数",
                "status": "COMPLETED",
                "sql": "SELECT c.region AS region, COUNT(o.order_id) AS cnt FROM orders o JOIN customers c ON o.customer_id = c.customer_id GROUP BY c.region",
                "sql_hash": "h2",
            },
            {
                "evidence_id": "ev-3",
                "run_id": "run-unknown",
                "question": "旧未解析查询",
                "status": "COMPLETED",
                "sql": "SELECT * FROM ghost_table",
                "sql_hash": "h3",
            },
        ]
        affected_r, unknown_r = impact.classify_sql_runs_column_impact(
            sql_runs, catalog, table_name="orders", column_name="amount"
        )
        self.assertEqual([r["run_id"] for r in affected_r], ["run-hit"])
        self.assertEqual(affected_r[0]["matched_outputs"], [{"output_column": "total_sales", "kind": "aggregate"}])
        self.assertEqual([u["object_id"] for u in unknown_r], ["run-unknown"])

    def test_report_digest_is_idempotent_and_narrative_guard_rejects_hallucinations(self):
        common_kwargs = dict(
            kind="spec_revision",
            hypothetical=True,
            target={"revision_id": "A102-V2", "part_id": "A102"},
            target_label="A102-V2（A102 工序 30）",
            trigger_subtitle="840..860 degC → 840..855 degC",
            diff={"changed_fields": [{"field": "upper_degC", "before": "860", "after": "855"}]},
            total_evaluated=13,
            measurement_diffs=[],
            affected_metrics=[],
            affected_runs=[],
            affected_wiki_entries=[],
            affected_authority_rules=[],
            unknown_impact=[],
        )
        r1 = impact._finalize_report(**common_kwargs)
        r2 = impact._finalize_report(**common_kwargs)
        self.assertEqual(r1["report_sha256"], r2["report_sha256"])
        # Empty list honesty wording: never claims "zero impact".
        self.assertIn("不代表绝对无影响", r1["summary"]["headline"])
        self.assertEqual(r1["narrative"]["source"], "deterministic")

        # Hallucinated batch id or number in LLM summary falls back to deterministic headline.
        r_bad_num = impact._finalize_report(
            **common_kwargs,
            summarize_with_llm=True,
            llm_caller=lambda _p: "共有 999 个批次翻转为超限。",
        )
        self.assertEqual(r_bad_num["narrative"]["source"], "llm_fallback")
        self.assertFalse(r_bad_num["narrative"]["grounded"])
        self.assertIn("UNGROUNDED_IMPACT_NUMBER", r_bad_num["narrative"]["fallback_reason"])

        r_bad_id = impact._finalize_report(
            **common_kwargs,
            summarize_with_llm=True,
            llm_caller=lambda _p: "受影响批次包括 B999，共评估 13 条测量。",
        )
        self.assertEqual(r_bad_id["narrative"]["source"], "llm_fallback")
        self.assertEqual(r_bad_id["narrative"]["fallback_reason"], "INVENTED_IMPACT_ID:B999")

        r_good = impact._finalize_report(
            **common_kwargs,
            summarize_with_llm=True,
            llm_caller=lambda _p: "本次评估 13 条测量，暂未发现受影响对象，建议关注后续版本变动。",
        )
        self.assertEqual(r_good["narrative"]["source"], "llm")
        self.assertTrue(r_good["narrative"]["grounded"])


class ImpactApiSecurityTests(unittest.TestCase):
    """Default-deny authentication, CSRF, and no-store cache headers on /v1/impact/*."""

    def setUp(self):
        self._prev = os.environ.pop("DATAMIND_LOCAL_NO_LOGIN", None)
        self.addCleanup(self._restore)

    def _restore(self):
        if self._prev is not None:
            os.environ["DATAMIND_LOCAL_NO_LOGIN"] = self._prev

    def test_anonymous_requests_are_rejected_and_mutations_require_csrf(self):
        with TestClient(api_module.app, client=("203.0.113.9", 41800)) as anon:
            r_get = anon.get("/v1/impact/targets")
            r_post = anon.post(
                "/v1/impact/analyze",
                json={"kind": "schema_column", "source_id": "demo_retail", "table_name": "orders", "column_name": "amount"},
            )
        self.assertEqual(r_get.status_code, 401)
        self.assertEqual(r_get.json()["detail"]["error_code"], "LOGIN_REQUIRED")
        self.assertEqual(r_post.status_code, 401)

        from datamind import auth as auth_mod

        with patch.object(auth_mod, "ensure_demo_user", return_value=auth_mod.demo_identity()):
            with TestClient(api_module.app, client=("127.0.0.1", 51234)) as local:
                r_no_csrf = local.post(
                    "/v1/impact/analyze",
                    json={"kind": "schema_column", "source_id": "demo_retail", "table_name": "orders", "column_name": "amount"},
                )
                r_bad_origin = local.post(
                    "/v1/impact/analyze",
                    headers={"X-CSRF-Token": DEMO_CSRF, "Origin": "https://evil.example"},
                    json={"kind": "schema_column", "source_id": "demo_retail", "table_name": "orders", "column_name": "amount"},
                )
        self.assertEqual(r_no_csrf.status_code, 403)
        self.assertEqual(r_no_csrf.json()["detail"]["error_code"], "CSRF_REQUIRED")
        self.assertEqual(r_bad_origin.status_code, 403)
        self.assertEqual(r_bad_origin.json()["detail"]["error_code"], "ORIGIN_NOT_ALLOWED")

    def test_no_store_policy_covers_impact_routes(self):
        self.assertTrue(api_module._no_store_path("/v1/impact/targets"))
        self.assertTrue(api_module._no_store_path("/v1/impact/analyze"))


@unittest.skipUnless(DB, "datamind_meta PostgreSQL not reachable")
class ImpactDatabaseIntegrationTests(unittest.TestCase):
    """End-to-end DB tests across all three triggers and Wiki space authorization."""

    def test_targets_and_three_triggers_run_readonly_without_mutating_db(self):
        with db_cursor(meta_write_dsn()) as cur:
            cur.execute("SELECT count(*) AS n FROM runs")
            runs_before = cur.fetchone()["n"]
            cur.execute("SELECT count(*) AS n FROM wiki_entries")
            wiki_before = cur.fetchone()["n"]

        with TestClient(api_module.app, client=("127.0.0.1", 51235)) as client:
            t_res = client.get("/v1/impact/targets")
            self.assertEqual(t_res.status_code, 200, t_res.text)
            self.assertEqual(t_res.headers.get("cache-control"), "no-store")
            targets = t_res.json()
            self.assertEqual(targets["engine_version"], impact.IMPACT_ENGINE_VERSION)
            self.assertTrue(targets["industrial_available"])
            self.assertGreaterEqual(len(targets["presets"]), 2)

            # Trigger A: A102-V2 tighten upper bound 860 -> 855 degC
            spec_res = client.post(
                "/v1/impact/analyze",
                headers={"X-CSRF-Token": DEMO_CSRF},
                json={
                    "kind": "spec_revision",
                    "revision_id": "A102-V2",
                    "lower": "840",
                    "upper": "855",
                    "unit": "degC",
                },
            )
            self.assertEqual(spec_res.status_code, 200, spec_res.text)
            self.assertEqual(spec_res.headers.get("cache-control"), "no-store")
            spec_body = spec_res.json()
            self.assertTrue(spec_body["read_only"])
            self.assertGreaterEqual(spec_body["summary"]["flipped_count"], 1)
            by_meas = {m["measurement_id"]: m for m in spec_body["measurement_diffs"]}
            self.assertEqual(by_meas["M011-1"]["before"]["compliance"], "within_range")
            self.assertEqual(by_meas["M011-1"]["after"]["compliance"], "out_of_range")

            # Trigger B: document version bump on first published document
            self.assertTrue(targets["documents"])
            doc0 = targets["documents"][0]
            doc_res = client.post(
                "/v1/impact/analyze",
                headers={"X-CSRF-Token": DEMO_CSRF},
                json={
                    "kind": "document_version",
                    "document_id": doc0["document_id"],
                    "target_version": int(doc0["doc_version"]) + 1,
                },
            )
            self.assertEqual(doc_res.status_code, 200, doc_res.text)
            self.assertEqual(doc_res.json()["kind"], "document_version")

            # Trigger C: schema column lineage on demo_retail.order_items.quantity
            schema_res = client.post(
                "/v1/impact/analyze",
                headers={"X-CSRF-Token": DEMO_CSRF},
                json={
                    "kind": "schema_column",
                    "source_id": "demo_retail",
                    "table_name": "order_items",
                    "column_name": "quantity",
                    "change_kind": "definition_change",
                },
            )
            self.assertEqual(schema_res.status_code, 200, schema_res.text)
            schema_body = schema_res.json()
            self.assertEqual(schema_body["kind"], "schema_column")
            metric_ids = {m["metric_id"] for m in schema_body["affected_metrics"]}
            self.assertTrue(
                {"demo_retail.sales_amount", "demo_retail.units_sold", "demo_retail.net_sales"} <= metric_ids,
                metric_ids,
            )

        with db_cursor(meta_write_dsn()) as cur:
            cur.execute("SELECT count(*) AS n FROM runs")
            self.assertEqual(cur.fetchone()["n"], runs_before)
            cur.execute("SELECT count(*) AS n FROM wiki_entries")
            self.assertEqual(cur.fetchone()["n"], wiki_before)

    def test_wiki_impact_enforces_user_space_isolation(self):
        """User B must never see Wiki entries belonging to User A's space."""
        from datamind import auth as auth_mod

        dsn = meta_write_dsn()
        # Provision two isolated non-admin viewers and clean up afterwards.
        uid_a = auth_mod.provision("impact_user_a", "Impact A", "ImpactPass12345!", ["viewer"], dsn)
        uid_b = auth_mod.provision("impact_user_b", "Impact B", "ImpactPass12345!", ["viewer"], dsn)
        space_a = wiki.space_for_user(uid_a)
        entry_id = wiki.entry_id()
        rev_id = wiki.revision_id()
        ref_id = "wev-" + ("a" * 24)
        self.addCleanup(self._cleanup_users_and_wiki, dsn, [uid_a, uid_b], [entry_id], [ref_id])

        with db_cursor(dsn, dict_rows=False) as cur:
            cur.execute(
                """INSERT INTO wiki_evidence_refs(
                       evidence_ref_id, space_id, evidence_fingerprint, source_kind, source_ref,
                       source_sha256, document_version, locator_kind, locator, record_sha256,
                       excerpt, raw_node_types, supported, run_scoped)
                   VALUES (%s,%s,%s,'doc','doc-impact-iso',%s,1,'text_span',%s,%s,'excerpt',ARRAY['Document'],TRUE,FALSE)""",
                (ref_id, space_a, "1" * 64, "2" * 64, json.dumps({"block_id": "blk-1"}), "3" * 64),
            )
            cur.execute(
                """INSERT INTO wiki_entries(
                       entry_id, space_id, namespace, entry_type, key_part, confirmation,
                       title, owner_id, publication_status)
                   VALUES (%s,%s,'demo','norm','doc-impact-iso:v1','confirmed','私有规范词条',%s,'draft')""",
                (entry_id, space_a, uid_a),
            )
            cur.execute(
                """INSERT INTO wiki_revisions(
                       revision_id, entry_id, base_revision_id, title, body_markdown,
                       body_sha256, citations, author_id, generation_method, publication_status)
                   VALUES (%s,%s,NULL,'私有规范词条','正文',%s,%s,%s,'human','draft')""",
                (
                    rev_id,
                    entry_id,
                    wiki.sha256_text("正文"),
                    json.dumps([{"marker": "[1]", "evidence_ref_id": ref_id}]),
                    uid_a,
                ),
            )

        id_a = {"user_id": uid_a, "roles": ["viewer"]}
        id_b = {"user_id": uid_b, "roles": ["viewer"]}
        affected_a, _ = impact._authorized_wiki_impact(
            dsn, id_a, document_ids={"doc-impact-iso"}, target_doc_version=2
        )
        affected_b, _ = impact._authorized_wiki_impact(
            dsn, id_b, document_ids={"doc-impact-iso"}, target_doc_version=2
        )
        self.assertEqual([e["entry_id"] for e in affected_a], [entry_id])
        self.assertEqual(affected_a[0]["projected_validity"], "stale")
        self.assertEqual(affected_b, [])

    @staticmethod
    def _cleanup_users_and_wiki(dsn: str, user_ids: list[str], entry_ids: list[str], ref_ids: list[str]):
        with db_cursor(dsn, dict_rows=False) as cur:
            cur.execute("DELETE FROM wiki_entries WHERE entry_id = ANY(%s)", (entry_ids,))
            cur.execute("DELETE FROM wiki_evidence_refs WHERE evidence_ref_id = ANY(%s)", (ref_ids,))
            cur.execute("DELETE FROM auth_users WHERE user_id = ANY(%s)", (user_ids,))


class ImpactFrontendContractTests(unittest.TestCase):
    """Static guards for the Impact Radar frontend integration."""

    def test_governance_page_and_router_expose_impact_radar(self):
        gov = (ROOT / "frontend" / "src" / "views" / "GovernancePage.vue").read_text(encoding="utf-8")
        router = (ROOT / "frontend" / "src" / "router" / "index.ts").read_text(encoding="utf-8")
        page = (ROOT / "frontend" / "src" / "views" / "ImpactPage.vue").read_text(encoding="utf-8")

        self.assertIn("key: 'impact'", gov)
        self.assertIn("component: ImpactPage", gov)
        self.assertIn("path: '/impact'", router)
        self.assertIn("ImpactPage.vue", router)
        self.assertIn('data-testid="impact-readonly-banner"', page)
        self.assertIn('data-testid="impact-unknown-section"', page)
        self.assertIn('data-testid="impact-empty-honesty"', page)
        self.assertIn("ImpactRadarGraph", page)
        # CSS prefix hygiene: avoid bare Tailwind utility collision class names.
        self.assertNotRegex(page, r"\.collapse\s*\{")


if __name__ == "__main__":
    unittest.main()
