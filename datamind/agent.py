"""SQL and document agent state machine with persisted trace and evidence."""
from __future__ import annotations

import json
import logging
import re
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Callable

import psycopg2
from psycopg2.extras import Json

from . import providers as _providers_mod
from . import rag_engine as _rag_engine_mod
from . import sql_engine as _sql_engine_mod
from .catalog import Catalog
from .clarification import clarification_contract_for_answer, rule_slots_for_answer
from .common.config import settings
from .common.db import meta_read_dsn, meta_write_dsn
from .common.history import normalize_history
from .conversation import (
    DIRECT_PROMPT_VERSION,
    INTENT_PROMPT_VERSION,
    analyze_intent,
    direct_reply,
    format_clarification_answer,
    synthesize_abstain_answer,
    synthesize_rag_answer,
    synthesize_sql_answer,
)
from .display_labels import industrial_claim_text
from .frame import frame_to_query, is_document_question, resolve_turn
from .knowledge import KnowledgeRetriever
from .rag_engine import PROMPT_VERSION as RAG_PROMPT_VERSION, ask_documents
from .sql_engine import PROMPT_VERSION, ask, query_frame, source_for, verification_passed

_ORIG_SQL_ASK = ask
_ORIG_RAG_ASK = ask_documents


MODEL_ERROR_MESSAGES = {
    "MODEL_KEY_MISSING": "尚未配置模型 API 密钥，请在左下角「模型配置」中填写并保存后重试。",
    "MODEL_AUTH_FAILED": "模型服务拒绝了该 API 密钥，请在左下角「模型配置」中检查或更换密钥。",
    "MODEL_BALANCE_EMPTY": "上游模型账户额度不足或未开通计费，请在服务商侧充值后重试。",
    "MODEL_RATE_LIMITED": "上游模型服务限流，请稍后重试。",
    "MODEL_TIMEOUT": "调用模型服务超时，请重试。",
    "MODEL_UNREACHABLE": "无法连接模型服务，请检查「模型配置」中的接口地址与网络。",
    "MODEL_NOT_FOUND": "接口地址或模型名称不存在，请在左下角「模型配置」中核对。",
    "MODEL_EMPTY_RESPONSE": "模型返回了空内容（可能是模型名或推理参数不匹配），请检查模型配置。",
    "MODEL_UPSTREAM_ERROR": "上游模型服务返回错误，请稍后重试。",
}


#: Session ids are minted by ``datamind.sessions`` as "sess-" + uuid4().hex[:24]. The run path
#: validates against this shape defensively (see ``DataMindAgent.run``): an id that cannot name a
#: real session must never reach the runs INSERT or the bookkeeping hook.
_SESSION_ID_RE = re.compile(r"^sess-[0-9a-f]{24}$")


def _plain(value):
    return json.loads(json.dumps(value, default=lambda x: str(x) if isinstance(x, Decimal) else x.isoformat()))


def _write_dsn() -> str:
    return meta_write_dsn()


def _read_dsn() -> str:
    return meta_read_dsn()


def _resolve_conversation_llm_enabled(
    explicit: bool | None,
    *,
    generator=None,
    rag_generator=None,
    cross_source_evidence=None,
) -> bool:
    """Decide whether the conversational LLM layer (intent routing + synthesis) is active.

    Prefer passing ``enable_conversation_llm=True/False`` explicitly on ``DataMindAgent``
    or ``run()``. When omitted (``None``), automatically disable live conversational LLM
    calls if offline test stubs were injected (or legacy tests patched ``ask`` /
    ``ask_documents`` / ``provider_chat``) so offline suites stay deterministic even when
    a real API key exists in the environment.
    """
    if explicit is not None:
        return bool(explicit)
    if generator is not None or rag_generator is not None or cross_source_evidence is not None:
        return False
    return (
        ask is _ORIG_SQL_ASK
        and ask_documents is _ORIG_RAG_ASK
        and _sql_engine_mod.provider_chat is _providers_mod.chat
        and _rag_engine_mod.provider_chat is _providers_mod.chat
    )


#: Database sources this deployment exposes. Defined once and used by *every* route guard: the
#: round-1 security review (H1) found the SQL path and the cross-source path had drifted, and a
#: second copy of the same list is how that drift happens. ``knowledge.COLLECTIONS`` is the
#: equivalent single source of truth for document collections.
DATABASE_SOURCES = ("demo_retail", "chinook", "demo_industrial")


def _is_document_question(question: str) -> bool:
    # The word list lives in ``datamind.frame`` so the router and the resolution frame cannot
    # drift apart; the predicate itself is unchanged.
    return is_document_question(question)


def route_for(question: str, mode: str = "auto", frame=None) -> str:
    if mode in {"sql", "rag", "industrial"}:
        return mode
    if '工序' in question and any(w in question for w in ('温度','批次')) and any(w in question for w in ('超限','超标','核验','报告','一致','冲突','工艺')):
        return 'industrial'
    if _is_document_question(question):
        if any(word in question for word in ("结合", "联合", "关联")) and any(
                word in question for word in ("数据库", "销售额最高", "销售额前三", "销量最高", "查询订单")):
            return "cross_source"
        return "rag"
    if frame is not None and frame.inherited_from_turn is not None and frame.document_collections \
            and "document_collections" in frame.provenance and not frame.metrics and not frame.entities:
        # The current question carries no document wording and no SQL topic of its own, but this
        # turn references a document thread inherited from the transcript ("那大件的呢？"): route
        # there, not to SQL. A turn with a metric/entity of its own stays on the SQL route, so a
        # topic switch back to data ("那2024年的销售额呢？") is not hijacked.
        return "rag"
    return "sql"


def _result_answer(result: dict) -> str:
    if "EMPTY_RESULT" in result.get("validator_findings", []):
        return "在指定数据源和筛选条件下没有查到数据。"
    rows = result["rows"]
    columns = result["columns"]
    if len(rows) == 1 and len(columns) == 1:
        return f"查询结果：{rows[0][0]}。"
    if "ROW_LIMIT_REACHED" in result.get("validator_findings", []):
        return "查询已达到 100 行展示上限，以下仅为返回的前 100 行。"
    return f"查询得到 {result['row_count']} 行数据，详情见结果表。"


class _FrameRetriever:
    """Transparent retriever proxy that swaps in the frame's resolved *retrieval* query (WP7).

    Only the string handed to ``retrieve`` changes (question + inherited slot surfaces). The
    answering model still receives the original question plus the untrusted transcript, and the
    citations still come from real retrieved chunks. Installed only when the frame inherited
    something, so a request without history keeps the exact previous retrieval call.
    """

    def __init__(self, inner, query: str):
        self._inner = inner
        self.query = query

    def retrieve(self, question, **kwargs):
        return self._inner.retrieve(self.query, **kwargs)

    def __getattr__(self, name):
        if name == "_inner":
            raise AttributeError(name)
        return getattr(self._inner, name)


