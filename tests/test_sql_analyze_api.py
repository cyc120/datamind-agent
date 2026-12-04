"""`POST /v1/sql/analyze` 的接口判据。

这个接口是 P0-1/P0-3 的唯一对外出口，因此要钉住三件事：

1. **它不执行 SQL**：响应里没有数据行，`executed` 恒为 false，且源码里没有把分析结果
   交给执行路径（判据是"响应形状 + 源码里这条路由不引用 `_execute`/`ask`"）；
2. **Guard 拒绝是 200 而不是 4xx**：分析成功、结论是不可执行——这两件事不能混；
3. **授权面按仓库约定**：默认拒绝（匿名 401），有身份即可读。

用例只做静态分析，不写库；创建的是临时账号，测试后清理。
"""
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import auth_fixtures
import datamind.api as api_module
from datamind.api import app

ANALYZABLE = ("SELECT c.region_id, SUM(oi.quantity) AS qty FROM order_items oi "
              "JOIN orders o ON oi.order_id = o.order_id "
              "JOIN customers c ON o.customer_id = c.customer_id GROUP BY c.region_id")


class _AnalyzeCase(unittest.TestCase):
    def setUp(self):
        self.clients = []
        self.client = self.new_client()

    def tearDown(self):
        for client in self.clients:
            auth_fixtures.cleanup(client)
            client.close()

    def new_client(self, roles=("viewer",)):
        client = TestClient(app)
        self.clients.append(client)
        auth_fixtures.login(client, roles, name="SQL 分析接口测试")
        return client

    def analyze(self, sql, client=None, **extra):
        body = {"sql": sql, **extra}
        return (client or self.client).post("/v1/sql/analyze", json=body)


class ReadOnlyAnalysisTest(_AnalyzeCase):
    def test_valid_query_returns_analysis_without_rows(self):
        response = self.analyze(ANALYZABLE)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertFalse(body["executed"])
        self.assertNotIn("rows", response.text)
        self.assertTrue(body["guard"]["allowed"])
        self.assertIn("orders", body["guard"]["tables"])
        self.assertEqual(body["source_id"], "demo_retail")

    def test_lineage_is_present_and_matches_the_hand_annotation(self):
        body = self.analyze(ANALYZABLE).json()
        self.assertEqual(body["lineage"]["columns"]["qty"],
                         [{"kind": "aggregate", "table": "order_items", "column": "quantity"}])
        self.assertEqual(body["lineage"]["columns"]["region_id"],
                         [{"kind": "base_column", "table": "customers", "column": "region_id"}])
        self.assertFalse(body["lineage"]["statement_unresolved"])
        self.assertEqual(body["lineage"]["unknowns"], [])

    def test_canonical_form_carries_digest_and_version_bound_fingerprint(self):
        body = self.analyze(ANALYZABLE).json()
        canonical = body["canonical"]
        self.assertTrue(canonical["digest"])
        self.assertTrue(canonical["fingerprint"])
        self.assertNotEqual(canonical["digest"], canonical["fingerprint"])
        self.assertEqual(canonical["tables"], ["customers", "order_items", "orders"])

    def test_tautology_is_reported_as_a_warning_not_hidden(self):
        body = self.analyze("SELECT count(*) FROM orders WHERE 1=1").json()
        self.assertIn("SELF_EQUAL_LITERAL", body["canonical"]["warnings"])


class GuardRejectionIsStillAnAnalysisTest(_AnalyzeCase):
    def test_write_attempt_is_a_200_with_a_reason(self):
        response = self.analyze("DELETE FROM orders")
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertFalse(body["guard"]["allowed"])
        # `DELETE` 在 `guard_sql` 的第一道判据（必须恰好一条 SELECT）就被拦下，
        # 所以稳定原因是 SELECT_ONLY；这不是"没检查"，而是最早的那道门先命中。
        self.assertEqual(body["guard"]["reason"], "SELECT_ONLY")
        # 被拒时**不产出**规范化与血缘结论：没有可执行语句就没有可分析的查询。
        self.assertIsNone(body["canonical"])
        self.assertIsNone(body["lineage"])

    def test_statement_that_parses_as_select_but_mutates_is_refused_by_the_node_scan(self):
        # `SELECT ... INTO tmp` 与 `SELECT ... FOR UPDATE` 都能通过第一道门，
        # 必须由 AST 节点扫描拦下——两层判据都要有接口级证据。
        for sql in ("SELECT order_id INTO tmp FROM orders",
                    "SELECT order_id FROM orders FOR UPDATE"):
            with self.subTest(sql=sql):
                body = self.analyze(sql).json()
                self.assertFalse(body["guard"]["allowed"])
                self.assertEqual(body["guard"]["reason"], "MUTATION_OR_COMMAND")

    def test_restricted_column_is_refused_with_its_own_reason(self):
        body = self.analyze("SELECT phone FROM customers").json()
        self.assertEqual(body["guard"]["reason"], "RESTRICTED_COLUMN")

    def test_unknown_source_is_a_400(self):
        response = self.analyze("SELECT count(*) FROM orders", source_id="not_a_source")
        self.assertEqual(response.status_code, 400, response.text)
        self.assertEqual(response.json()["detail"]["error_code"], "UNKNOWN_SOURCE")


class AuthorisationTest(_AnalyzeCase):
    def test_anonymous_request_is_denied_before_routing(self):
        anonymous = TestClient(app)
        self.clients.append(anonymous)
        response = anonymous.post("/v1/sql/analyze", json={"sql": "SELECT 1"})
        self.assertEqual(response.status_code, 401, response.text)
        self.assertEqual(response.json()["detail"]["error_code"], "LOGIN_REQUIRED")

    def test_any_authenticated_identity_may_read_the_analysis(self):
        viewer = self.new_client(roles=("viewer",))
        self.assertEqual(self.analyze("SELECT count(*) FROM orders", client=viewer).status_code, 200)


class NoExecutionPathTest(unittest.TestCase):
    """结构性断言：这条路由只能走静态分析，不能接到执行器上。"""

    def test_route_does_not_reference_the_execution_path(self):
        import inspect
        source = inspect.getsource(api_module.sql_analyze)
        for forbidden in ("_execute", "psycopg2", "agent.run"):
            self.assertNotIn(forbidden, source, f"分析入口不得引用执行路径：{forbidden}")

    def test_agent_is_never_constructed(self):
        """行为判据：把 Agent 换成"一构造就炸"，分析仍必须成功。

        走 Agent 就等于走执行链路（`agent.run` 会真的连业务库取行）；
        这条比"源码里没有某个字符串"更强：它证明运行期确实没走那条路。
        """
        client = TestClient(app)
        auth_fixtures.login(client, ("viewer",), name="SQL 分析无执行判据")
        try:
            with patch.object(api_module, "DataMindAgent",
                              side_effect=AssertionError("分析入口不得构造 Agent")):
                response = client.post("/v1/sql/analyze",
                                       json={"sql": "SELECT count(*) FROM orders"})
        finally:
            auth_fixtures.cleanup(client)
            client.close()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["guard"]["allowed"])


if __name__ == "__main__":
    unittest.main()
