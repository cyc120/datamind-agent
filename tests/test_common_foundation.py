"""Tests for the P0 foundation modules in datamind.common and evals boundary."""
from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from datamind import agent, rag_engine, sql_engine
from datamind.common import config as common_config
from datamind.common import db as common_db
from datamind.common import errors as common_errors
from datamind.common import history as common_history


class CommonDbTests(unittest.TestCase):
    def test_meta_write_and_read_dsn_defaults_and_overrides(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(common_db.meta_write_dsn(), common_db.DEFAULT_META_WRITE_DSN)
            self.assertEqual(common_db.meta_read_dsn(), common_db.DEFAULT_META_READ_DSN)
        with patch.dict(
            os.environ,
            {
                "DATAMIND_META_WRITE_DSN": "dbname=custom_w",
                "DATAMIND_META_DSN": "dbname=custom_r",
                "DATAMIND_WIKI_WRITE_DSN": "dbname=wiki_w",
            },
            clear=True,
        ):
            self.assertEqual(common_db.meta_write_dsn(), "dbname=custom_w")
            self.assertEqual(common_db.meta_read_dsn(), "dbname=custom_r")
            self.assertEqual(
                common_db.meta_write_dsn(env_keys=("DATAMIND_WIKI_WRITE_DSN",)),
                "dbname=wiki_w",
            )


class CommonErrorsTests(unittest.TestCase):
    def test_raise_api_error_envelope_shapes(self):
        with self.assertRaises(HTTPException) as ctx:
            common_errors.raise_api_error("SAMPLE_ERR", 422, details={"field": "x"}, hint="retry")
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(
            ctx.exception.detail,
            {"error_code": "SAMPLE_ERR", "details": {"field": "x"}, "hint": "retry"},
        )

    def test_canonical_json_and_digests_are_deterministic(self):
        self.assertEqual(
            common_errors.sha256_json({"b": 1, "a": 2}),
            common_errors.sha256_json({"a": 2, "b": 1}),
        )
        with self.assertRaises(ValueError):
            common_errors.canonical_json({"x": float("nan")}, allow_nan=False)


class CommonHistoryAndConfigTests(unittest.TestCase):
    def test_history_contract_is_reexported_consistently(self):
        self.assertIs(sql_engine.normalize_history, common_history.normalize_history)
        self.assertIs(sql_engine.history_error, common_history.history_error)
        self.assertIs(sql_engine.history_prompt_block, common_history.history_prompt_block)
        self.assertIs(rag_engine.normalize_history, common_history.normalize_history)
        self.assertIs(agent.normalize_history, common_history.normalize_history)

    def test_config_settings_and_model_profile_are_shared(self):
        self.assertIs(sql_engine.settings, common_config.settings)
        self.assertIs(sql_engine.model_profile, common_config.model_profile)
        self.assertIs(rag_engine.model_profile, common_config.model_profile)


class AgentConversationLlmToggleTests(unittest.TestCase):
    def test_explicit_toggle_overrides_auto_detection(self):
        stub = lambda *a, **kw: {}
        self.assertTrue(agent._resolve_conversation_llm_enabled(True, generator=stub))
        self.assertFalse(agent._resolve_conversation_llm_enabled(False))

    def test_auto_mode_disables_when_offline_stubs_or_patches_present(self):
        self.assertTrue(agent._resolve_conversation_llm_enabled(None))
        self.assertFalse(agent._resolve_conversation_llm_enabled(None, generator=lambda *a: {}))
        self.assertFalse(agent._resolve_conversation_llm_enabled(None, rag_generator=lambda *a: {}))
        self.assertFalse(agent._resolve_conversation_llm_enabled(None, cross_source_evidence={}))
        with patch.object(agent, "ask", lambda *a, **kw: {}):
            self.assertFalse(agent._resolve_conversation_llm_enabled(None))


class EvalsSeparationTests(unittest.TestCase):
    def test_eval_modules_live_under_evals_package(self):
        from evals import ablation, binding_eval, complexity

        self.assertTrue(hasattr(binding_eval, "TRAPS_SHA256"))
        self.assertTrue(hasattr(ablation, "ARMS"))
        self.assertTrue(hasattr(complexity, "RULES_VERSION"))


class StructuredClarificationAndRouterTests(unittest.TestCase):
    def test_structured_missing_slots_work_without_anchor_phrases_in_text(self):
        from datamind import clarification, conversation

        # Natural wording with NO legacy anchor phrase still produces structured slots.
        decision = conversation._normalize_intent_decision(
            {
                "intent": "clarify",
                "need_tool": False,
                "route": "clarify",
                "reason": "缺少时间窗口",
                "missing_slots": ["time_range", "unknown_slot"],
                "clarification": "请问您想查看哪一年的销售排行呢？",
            },
            question="销售额最高的产品是哪个？",
            rule_route="sql",
            allowed_sources=None,
            allowed_collections=None,
            analyzer_name="llm",
            model_used=True,
        )
        self.assertEqual(decision["clarification"], "请问您想查看哪一年的销售排行呢？")
        self.assertEqual(decision["missing_slots"], ["time_range"])
        contract = clarification.clarification_contract_for_answer(
            "销售额最高的产品是哪个？",
            decision["clarification"],
            missing_slots=decision["missing_slots"],
        )
        self.assertEqual(contract["clarification_missing_slots"], ["time_range"])
        self.assertIn("time_range", contract["clarification_candidates"])

    def test_with_clarification_contract_preserves_precomputed_agent_contract(self):
        from datamind.api import _with_clarification_contract

        precomputed = {
            "status": "NEEDS_CLARIFICATION",
            "answer": "请问您想查看哪一年的销售排行呢？",
            "clarification_contract_version": "clarification-slots-v1",
            "clarification_missing_slots": ["time_range"],
            "clarification_candidates": {"time_range": ["2025年"]},
            "clarification_slot_questions": {"time_range": "请指定时间"},
        }
        self.assertIs(_with_clarification_contract(precomputed, "销售额最高的产品是哪个？"), precomputed)

    def test_modular_api_registers_all_routes_and_auth_surface_rules(self):
        from fastapi.routing import APIRoute
        from datamind.api import app
        from datamind.routers import auth_surface

        api_routes = [r for r in app.routes if isinstance(r, APIRoute)]
        self.assertEqual(len(api_routes), 117)

        class _Req:
            def __init__(self, method: str, path: str):
                self.method = method
                self.url = type("_U", (), {"path": path})()

        self.assertEqual(auth_surface._required_permission(_Req("POST", "/v1/wiki/entries/x/publications")), "approver")
        self.assertEqual(auth_surface._required_permission(_Req("POST", "/v1/wiki/entries/x/identity/confirm")), "reviewer")
        self.assertEqual(auth_surface._required_permission(_Req("POST", "/v1/wiki/builds")), "reviewer")
        self.assertEqual(auth_surface._required_permission(_Req("POST", "/v1/wiki/unknown")), "admin")
        self.assertIsNone(auth_surface._required_permission(_Req("GET", "/v1/wiki/entries")))
        self.assertIsNone(auth_surface._required_permission(_Req("GET", "/v1/impact/targets")))
        self.assertIsNone(auth_surface._required_permission(_Req("POST", "/v1/impact/analyze")))
        self.assertTrue(auth_surface._no_store_path("/v1/impact/analyze"))
        self.assertEqual(auth_surface._required_permission(_Req("POST", "/v1/dimensions/bindings/x/approvals")), "approver")
        self.assertEqual(auth_surface._required_permission(_Req("POST", "/v1/drawings/x/features/y/reviews")), "reviewer")
        self.assertEqual(auth_surface._required_permission(_Req("GET", "/v1/parsers")), "admin")

    def test_experimental_api_flag_parses_env_cleanly(self):
        from datamind.api import _experimental_api_enabled

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DATAMIND_ENABLE_EXPERIMENTAL_API", None)
            self.assertTrue(_experimental_api_enabled())
        for raw in ("0", "false", "no", "off", "FALSE"):
            with patch.dict(os.environ, {"DATAMIND_ENABLE_EXPERIMENTAL_API": raw}):
                self.assertFalse(_experimental_api_enabled())
        with patch.dict(os.environ, {"DATAMIND_ENABLE_EXPERIMENTAL_API": "1"}):
            self.assertTrue(_experimental_api_enabled())


class P2BackendModularityTests(unittest.TestCase):
    def test_db_cursor_sets_session_and_always_closes_connection(self):
        import psycopg2
        from psycopg2.extras import RealDictCursor

        events: list[tuple] = []

        class _FakeCursor:
            def __enter__(self):
                events.append(("cursor_enter",))
                return self

            def __exit__(self, *exc):
                events.append(("cursor_exit",))
                return False

        class _FakeConn:
            def set_session(self, **kwargs):
                events.append(("set_session", kwargs))

            def __enter__(self):
                events.append(("conn_enter",))
                return self

            def __exit__(self, *exc):
                events.append(("conn_exit", exc[0] is not None))
                return False

            def cursor(self, **kwargs):
                events.append(("cursor", kwargs))
                return _FakeCursor()

            def close(self):
                events.append(("close",))

        with patch.object(psycopg2, "connect", return_value=_FakeConn()) as connect_mock:
            with common_db.db_cursor(
                "dbname=test", isolation_level="REPEATABLE READ", readonly=True
            ) as cur:
                self.assertIsInstance(cur, _FakeCursor)

        connect_mock.assert_called_once_with("dbname=test")
        self.assertEqual(
            events,
            [
                ("set_session", {"isolation_level": "REPEATABLE READ", "readonly": True}),
                ("conn_enter",),
                ("cursor", {"cursor_factory": RealDictCursor}),
                ("cursor_enter",),
                ("cursor_exit",),
                ("conn_exit", False),
                ("close",),
            ],
        )

        # Also closes on exception, and tolerates minimal fake connections without .close().
        events.clear()
        with patch.object(psycopg2, "connect", return_value=_FakeConn()):
            with self.assertRaises(RuntimeError):
                with common_db.db_cursor("dbname=test", dict_rows=False):
                    raise RuntimeError("boom")
        self.assertEqual(events[-2:], [("conn_exit", True), ("close",)])

        class _MinimalConn:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def cursor(self, **kwargs):
                return _FakeCursor()

        with patch.object(psycopg2, "connect", return_value=_MinimalConn()):
            with common_db.db_cursor("dbname=test", dict_rows=False) as cur:
                self.assertIsInstance(cur, _FakeCursor)

    def test_conversation_verify_is_separated_and_reexported(self):
        from datamind import conversation, conversation_verify

        self.assertIs(conversation.verify_sql_synthesis, conversation_verify.verify_sql_synthesis)
        self.assertIs(conversation.verify_rag_synthesis, conversation_verify.verify_rag_synthesis)
        self.assertIs(conversation.verify_abstain_synthesis, conversation_verify.verify_abstain_synthesis)
        ok, reason = conversation_verify.verify_abstain_synthesis(
            "当前知识库中暂未找到相关记录。", "耳机续航多久？", {}
        )
        self.assertTrue(ok)
        self.assertIsNone(reason)

    def test_wiki_projection_subpackage_reexports_all_layers(self):
        from datamind import wiki_projection
        from datamind.wiki_projection import (
            conflicts,
            derive,
            identity,
            payload,
            primitives,
            relations,
        )

        self.assertIs(wiki_projection.canonical_json, primitives.canonical_json)
        self.assertIs(wiki_projection.locator_for, payload.locator_for)
        self.assertIs(wiki_projection.project_entry, identity.project_entry)
        self.assertIs(wiki_projection.project_run_relations, relations.project_run_relations)
        self.assertIs(wiki_projection.conflicts_for_run, conflicts.conflicts_for_run)
        self.assertIs(wiki_projection.plan_wiki_derived_relations, derive.plan_wiki_derived_relations)

    def test_agent_exposes_symmetric_route_methods(self):
        for name in (
            "_build_plan",
            "_persist_initial_run",
            "_analyze_and_record_intent",
            "_run_direct",
            "_run_rag",
            "_run_sql",
            "_run_industrial",
            "_run_cross_source",
            "_handle_run_exception",
        ):
            self.assertTrue(callable(getattr(agent.DataMindAgent, name, None)), name)


if __name__ == "__main__":
    unittest.main()