class DataMindAgent:
    def __init__(self, *, run_id: str | None = None, sink: Callable[[dict], None] | None = None,
                 enable_conversation_llm: bool | None = None):
        self.run_id = run_id or "run-" + uuid.uuid4().hex[:16]
        self.sink = sink
        self.enable_conversation_llm = enable_conversation_llm
        self.sequence = 0
        self.conn = psycopg2.connect(_write_dsn())
        self.conn.autocommit = True

    def close(self):
        self.conn.close()

    def _event(self, event_type: str, agent_name: str, status: str, *, input_summary=None,
               output_summary=None, error_code=None, tool_name=None) -> dict:
        self.sequence += 1
        event = {"event_id": f"evt-{self.run_id[4:]}-{self.sequence:04d}",
                 "run_id": self.run_id, "event_type": event_type, "agent_name": agent_name,
                 "status": status, "started_at": datetime.now(timezone.utc).isoformat(),
                 "input_summary": _plain(input_summary or {}), "output_summary": _plain(output_summary or {}),
                 "error_code": error_code, "tool_name": tool_name}
        with self.conn.cursor() as cur:
            cur.execute("""INSERT INTO trace_events(event_id, run_id, agent_name, event_type, status,
                       started_at, input_summary, output_summary, error_code, tool_name)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (event["event_id"], self.run_id, agent_name, event_type, status,
                         event["started_at"], Json(event["input_summary"]), Json(event["output_summary"]),
                         error_code, tool_name))
        if self.sink:
            # Persist first, then broadcast the identical event to stream observers.
            # Clarification fields are now attached inside _finish() before _event() is
            # called, so sinks never need to mutate events in place.
            try:
                self.sink(event)
            except Exception:
                logging.exception("Event sink failed for %s/%s", self.run_id, event_type)
        return event

    def _finish(self, status: str, answer: str, confidence: str, *, error_code=None,
                result: dict | None = None, question: str | None = None,
                missing_slots: list[str] | tuple[str, ...] | None = None) -> dict:
        with self.conn.cursor() as cur:
            cur.execute("""UPDATE runs SET status=%s, answer=%s, confidence_level=%s, ended_at=now()
                           WHERE run_id=%s""", (status, answer, confidence, self.run_id))
        final = {"run_id": self.run_id, "status": status, "answer": answer,
                 "confidence_level": confidence, "error_code": error_code,
                 # Honest, per-request count of the history turns the answering model received.
                 # It is 0 whenever no generation step ran (clarification, no evidence, the
                 # industrial route, a rejected request) — never a default that pretends the
                 # model saw a transcript.
                 "turns_used": int((result or {}).get("turns_used") or 0)}
        if status == "NEEDS_CLARIFICATION":
            try:
                final.update(clarification_contract_for_answer(
                    question or "", answer or "", missing_slots=missing_slots,
                ))
            except Exception:
                logging.exception("Clarification contract projection failed for %s", self.run_id)
        if result and result.get("status") == "completed":
            if "sql" in result and result.get('kind') != 'industrial':
                final["sql_result"] = {k: _plain(result[k]) for k in
                                       ("sql", "sql_hash", "columns", "rows", "row_count", "elapsed_ms",
                                        "source_snapshot_id", "validator_findings")}
                # `executed` / `semantically_verified` / `verification_contract` /
                # `verification_reasons` come from `sql_engine.semantic_verification`: a query
                # that ran is not automatically one whose metric semantics were proven, and that
                # difference has to reach the API and the event log instead of being flattened
                # into "completed".
                for key in ('source_id','prompt_version','semantic_contract','model_used','query_frame','attempts','model_sql',
                            'executed','semantically_verified','verification_contract','verification_reasons'):
                    if key in result:
                        final['sql_result'][key] = _plain(result[key])
                if result.get('source_id')=='demo_industrial':
                    final['sql_result']['bound_params']=_plain(result['bound_params'])
        if result and "retrieval" in result:
            final["rag_result"] = _plain({k: result.get(k) for k in
                ("retrieval", "claims", "citations", "retrieved_evidence", "attempts", "elapsed_ms", "prompt_version", "answer_coverage")})
        if result and result.get('kind') == 'industrial':
            final['industrial_result'] = _plain(result)
        if result and result.get('kind') == 'cross_source':
            # Additive only: the cross-source shape rides in its own key so no existing key of the
            # SQL/RAG/industrial responses changes meaning or content.
            final['cross_source_result'] = _plain(result)
        event_type = {"COMPLETED": "answer.completed", "ABSTAINED": "answer.abstained",
                      "FAILED_WITH_EVIDENCE": "run.failed"}.get(status, "answer.clarification")
        self._event(event_type, "orchestrator", "succeeded" if status == "COMPLETED" else "warning" if status == "ABSTAINED" else "failed",
                    output_summary=final, error_code=error_code)
        return final

    def _record_evidence(self, result: dict, answer: str, verified: bool):
        sql_id = "ev-" + uuid.uuid4().hex[:16]
        row_id = "ev-" + uuid.uuid4().hex[:16]
        claim_node_id = "ev-" + uuid.uuid4().hex[:16]
        claim_id = "claim-" + uuid.uuid4().hex[:16]
        sql_payload = {"sql": result["sql"], "sql_hash": result["sql_hash"],
                       "source_snapshot_id": result["source_snapshot_id"],
                       "bound_params_redacted": ["***"] * len(result.get("bound_params", []))}
        sql_payload.update({k:result[k] for k in ('source_id','semantic_contract','query_frame','prompt_version') if k in result})
        row_payload = {"columns": result["columns"], "rows": _plain(result["rows"]),
                       "row_count": result["row_count"]}
        with self.conn.cursor() as cur:
            for eid, kind, ref, payload in ((sql_id, "SQLQuery", result["sql_hash"], sql_payload),
                                           (row_id, "SQLRow", result["sql_hash"], row_payload),
                                           (claim_node_id, "Claim", claim_id, {"text": answer})):
                cur.execute("""INSERT INTO evidence_nodes(evidence_id, run_id, node_type, ref_key, payload)
                               VALUES (%s,%s,%s,%s,%s)""", (eid, self.run_id, kind, ref, Json(payload)))
            cur.execute("""INSERT INTO evidence_edges(run_id, src_evidence_id, dst_evidence_id, edge_type)
                           VALUES (%s,%s,%s,'derived_from'),(%s,%s,%s,'supports')""",
                        (self.run_id, row_id, sql_id, self.run_id, claim_node_id, row_id))
            cur.execute("""INSERT INTO claims(claim_id, run_id, text, status, evidence_ids,
                           confidence_level, verification) VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                        (claim_id, self.run_id, answer, ("warned" if result.get('source_id')=='demo_industrial' else "verified") if verified else "insufficient_evidence",
                         [row_id], ("medium" if result.get('source_id')=='demo_industrial' else "high") if verified else "insufficient",
                         Json({"sql_hash_matches": True, "row_count": result["row_count"],
                               "validator_findings": result.get("validator_findings", []),
                               # The claim records which contract it was actually judged under, so a
                               # reader can tell "metric semantics proven" from "only the time scope
                               # was normalized" without re-deriving it from the finding list.
                               **({key: result[key] for key in
                                   ("semantically_verified", "verification_contract", "verification_reasons")
                                   if key in result}),
                               **({'synthetic_demo':True,'semantic_contract':result['semantic_contract'],
                                   'full_semantic_entailment':'not_independently_verified'} if result.get('source_id')=='demo_industrial' else {})})))
        self._event("evidence.attached", "verification_agent", "succeeded",
                    output_summary={"claim_id": claim_id, "evidence_ids": [sql_id, row_id]})

    def _record_document_evidence(self, result: dict):
        chunk_nodes, document_nodes = {}, {}
        used = {citation["chunk_id"]: citation for citation in result.get("citations", [])}
        with self.conn.cursor() as cur:
            for citation in result.get("retrieved_evidence", []):
                document_id, chunk_id = citation["document_id"], citation["chunk_id"]
                if document_id not in document_nodes:
                    document_nodes[document_id] = "ev-" + uuid.uuid4().hex[:16]
                    cur.execute("INSERT INTO evidence_nodes(evidence_id,run_id,node_type,ref_key,payload) VALUES (%s,%s,'Document',%s,%s)",
                        (document_nodes[document_id], self.run_id, document_id, Json(_plain({key: citation[key] for key in
                         ("document_id", "title", "document_version", "document_sha256", "source_url", "origin", "quality_detail")}))))
                chunk_nodes[chunk_id] = "ev-" + uuid.uuid4().hex[:16]
                payload = {**citation, **used.get(chunk_id, {}), "used_in_answer": chunk_id in used}
                cur.execute("INSERT INTO evidence_nodes(evidence_id,run_id,node_type,ref_key,payload) VALUES (%s,%s,'Chunk',%s,%s)",
                            (chunk_nodes[chunk_id], self.run_id, chunk_id, Json(_plain(payload))))
                cur.execute("INSERT INTO evidence_edges(run_id,src_evidence_id,dst_evidence_id,edge_type) VALUES (%s,%s,%s,'retrieved_from')",
                            (self.run_id, chunk_nodes[chunk_id], document_nodes[document_id]))
            for claim in result.get("claims", []):
                claim_id, node_id = "claim-" + uuid.uuid4().hex[:16], "ev-" + uuid.uuid4().hex[:16]
                evidence_ids = sorted({chunk_nodes[c["chunk_id"]] for c in claim["citations"]})
                cur.execute("INSERT INTO evidence_nodes(evidence_id,run_id,node_type,ref_key,payload) VALUES (%s,%s,'Claim',%s,%s)",
                            (node_id, self.run_id, claim_id, Json({"text": claim["text"]})))
                for evidence_id in evidence_ids:
                    cur.execute("INSERT INTO evidence_edges(run_id,src_evidence_id,dst_evidence_id,edge_type) VALUES (%s,%s,%s,'supports')",
                                (self.run_id, node_id, evidence_id))
                cur.execute("""INSERT INTO claims(claim_id,run_id,text,status,evidence_ids,confidence_level,verification)
                               VALUES (%s,%s,%s,'warned',%s,'medium',%s)""",
                            (claim_id, self.run_id, claim["text"], evidence_ids, Json(claim["verification"])))
        self._event("evidence.attached", "rag_agent", "succeeded",
                    output_summary={"chunk_count": len(chunk_nodes), "claim_count": len(result.get("claims", []))})

    def _emit_delta(self, text_delta: str) -> None:
        """Stream an unverified draft text delta to SSE clients without polluting DB trace rows."""
        if not self.sink or not text_delta:
            return
        try:
            self.sink({
                "event_id": f"delta-{self.run_id[4:]}-{self.sequence:04d}",
                "run_id": self.run_id,
                "event_type": "answer.delta",
                "agent_name": "response_writer",
                "status": "running",
                "started_at": datetime.now(timezone.utc).isoformat(),
                "input_summary": {},
                "output_summary": {"text_delta": text_delta},
                "error_code": None,
                "tool_name": None,
            })
        except Exception:
            logging.exception("Delta sink failed for %s", self.run_id)

    def _run_direct(self, question: str, plan: dict, intent: dict, sources, collections, *,
                    history=None, use_live_llm: bool = True, synthesizer=None) -> dict:
        self._event("plan.created", "planner", "succeeded",
                    output_summary={"plan_id": plan["plan_id"], "tasks": plan["tasks"],
                                    "route": "direct", "need_tool": False})
        cfg = settings()
        with self.conn.cursor() as cur:
            cur.execute("UPDATE runs SET status='EXECUTING', versions=%s WHERE run_id=%s",
                        (Json({"prompt": DIRECT_PROMPT_VERSION,
                               "intent_prompt": INTENT_PROMPT_VERSION,
                               "model": cfg.get("NEW_API_MODEL"),
                               "protocol": cfg.get("NEW_API_PROTOCOL"),
                               "profile": cfg.get("MODEL_PROFILE_NAME")}), self.run_id))
        reply = direct_reply(
            question,
            intent=intent,
            history=history,
            allowed_sources=sources,
            allowed_collections=collections,
            use_llm=use_live_llm,
            synthesizer=synthesizer,
            on_delta=self._emit_delta if self.sink else None,
        )
        if not reply.get("ok"):
            code = reply.get("error_code", "MODEL_UPSTREAM_ERROR")
            self._event("verification.failed", "response_writer", "failed", error_code=code,
                        output_summary={"route": "direct", "diagnostics": reply.get("diagnostics")})
            return self._finish("FAILED_WITH_EVIDENCE",
                                MODEL_ERROR_MESSAGES.get(code, f"生成回复失败，错误码：{code}。"),
                                "insufficient", error_code=code, result=reply)
        self._event("answer.synthesized", "response_writer", "succeeded", tool_name="llm.direct",
                    output_summary={"route": "direct", "model_used": reply["model_used"],
                                    "model": reply.get("model"), "elapsed_ms": reply.get("elapsed_ms")})
        return self._finish("COMPLETED", reply["answer"], "medium", result=reply)

    def _run_rag(self, question: str, plan: dict, collections, *, document_refs=None, generator=None,
                 retriever=None, history=None, intent: dict | None = None,
                 use_live_llm: bool = False, answer_synthesizer=None) -> dict:
        self._event("query.parsed", "query_understanding", "succeeded", output_summary={"route": "rag", "collections": collections,"document_refs":document_refs})
        self._event("plan.created", "planner", "succeeded", output_summary={"plan_id": plan["plan_id"], "tasks": plan["tasks"], "route": "rag"})
        self._event("tool.started", "rag_agent", "running", tool_name="knowledge.retrieve")

        def retrieved(result):
            self._event("retrieval.completed", "rag_agent", "succeeded", tool_name="knowledge.retrieve",
                output_summary={**result["retrieval"], "chunk_ids": [c["chunk_id"] for c in result["retrieved_evidence"]]})
            cfg = settings()
            with self.conn.cursor() as cur:
                cur.execute("UPDATE runs SET status='EXECUTING',versions=%s WHERE run_id=%s", (Json({
                    "kb": result["retrieval"]["snapshot_id"], "retriever": result["retrieval"]["retriever_version"],
                    "retrieval_mode": result["retrieval"]["mode"], "prompt": RAG_PROMPT_VERSION,
                    "model": cfg.get("NEW_API_MODEL"), "protocol": cfg.get("NEW_API_PROTOCOL"),
                    "profile": cfg.get("MODEL_PROFILE_NAME")}), self.run_id))

        def locator_lookup(block_ids):
            # Validated locators come from the contract store; a document parsed before the
            # contract simply has none, and the citation stays without a region.
            from ingestion.contract_store import read_locators
            return read_locators(block_ids, _read_dsn())

        def relation_lookup(block_ids):
            # Stored relations come from the contract store too; a document whose parse
            # produced no validated relation simply has none, and the citation carries an
            # empty list. They are shown with the citation, never used to rank evidence.
            from ingestion.contract_store import read_relations
            return read_relations(block_ids, _read_dsn())

        kwargs={'document_refs':document_refs} if document_refs is not None else {}
        # A conversation transcript is passed only when it is non-empty: with no history the call
        # (and therefore the prompt the engine builds) is identical to the pre-multi-turn one.
        if history:
            kwargs['history']=history
        result = ask_documents(question, collections=collections, generator=generator, retriever=retriever,
                               on_retrieval=retrieved, locator_lookup=locator_lookup,
                               relation_lookup=relation_lookup, **kwargs)
        self._record_document_evidence(result)
        if result["status"] == "abstained":
            self._event("verification.failed", "verification_agent", "warning", error_code=result["error_code"],
                        output_summary={"evidence_sufficient": False})
            answer_text = result["answer"]
            if use_live_llm or answer_synthesizer is not None:
                synth = synthesize_abstain_answer(
                    question, result, intent=intent, history=history,
                    use_llm=use_live_llm, synthesizer=answer_synthesizer,
                    on_delta=self._emit_delta if self.sink else None,
                )
                answer_text = synth["answer"]
                if synth["synthesized"]:
                    self._event("answer.synthesized", "response_writer", "succeeded",
                                output_summary={"route": "rag", "abstained": True,
                                                "model": synth.get("model"),
                                                "elapsed_ms": synth.get("elapsed_ms")})
            return self._finish("ABSTAINED", answer_text, "insufficient", error_code=result["error_code"], result=result)
        if result["status"] == "failed":
            code = result["error_code"]
            self._event("verification.failed", "verification_agent", "failed", error_code=code,
                        output_summary={"attempts": result["attempts"]})
            return self._finish("FAILED_WITH_EVIDENCE", MODEL_ERROR_MESSAGES.get(code,
                "文档答案的引用或数字未通过校验，请查看证据或补充文档。"), "insufficient", error_code=code, result=result)
        self._event("verification.passed", "verification_agent", "succeeded", output_summary={
            "excerpt_matches": True, "numeric_support": True, "semantic_entailment": "not_independently_verified"})
        answer_text = result["answer"]
        if use_live_llm or answer_synthesizer is not None:
            synth = synthesize_rag_answer(
                question, result, intent=intent, history=history,
                use_llm=use_live_llm, synthesizer=answer_synthesizer,
                on_delta=self._emit_delta if self.sink else None,
            )
            answer_text = synth["answer"]
            if synth["synthesized"] or synth["fallback_reason"]:
                self._event("answer.synthesized", "response_writer",
                            "succeeded" if synth["synthesized"] else "warning",
                            output_summary={"route": "rag", "synthesized": synth["synthesized"],
                                            "grounded": synth["grounded"],
                                            "fallback_reason": synth["fallback_reason"],
                                            "model": synth.get("model"),
                                            "elapsed_ms": synth.get("elapsed_ms")})
        return self._finish("COMPLETED", answer_text, "medium", result=result)

    def _build_plan(
        self,
        question: str,
        active_route: str,
        *,
        document_refs: list[dict] | None = None,
        decision: dict | None = None,
        intent_info: dict | None = None,
    ) -> dict:
        if active_route == "direct":
            built = {
                "plan_id": "plan-" + uuid.uuid4().hex[:12], "goal": question,
                "route": "direct", "need_tool": False,
                "budget": {"max_output_tokens": 1200},
                "tasks": [{"task_id": "direct_reply", "kind": "llm.direct",
                           "depends_on": [], "status": "pending"}],
            }
        elif active_route == "clarify":
            built = {
                "plan_id": "plan-" + uuid.uuid4().hex[:12], "goal": question,
                "route": "clarify", "need_tool": False,
                "budget": {},
                "tasks": [{"task_id": "clarify", "kind": "answer.clarify",
                           "depends_on": [], "status": "pending"}],
            }
        else:
            tool = "industrial" if active_route == "industrial" else "rag" if active_route == "rag" else "sql"
            built = {
                "plan_id": "plan-" + uuid.uuid4().hex[:12], "goal": question,
                "route": active_route, "need_tool": True,
                "budget": ({"max_repair": 1, "top_k": max(5, len(document_refs or [])),
                            "max_claims": 6, "max_output_tokens": 2200} if active_route == "rag" else
                           {"max_repair": 2, "max_rows": 100, "sql_timeout_ms": 5000}),
                "tasks": [{"task_id": tool, "kind": tool + ".query", "depends_on": [], "status": "pending"},
                          {"task_id": "verify", "kind": "verify", "depends_on": [tool], "status": "pending"},
                          {"task_id": "answer", "kind": "answer", "depends_on": ["verify"], "status": "pending"}],
            }
            if active_route == "industrial":
                built["budget"] = {"max_rows": 1000, "sql_timeout_ms": 5000, "model_calls": 0}
                built["tasks"] = [{"task_id": "requirements", "kind": "document.fields", "depends_on": []},
                                  {"task_id": "production", "kind": "sql.fixed_query", "depends_on": ["requirements"]},
                                  {"task_id": "compare", "kind": "rules.compare", "depends_on": ["production"]},
                                  {"task_id": "answer", "kind": "answer.template", "depends_on": ["compare"]}]
        if decision is not None and decision.get("_frame") is not None:
            # Persisted with the plan so the resolution is replayable from /v1/runs/{id}.
            built["resolution_frame"] = decision["frame"]
        if intent_info is not None:
            built["intent"] = intent_info
        return built

    def _persist_initial_run(
        self,
        question: str,
        rule_route: str,
        plan: dict,
        conversation_id: str | None,
    ) -> None:
        with self.conn.cursor() as cur:
            cur.execute("""INSERT INTO runs(run_id, question, status, plan, versions, conversation_id)
                           VALUES (%s,%s,'PLANNED',%s,%s,%s)""",
                        (self.run_id, question, Json(plan),
                         Json({"prompt": RAG_PROMPT_VERSION if rule_route == "rag" else PROMPT_VERSION}),
                         conversation_id))
        if conversation_id:
            # Session bookkeeping is best-effort and deliberately AFTER the run row is committed
            # (this connection is autocommit). The hook opens its OWN connection on the write DSN,
            # so it cannot touch self.conn's transaction, and every failure — including this file
            # running before ``datamind.sessions`` ships — is swallowed: the answer the user already
            # paid for must never depend on whether the session title got refreshed.
            try:
                from .sessions import touch as touch_session
                touch_session(conversation_id, question, _write_dsn())
            except Exception:
                logging.exception("Session touch failed for run %s / session %s", self.run_id, conversation_id)
        self._event("run.started", "orchestrator", "succeeded", input_summary={"question_length": len(question)})

    def _analyze_and_record_intent(
        self,
        question: str,
        *,
        mode: str,
        rule_route: str,
        database_sources: list[str] | None,
        document_collections: list[str] | None,
        document_refs: list[dict] | None,
        history: list[dict],
        decision: dict | None,
        resolution_frame,
        use_live_llm: bool,
        intent_analyzer,
    ) -> tuple[dict, dict]:
        intent_decision = analyze_intent(
            question,
            mode=mode,
            rule_route=rule_route,
            allowed_sources=database_sources,
            allowed_collections=document_collections,
            document_refs=document_refs,
            history=history,
            resolution_frame=resolution_frame,
            use_llm=use_live_llm,
            analyzer=intent_analyzer,
        )
        route = intent_decision["route"]
        plan = self._build_plan(
            question, route, document_refs=document_refs, decision=decision, intent_info=intent_decision
        )
        with self.conn.cursor() as cur:
            cur.execute(
                "UPDATE runs SET plan=%s, versions=%s WHERE run_id=%s",
                (Json(plan),
                 Json({"prompt": (DIRECT_PROMPT_VERSION if route == "direct"
                                  else RAG_PROMPT_VERSION if route == "rag"
                                  else PROMPT_VERSION),
                       "intent_prompt": INTENT_PROMPT_VERSION}),
                 self.run_id),
            )
        self._event(
            "intent.analyzed",
            "intent_router",
            "succeeded",
            output_summary={
                "intent": intent_decision["intent"],
                "need_tool": intent_decision["need_tool"],
                "route": route,
                "suggested_source": intent_decision.get("suggested_source"),
                "reason": intent_decision["reason"],
                "analyzer": intent_decision["analyzer"],
                "model_used": intent_decision["model_used"],
            },
        )
        return intent_decision, plan

    def _run_sql(
        self,
        question: str,
        plan: dict,
        sources: list[str],
        decision: dict | None,
        intent_decision: dict,
        *,
        generator=None,
        history: list[dict] | None = None,
        resolution_frame=None,
        use_live_llm: bool = False,
        answer_synthesizer=None,
    ) -> dict:
        if not sources or any(s not in DATABASE_SOURCES for s in sources):
            return self._finish("FAILED_WITH_EVIDENCE", "当前请求范围不允许访问该数据源。",
                                "insufficient", error_code="SOURCE_NOT_ALLOWED")
        requested_source = sources[0] if len(sources) == 1 else None
        if decision is not None and decision["scope_from_frame"]:
            # Precedence: an *inherited* source proposal outranks the default scope, so the
            # existing allow-list check below can refuse it when this request forbids it.
            requested_source = decision["source"]
        elif requested_source is None and intent_decision.get("suggested_source") in sources:
            requested_source = intent_decision["suggested_source"]
        source = source_for(question, requested_source)
        if source not in sources:
            return self._finish("FAILED_WITH_EVIDENCE", "当前请求范围不允许访问该数据源。",
                                "insufficient", error_code="SOURCE_NOT_ALLOWED")
        catalog = Catalog(_read_dsn(), source)
        frame = query_frame(question, catalog, catalog.retrieve(question)["candidates"])
        self._event("query.parsed", "query_understanding", "succeeded", output_summary=frame)
        self._event("plan.created", "planner", "succeeded",
                    output_summary={"plan_id": plan["plan_id"], "tasks": plan["tasks"], "source_id": source})
        with self.conn.cursor() as cur:
            cur.execute("UPDATE runs SET status='EXECUTING', versions=%s WHERE run_id=%s",
                        (Json({"schema": catalog.snapshot_id, "prompt": 'industrial-sql-v1' if source == 'demo_industrial' else PROMPT_VERSION,
                               "model": settings().get("NEW_API_MODEL"),
                               "protocol": settings().get("NEW_API_PROTOCOL"),
                               "profile": settings().get("MODEL_PROFILE_NAME")}), self.run_id))
        self._event("tool.started", "sql_agent", "running", tool_name="nl2sql",
                    input_summary={"source_id": source, "snapshot_id": catalog.snapshot_id})
        ask_kwargs = {"generator": generator, "run_id": self.run_id}
        # Only a non-empty transcript changes the call; an absent/empty one keeps the exact
        # pre-multi-turn invocation (and prompt) unchanged.
        if history:
            ask_kwargs["history"] = history
        if resolution_frame is not None and resolution_frame.inherited_from_turn is not None:
            # A frame that actually resolved a slot from the transcript is handed to the
            # engine (clarification gate + inherited source). It never enters the prompt.
            ask_kwargs["frame"] = resolution_frame
        result = ask(question, source, **ask_kwargs)
        if result["status"] == "clarification_required":
            raw_clarification = result["clarification"]
            clarification_msg = format_clarification_answer(
                question, raw_clarification,
                natural=use_live_llm or answer_synthesizer is not None,
            )
            return self._finish("NEEDS_CLARIFICATION", clarification_msg, "insufficient",
                                error_code="AMBIGUOUS_QUERY", question=question,
                                missing_slots=rule_slots_for_answer(raw_clarification))
        if result["status"] != "completed":
            code = result.get("error_code", "SQL_EXECUTION_ERROR")
            self._event("verification.failed", "verification_agent", "failed",
                        output_summary={"attempts": result.get("attempts", [])}, error_code=code)
            message = MODEL_ERROR_MESSAGES.get(code, f"查询未能完成，错误码：{code}。")
            return self._finish("FAILED_WITH_EVIDENCE", message, "insufficient", error_code=code)
        self._event("sql.validated", "sql_guard", "succeeded",
                    output_summary={"sql_hash": result["sql_hash"], "tables": result["tables"]})
        self._event("sql.executed", "sql_agent", "succeeded", tool_name="postgresql",
                    output_summary={"row_count": result["row_count"], "elapsed_ms": result["elapsed_ms"],
                                    "sql_hash": result["sql_hash"]})
        fallback_answer = _result_answer(result)
        if source == 'demo_industrial':
            fallback_answer += '\n' + result['semantic_contract']
        answer = fallback_answer
        if use_live_llm or answer_synthesizer is not None:
            synth = synthesize_sql_answer(
                question, result, fallback_answer=fallback_answer,
                intent=intent_decision, history=history,
                use_llm=use_live_llm, synthesizer=answer_synthesizer,
                on_delta=self._emit_delta if self.sink else None,
            )
            answer = synth["answer"]
            if synth["synthesized"] or synth["fallback_reason"]:
                self._event("answer.synthesized", "response_writer",
                            "succeeded" if synth["synthesized"] else "warning",
                            output_summary={"route": "sql", "synthesized": synth["synthesized"],
                                            "grounded": synth["grounded"],
                                            "fallback_reason": synth["fallback_reason"],
                                            "model": synth.get("model"),
                                            "elapsed_ms": synth.get("elapsed_ms")})
        # A weak contract must not produce a strong label: `semantically_verified` is False
        # for `time_scope_only` even when no finding fired, so such an answer is delivered
        # but downgraded to `insufficient` instead of claiming `high` confidence.
        verified = result.get("semantically_verified")
        if verified is None:
            verified = verification_passed(result["validator_findings"])
        self._record_evidence(result, answer, verified)
        self._event("verification.passed" if verified else "verification.failed", "verification_agent",
                    "succeeded" if verified else "failed",
                    output_summary={"sql_hash_matches": True, "row_count": result["row_count"],
                                    "validator_findings": result["validator_findings"],
                                    "verification_contract": result.get("verification_contract"),
                                    "verification_reasons": result.get("verification_reasons")})
        return self._finish("COMPLETED", answer,
                            ("medium" if source == 'demo_industrial' else "high") if verified else "insufficient",
                            result=result)

    def _handle_run_exception(self, exc: Exception) -> dict:
        if isinstance(exc, ValueError) and str(exc) == "DOCUMENT_SELECTION_NOT_SEARCHABLE":
            # 与"版本/范围已变化"不同：文件存在且可见，但它没有可用切片，选中它只会
            # 得到无证据的回答。如实说明，而不是返回一个空引用的"成功"答案。
            return self._finish("FAILED_WITH_EVIDENCE",
                                "所选文件尚未建立问答索引（没有可用于检索的切片），暂不可问答；请取消选择该文件后重试。",
                                "insufficient", error_code=str(exc))
        if isinstance(exc, ValueError) and str(exc).startswith("DOCUMENT_SELECTION_"):
            return self._finish("FAILED_WITH_EVIDENCE", "选定文件的版本、状态或范围已变化，请刷新并重新选择。",
                                "insufficient", error_code=str(exc))
        if isinstance(exc, ValueError) and str(exc) == "COLLECTION_NOT_ALLOWED":
            return self._finish("FAILED_WITH_EVIDENCE", "当前请求范围不允许访问该文档集合。",
                                "insufficient", error_code="COLLECTION_NOT_ALLOWED")
        logging.exception("DataMind Agent run %s failed", self.run_id)
        self._event("verification.failed", "orchestrator", "failed", error_code="INTERNAL_ERROR")
        return self._finish("FAILED_WITH_EVIDENCE", "服务执行失败，请检查运行记录。", "insufficient",
                            error_code="INTERNAL_ERROR")

    def run(self, question: str, *, database_sources: list[str] | None = None,
            document_collections: list[str] | None = None, document_refs: list[dict] | None = None, mode: str = "auto",
            history: list[dict] | None = None, generator=None, rag_generator=None, retriever=None,
            cross_source_evidence: dict | None = None,
            conversation_id: str | None = None,
            intent_analyzer=None, answer_synthesizer=None,
            enable_conversation_llm: bool | None = None) -> dict:
        """Run one request. ``history`` is optional client-supplied multi-turn context.

        A run may optionally be *attributed* to a persisted chat session via ``conversation_id``
        (the row is stamped and the session's title/updated_at are touched best-effort). That
        attribution is bookkeeping only: the multi-turn transcript is STILL client-supplied per
        request through ``history``, and ``scope`` is never inherited from an earlier call — a
        request without a scope uses the default scope, exactly as it did before multi-turn
        support existed.
        """
        # A malformed session id is treated as ABSENT rather than raising: attributing a run to a
        # session is side bookkeeping, and a stale/bad id from a client must never cost the user an
        # answer. The run still executes and persists, just without a conversation_id. (The safer
        # option, and consistent with the soft-delete/no-oracle stance of the sessions API.)
        if conversation_id is not None and not (isinstance(conversation_id, str)
                                                and _SESSION_ID_RE.match(conversation_id)):
            conversation_id = None
        history = normalize_history(history)
        sources = database_sources if database_sources is not None else list(DATABASE_SOURCES)
        effective_conv_llm = (
            enable_conversation_llm
            if enable_conversation_llm is not None
            else self.enable_conversation_llm
        )
        use_live_llm = _resolve_conversation_llm_enabled(
            effective_conv_llm,
            generator=generator,
            rag_generator=rag_generator,
            cross_source_evidence=cross_source_evidence,
        )
        # WP7: frame the turn *before* routing/clarification/retrieval. Only a history-bearing
        # request consults the frame, so a request without history keeps the pre-multi-turn path
        # (route, scope, prompt) byte for byte. The authorization boundary is not inherited: the
        # frame's proposals are checked against this request's scope by ``scope_check``.
        decision = (resolve_turn(question, history, mode=mode, allowed_sources=sources,
                                 allowed_collections=document_collections) if history else None)
        resolution_frame = decision["_frame"] if decision else None
        if document_refs is not None and mode == "auto":
            rule_route = "rag"
        elif decision is not None:
            rule_route = decision["route"]
        else:
            rule_route = route_for(question, mode)

        plan = self._build_plan(question, rule_route, document_refs=document_refs, decision=decision)
        self._persist_initial_run(question, rule_route, plan, conversation_id)
        try:
            if decision is not None and decision["error_code"]:
                # An inherited scope proposal outside this request's scope: refuse (fail closed)
                # instead of silently answering from a wider or different source.
                message = ("当前请求范围不允许访问该数据源。"
                           if decision["error_code"] == "SOURCE_NOT_ALLOWED"
                           else "当前请求范围不允许访问该文档集合。")
                return self._finish("FAILED_WITH_EVIDENCE", message, "insufficient",
                                    error_code=decision["error_code"])
            if document_refs is not None and rule_route != 'rag':
                return self._finish('FAILED_WITH_EVIDENCE', '指定文件范围仅用于文档问答，请选择文档模式。',
                                    'insufficient', error_code='DOCUMENT_SELECTION_MODE_INVALID')

            intent_decision, plan = self._analyze_and_record_intent(
                question,
                mode=mode,
                rule_route=rule_route,
                database_sources=database_sources,
                document_collections=document_collections,
                document_refs=document_refs,
                history=history,
                decision=decision,
                resolution_frame=resolution_frame,
                use_live_llm=use_live_llm,
                intent_analyzer=intent_analyzer,
            )
            route = intent_decision["route"]

            if route == "direct":
                return self._run_direct(
                    question, plan, intent_decision, sources, document_collections,
                    history=history, use_live_llm=use_live_llm, synthesizer=answer_synthesizer,
                )
            if route == "clarify":
                clarification_msg = intent_decision.get("clarification") or "能补充一点具体条件吗？这样我好更准确地帮你查。"
                return self._finish("NEEDS_CLARIFICATION", clarification_msg, "insufficient",
                                    error_code="AMBIGUOUS_QUERY", question=question,
                                    missing_slots=intent_decision.get("missing_slots") or [])
            if route == "cross_source":
                # WP2: the cross-source branch now runs the typed evidence-graph engine. It stays
                # fail-closed — ``cross_source.run`` returns a stable error code whenever an evidence
                # graph with complete bindings cannot be built, and never invents an answer.
                return self._run_cross_source(question, plan, database_sources, document_collections,
                                              cross_source_evidence)
            if route == 'industrial':
                return self._run_industrial(question, plan, database_sources, document_collections)
            if route == "rag":
                if decision is not None and decision["collections"] is not None \
                        and document_collections is None:
                    # An inherited document collection is a *proposal*; it still travels through
                    # the retriever's own COLLECTIONS check.
                    document_collections = decision["collections"]
                call_retriever = retriever
                if resolution_frame is not None and resolution_frame.inherited_from_turn is not None:
                    query_text = frame_to_query(question, resolution_frame)["text"]
                    if query_text != question:
                        call_retriever = _FrameRetriever(retriever or KnowledgeRetriever(), query_text)
                return self._run_rag(
                    question, plan, document_collections, document_refs=document_refs,
                    generator=rag_generator, retriever=call_retriever, history=history,
                    intent=intent_decision, use_live_llm=use_live_llm,
                    answer_synthesizer=answer_synthesizer,
                )
            return self._run_sql(
                question, plan, sources, decision, intent_decision,
                generator=generator, history=history, resolution_frame=resolution_frame,
                use_live_llm=use_live_llm, answer_synthesizer=answer_synthesizer,
            )
        except Exception as exc:
            return self._handle_run_exception(exc)

    def _run_cross_source(self, question, plan, sources, collections, evidence=None):
        """WP2: run the evidence-graph engine and persist the typed graph (best effort).

        The engine is fail-closed by construction: no typed graph with complete bindings means a
        stable error code (``CROSS_SOURCE_EVIDENCE_INSUFFICIENT`` / ``DOC_BINDING_MISSING`` /
        ``CONFLICT_UNRESOLVED``), never a guessed answer. Only *new* response keys are added
        (``cross_source_result``); the SQL/RAG/industrial response shapes are untouched.
        """
        from . import cross_source, evidence_graph, knowledge
        # H1 (round-1 security review): an **explicitly empty** allow-list means "no source is
        # allowed" and must be refused — never read as "any source is allowed", which let
        # ``cross_source.live_sql_evidence`` auto-select one.
        # R4: ``None`` is *not* an empty allow-list. It is the request that narrowed nothing, so it
        # runs under the *default* scope (``DATABASE_SOURCES``), exactly like the SQL path's
        # ``sources`` default, and the source is inferred from the question by ``source_for``
        # (always a member of ``DATABASE_SOURCES``). Round 2 read the raw request value here, so a
        # request without a ``scope`` was refused with SOURCE_NOT_ALLOWED before any evidence
        # adapter ran. Only ``[]`` (or an unregistered name) stops at this gate.
        if sources is not None and (not sources or any(s not in DATABASE_SOURCES for s in sources)):
            return self._finish("FAILED_WITH_EVIDENCE", "当前请求范围不允许访问该数据源。",
                                "insufficient", error_code="SOURCE_NOT_ALLOWED")
        # M2: the collection whitelist had drifted from the retriever's own vocabulary
        # (``public_kb`` / ``ohr_bench`` do not exist; ``demo_kb`` / ``ohrbench_kb`` do). One
        # source of truth, no second list to keep in sync. The same None/[] distinction holds:
        # ``None`` keeps the default collection set, an explicit ``[]`` is a denial (the retriever
        # refuses it on its own; deciding here keeps the verdict on the scope gate instead of
        # degrading into "no document evidence").
        if collections is not None and (not collections or
                                        any(c not in knowledge.COLLECTIONS for c in collections)):
            return self._finish("FAILED_WITH_EVIDENCE", "当前请求范围不允许访问该文档集合。",
                                "insufficient", error_code="COLLECTION_NOT_ALLOWED")
        self._event("plan.created", "planner", "succeeded",
                    output_summary={"route": "cross_source", "plan_id": plan["plan_id"],
                                    "tasks": plan["tasks"]})
        with self.conn.cursor() as cur:
            cur.execute("UPDATE runs SET status='EXECUTING', versions=%s WHERE run_id=%s",
                        (Json({"cross_source": cross_source.CROSS_SOURCE_VERSION,
                               "graph": evidence_graph.GRAPH_VERSION,
                               "model": settings().get("NEW_API_MODEL")}), self.run_id))
        self._event("tool.started", "cross_source_agent", "running",
                    tool_name="evidence_graph", input_summary={"sources": sources,
                                                               "document_collections": collections})
        started = time.monotonic()

        def persist(graph):
            with self.conn:
                return evidence_graph.persist(self.conn, self.run_id, graph)

        try:
            if evidence is not None:
                # Injected evidence (tests / offline evaluation): the real pipeline and the real
                # persistence path run, only the two adapters are replaced — the same seam the SQL
                # and RAG routes already expose through ``generator=`` / ``retriever=``.
                result = cross_source.plan(
                    question, sources, collections, sql_evidence=evidence.get('sql'),
                    rag_evidence={'blocks': evidence.get('docs') or []},
                    aliases=evidence.get('aliases'), authority_rules=evidence.get('authority_rules'),
                    alias_registry_available=evidence.get('alias_registry_available', True),
                    on_graph=persist, run_ref=self.run_id)
            else:
                result = cross_source.run(question, database_sources=sources,
                                          document_collections=collections, on_graph=persist,
                                          run_ref=self.run_id)
        except cross_source.CrossSourceError as exc:
            # A refused scope (empty allow-list reaching the SQL adapter, H1) is not an internal
            # failure: it keeps its own stable code instead of degrading into INTERNAL_ERROR.
            self._event("verification.failed", "cross_source_agent", "failed",
                        error_code=exc.code,
                        output_summary={"detail": exc.detail, "route": "cross_source"})
            return self._finish("FAILED_WITH_EVIDENCE", "当前请求范围不允许访问该数据源。",
                                "insufficient", error_code=exc.code)
        except Exception:
            logging.exception("Cross-source run %s failed", self.run_id)
            self._event("verification.failed", "cross_source_agent", "failed",
                        error_code="INTERNAL_ERROR")
            return self._finish("FAILED_WITH_EVIDENCE", "跨源核验执行失败，请查看运行记录。",
                                "insufficient", error_code="INTERNAL_ERROR")
        result["elapsed_ms"] = round((time.monotonic() - started) * 1000, 1)
        self._record_cross_source_claims(result)
        summary = {"graph": result.get("graph_summary"), "claims": len(result.get("claims") or []),
                   "conflicts": len(result.get("conflicts") or []),
                   "unresolved_conflicts": len(result.get("unresolved_conflicts") or []),
                   "repair_attempts": result.get("repair_attempts", 0),
                   "link_counts": result.get("link_counts"), "warnings": result.get("warnings")}
        status = result.get("status")
        if status == "completed":
            self._event("verification.passed", "cross_source_agent", "succeeded",
                        output_summary=summary)
            return self._finish("COMPLETED", result["answer"], "medium", result=result)
        if status == "abstained":
            self._event("verification.failed", "cross_source_agent", "warning",
                        error_code=result.get("error_code"), output_summary=summary)
            return self._finish("ABSTAINED", result["answer"], "insufficient",
                                error_code=result.get("error_code"), result=result)
        self._event("verification.failed", "cross_source_agent", "failed",
                    error_code=result.get("error_code"), output_summary=summary)
        return self._finish("FAILED_WITH_EVIDENCE", result["answer"], "insufficient",
                            error_code=result.get("error_code"), result=result)

    def _record_cross_source_claims(self, result):
        """Persist the claims of a cross-source run; the evidence nodes/edges are already stored."""
        claims = result.get("claims") or []
        if not claims:
            return
        try:
            with self.conn.cursor() as cur:
                for claim in claims:
                    bound = claim.get("binding_status") == "bound" and not claim.get("binding_problems")
                    cur.execute("""INSERT INTO claims(claim_id, run_id, text, status, evidence_ids,
                                   confidence_level, verification) VALUES (%s,%s,%s,%s,%s,%s,%s)
                                   ON CONFLICT (claim_id) DO NOTHING""",
                                (claim["claim_id"], self.run_id, claim["text"],
                                 "verified" if bound and result.get("status") == "completed" else "insufficient_evidence",
                                 list(claim.get("evidence_node_ids") or []), "medium",
                                 Json({"binding": claim.get("binding"),
                                       "binding_problems": claim.get("binding_problems"),
                                       "cross_source_version": result.get("cross_source_version"),
                                       "graph_digest": (result.get("graph_summary") or {}).get("graph_digest"),
                                       "full_semantic_entailment": "not_independently_verified"})))
            self._event("evidence.attached", "cross_source_agent", "succeeded",
                        output_summary={"claim_count": len(claims),
                                        "graph_digest": (result.get("graph_summary") or {}).get("graph_digest")})
        except Exception:
            logging.exception("Cross-source claim persistence failed for %s", self.run_id)
            result["persistence_error"] = "CLAIM_PERSISTENCE_FAILED"

    def _run_industrial(self, question, plan, sources, collections):
        from .industrial import run, parse_question
        if sources is not None and set(sources) != {'demo_industrial'}:
            return self._finish('FAILED_WITH_EVIDENCE','当前请求范围不允许访问工业演示数据。','insufficient',error_code='SOURCE_NOT_ALLOWED')
        if collections is not None and set(collections) != {'industrial_demo'}:
            return self._finish('FAILED_WITH_EVIDENCE','当前请求范围不允许访问工业演示文档。','insufficient',error_code='COLLECTION_NOT_ALLOWED')
        try:
            scope=parse_question(question)
        except (ValueError,OverflowError):
            return self._finish('NEEDS_CLARIFICATION','请明确一个零件编号（如 A102）、工序号和年月，并询问温度核验。',
                                'insufficient',error_code='INDUSTRIAL_SCOPE_REQUIRED',
                                question=question, missing_slots=[])
        self._event('query.parsed','query_understanding','succeeded',output_summary={'route':'industrial',**scope})
        self._event('plan.created','planner','succeeded',output_summary=plan)
        self._event('tool.started','industrial_agent','running',tool_name='industrial.compare')
        def step(kind,payload):
            self._event(kind,'industrial_agent','succeeded',output_summary=payload)
        try:
            result=run(question,dsn=_read_dsn(),on_step=step)
        except ValueError as exc:
            code=str(exc)
            return self._finish('FAILED_WITH_EVIDENCE','工业核验证据不可用或超出范围，请查看轨迹并补充来源。','insufficient',error_code=code)
        parser_versions=sorted({f['parser_version'] for f in result['facts']})
        with self.conn.cursor() as cur:
            cur.execute('UPDATE runs SET status=%s,versions=%s WHERE run_id=%s',('VERIFYING',Json({
                'rules':result['rule_version'],'authority':result['authority_version'],'dataset':result['dataset'],'sql_snapshot':result['source_snapshot_id'],
                'parser':parser_versions[0] if len(parser_versions)==1 else 'multiple' if parser_versions else None,
                'parsers':parser_versions,'model_used':False}),self.run_id))
        self._record_industrial_evidence(result)
        return self._finish('COMPLETED' if result['rows'] else 'ABSTAINED', result['answer'],
                            'medium' if result['rows'] else 'insufficient',
                            error_code=None if result['rows'] else 'INSUFFICIENT_EVIDENCE',result=result)

    def _record_industrial_evidence(self, result):
        """Retain both sources, rule checks and unresolved conflicts; no source writeback."""
        facts={f['fact_id']:f for f in result['facts']};nodes={}
        with self.conn, self.conn.cursor() as cur:
            def node(kind,ref,payload):
                key=(kind,ref)
                if key not in nodes:
                    eid='ev-'+uuid.uuid4().hex[:16];nodes[key]=eid
                    cur.execute('INSERT INTO evidence_nodes(evidence_id,run_id,node_type,ref_key,payload) VALUES (%s,%s,%s,%s,%s)',
                                (eid,self.run_id,kind,ref,Json(_plain(payload))))
                return nodes[key]
            def edge(left,right,kind):
                cur.execute('INSERT INTO evidence_edges(run_id,src_evidence_id,dst_evidence_id,edge_type) VALUES (%s,%s,%s,%s)',(self.run_id,left,right,kind))
            query=node('SQLQuery',result['sql_hash'],{k:result[k] for k in ('sql','bound_params','sql_hash','source_snapshot_id')})
            def fact_node(fid):
                fact=facts[fid];doc=node('Document',fact['document_id'],{k:fact[k] for k in ('document_id','document_version','source_sha256','title','source_url')})
                key=('DocumentFact',fid)
                created=key not in nodes
                fn=node('DocumentFact',fid,fact)
                if created: edge(fn,doc,'derived_from')
                return fn
            for row in result['rows']:
                rn=node('SQLRow',row['measurement_id'],{k:row.get(k) for k in ('part_id','batch_id','measurement_id','operation_no','metric','value','unit','measured_at','method','quality_id','report_id')})
                edge(rn,query,'derived_from')
                vn=node('VerificationCheck',row['measurement_id'],row);edge(vn,rn,'derived_from')
                for key in ('requirement_fact_id','report_fact_id'):
                    if row.get(key): edge(vn,fact_node(row[key]),'derived_from')
                for issue in row['issues']:
                    for fid in issue.get('fact_ids',[]): edge(vn,fact_node(fid),'derived_from')
                issues=[i for i in row['issues'] if i['kind'] in {'value_conflict','version_overlap','version_difference','entity_alignment','measurement_context'}]
                if row['agreement']=='resolved_equivalent':
                    issues.append({'kind':'unit_equivalence','status':'resolved_equivalent','reason':'DECIMAL_UNIT_CONVERSION_EQUAL'})
                for issue in issues:
                    cid='conf-'+uuid.uuid4().hex[:20]
                    left=[{'kind':'sql_measurement','measurement_id':row['measurement_id'],'snapshot':result['source_snapshot_id']}]
                    right=[{'fact_id':row['report_fact_id']}] if row.get('report_fact_id') else []
                    if issue['kind']=='version_overlap':
                        left=[{'fact_id':issue['fact_ids'][0]}];right=[{'fact_id':f} for f in issue['fact_ids'][1:]]
                    elif issue['kind']=='version_difference':right=[{'fact_id':row['requirement_fact_id']}]
                    record={'conflict_id':cid,'entity_key':{k:row[k] for k in ('part_id','operation_no','batch_id','measurement_id')},
                        'metric':row['metric'],'conflict_type':issue['kind'],'left_fact_refs':left,'right_fact_refs':right,
                        'comparison_context':{k:row[k] for k in ('method','measured_at','produced_at','unit')},
                        'normalized_values':{'production':row['normalized_value'],'report_raw':row['report_value'],'report_unit':row['report_unit']},
                        'rule_id':issue['reason'],'rule_version':result['rule_version'],'resolution_status':issue['status'],
                        'selected_fact_ref':{'fact_id':row['requirement_fact_id']} if issue['kind']=='version_difference' else None,
                        'reason':issue['reason'],'repair_attempt_refs':[]}
                    if issue.get('authority'):
                        record.update(rule_id=issue['authority']['rule_id'],rule_version=issue['authority']['rule_version'],
                                      selected_fact_ref=issue['selected_fact_ref'],authority=issue['authority'])
                        record['normalized_values'].update(selected=row['selected_value'],selected_unit=row['selected_unit'])
                    if issue.get('authority_rule_ids'):
                        record['authority_rule_ids']=issue['authority_rule_ids']
                    cur.execute('''INSERT INTO conflict_records(conflict_id,run_id,entity_key,metric,conflict_type,left_fact_refs,
                                   right_fact_refs,comparison_context,normalized_values,rule_id,rule_version,resolution_status,
                                   selected_fact_ref,reason,payload) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
                        (cid,self.run_id,Json(record['entity_key']),record['metric'],record['conflict_type'],Json(left),Json(right),
                         Json(record['comparison_context']),Json(record['normalized_values']),record['rule_id'],record['rule_version'],
                         record['resolution_status'],Json(record['selected_fact_ref']),record['reason'],Json(record)))
                    cn=node('ConflictRecord',cid,record);edge(cn,vn,'derived_from')
                    if issue.get('authority'):
                        authority=issue['authority'];an=node('AuthorityRule',authority['rule_id'],authority)
                        edge(cn,an,'resolved_by');edge(vn,an,'derived_from')
                # 结论句里的两个枚举由 display_labels 换成中文（与 NodeDetail.vue 同一套措辞）；
                # 未登记的取值原样留在句子里，不兜底成「未知」。
                text=industrial_claim_text(row)
                claim_id='claim-'+uuid.uuid4().hex[:16];claim_node=node('Claim',claim_id,{'text':text});edge(claim_node,vn,'supports')
                cur.execute('INSERT INTO claims(claim_id,run_id,text,status,evidence_ids,confidence_level,verification) VALUES (%s,%s,%s,%s,%s,%s,%s)',
                    (claim_id,self.run_id,text,'warned' if row['compliance'] in {'needs_review','insufficient_evidence'} or row['agreement'] in {'needs_review','insufficient_evidence','unresolved'} else 'verified',
                     [vn],'medium',Json({'rule_version':result['rule_version'],'synthetic_demo':True,'overall_quality_not_asserted':True})))
        self._event('evidence.attached','industrial_agent','succeeded',output_summary={'node_count':len(nodes),'measurement_count':len(result['rows'])})
