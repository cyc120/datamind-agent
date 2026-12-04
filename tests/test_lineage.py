"""P0-3 列级血缘的判据。

对应计划 P0-3 的四条验收，外加两条诚实性断言（未知不猜、矛盾只记录）：

1. 三个确定性形状（单表投影 / 两表连接聚合 / CTE 聚合）与人工标注一致；
2. 无法归属的输出列进 `unknowns`，且**不编造**表列名；
3. 与 Catalog 对不上的来源进 `contradictions`（漂移场景：解析用旧快照、核对用当前），
   同源传参时如实为空；
4. 输入契约与规范化层一致：同样的四类失败必须给出同样的稳定原因码。

另有一条结构性断言：血缘层不引入数据库访问。
"""
import inspect
import unittest

from datamind.catalog import Catalog
from datamind.lineage import (KINDS, LineageError, Source, column_lineage)
from datamind.sql_canonical import REASONS

META = "host=127.0.0.1 port=5432 dbname=datamind_meta user=readonly_user password=readonly_dev"


class _OldSnapshot:
    """P1-6 漂移场景的替身：旧快照里 `orders` 还有 `amount` 列。"""

    tables = {"orders": {"order_id": "integer", "amount": "numeric"}}
    columns = {("orders", "order_id"): {"data_type": "integer"},
               ("orders", "amount"): {"data_type": "numeric"}}
    relations = []


class _MissingColumnSnapshot:
    """解析用快照里缺少被 SELECT 的列：血缘必须如实记未知，而不是杀掉整个分析。"""

    tables = {"orders": {"order_id": "integer"}}
    columns = {("orders", "order_id"): {"data_type": "integer"}}
    relations = []


class _LineageCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = Catalog(META, "demo_retail")

    def sources(self, sql, output, **kwargs):
        result = column_lineage(sql, self.catalog, **kwargs)
        return result.columns.get(output, ())

    def assert_source(self, sql, output, kind, table, column):
        self.assertEqual(self.sources(sql, output),
                         (Source(kind=kind, table=table, column=column),),
                         f"{output} 的来源与人工标注不一致：{sql}")


class DeterministicShapesTest(_LineageCase):
    """① 三个形状的边集合必须与人工标注逐字段相等。"""

    def test_single_table_projection(self):
        sql = "SELECT order_id, order_status FROM orders WHERE order_status = 'paid'"
        self.assert_source(sql, "order_id", "base_column", "orders", "order_id")
        self.assert_source(sql, "order_status", "base_column", "orders", "order_status")

    def test_two_table_join_with_aggregate(self):
        sql = ("SELECT c.region_id, SUM(oi.quantity) AS qty FROM order_items oi "
               "JOIN orders o ON oi.order_id = o.order_id "
               "JOIN customers c ON o.customer_id = c.customer_id GROUP BY c.region_id")
        self.assert_source(sql, "region_id", "base_column", "customers", "region_id")
        self.assert_source(sql, "qty", "aggregate", "order_items", "quantity")

    def test_cte_aggregate_resolves_through_the_cte_to_the_base_table(self):
        # 实测（2026-11-24）：sqlglot 29 能穿透 CTE 聚合，因此 SQLLineage 只作备选。
        sql = ("WITH t AS (SELECT o.customer_id AS cid, SUM(oi.quantity) AS total "
               "FROM order_items oi JOIN orders o ON oi.order_id = o.order_id "
               "GROUP BY o.customer_id) "
               "SELECT r.region_name, SUM(t.total) AS grand FROM t "
               "JOIN customers c ON t.cid = c.customer_id "
               "JOIN regions r ON c.region_id = r.region_id GROUP BY r.region_name")
        self.assert_source(sql, "region_name", "base_column", "regions", "region_name")
        self.assert_source(sql, "grand", "aggregate", "order_items", "quantity")

    def test_multiple_sources_are_deduplicated_and_stable(self):
        sources = self.sources("SELECT quantity + discount AS both FROM order_items", "both")
        self.assertEqual(sources, (Source("base_column", "order_items", "discount"),
                                   Source("base_column", "order_items", "quantity")))

    def test_expression_dependency_points_at_the_base_column_it_consumes(self):
        # 语义：算术/函数归到它消费的基表列上——那才是"这一列来自哪里"的答案。
        self.assert_source("SELECT order_id * 2 AS doubled FROM orders",
                           "doubled", "base_column", "orders", "order_id")


class ConstantAndAggregateTest(_LineageCase):
    """没有基表列的输出列：要么是常量，要么是"对行做的聚合"，都不是猜测。"""

    def test_string_literal_is_a_constant(self):
        self.assert_source("SELECT 'x' AS tag FROM orders", "tag", "constant", None, None)

    def test_null_literal_is_a_constant(self):
        self.assert_source("SELECT NULL AS nothing FROM orders",
                           "nothing", "constant", None, None)

    def test_count_star_is_an_aggregate_without_a_base_column(self):
        self.assertEqual(self.sources("SELECT count(*) AS n FROM orders", "n"),
                         (Source("aggregate", None, None),))

    def test_count_star_is_not_reported_as_unknown(self):
        # `count(*)` 没有来源列，但它是**已解析**的聚合；把它丢进 unknowns 会掩盖真实未知。
        self.assertEqual(column_lineage("SELECT count(*) AS n FROM orders", self.catalog).unknowns, ())


class UnknownIsNeverGuessedTest(_LineageCase):
    """② 解析不开就记未知，绝不填一个看起来合理的表列名。"""

    def test_unresolvable_output_goes_to_unknowns_without_a_fabricated_source(self):
        result = column_lineage("SELECT o.order_id, o.amount AS gone FROM orders o",
                                self.catalog, schema_catalog=_MissingColumnSnapshot())
        self.assertIn("gone", result.unknowns)
        self.assertEqual(result.columns["gone"], (Source("unknown", None, None),))

    def test_resolution_failure_is_statement_wide_and_says_so(self):
        """实测行为（2026-11-24）：一列解析不开会让**整句**退化成 unknown。

        sqlglot 的 `lineage()` 先对整句做 qualify，所以"另一列仍然可信"是不可能的；
        这里把这个事实钉住，避免下游把退化结果当成"部分可信"。
        """
        result = column_lineage("SELECT o.order_id, o.amount AS gone FROM orders o",
                                self.catalog, schema_catalog=_MissingColumnSnapshot())
        self.assertTrue(result.statement_unresolved)
        self.assertEqual(result.columns["order_id"], (Source("unknown", None, None),))
        self.assertEqual(sorted(result.unknowns), ["gone", "order_id"])

    def test_a_resolvable_statement_is_not_flagged_unresolved(self):
        result = column_lineage("SELECT order_id FROM orders", self.catalog)
        self.assertFalse(result.statement_unresolved)
        self.assertEqual(result.unknowns, ())

    def test_unknown_kind_carries_no_table_or_column(self):
        for source in column_lineage("SELECT o.amount AS gone FROM orders o", self.catalog,
                                     schema_catalog=_MissingColumnSnapshot()).columns["gone"]:
            self.assertEqual(source.kind, "unknown")
            self.assertIsNone(source.table)
            self.assertIsNone(source.column)

    def test_kind_registry_is_closed(self):
        self.assertEqual(KINDS, frozenset({"base_column", "aggregate", "constant", "unknown"}))
        with self.assertRaises(ValueError):
            Source(kind="invented")


class ContradictionTest(_LineageCase):
    """③ 与 Catalog 对不上就记录，不修改任何东西。"""

    def test_drift_snapshot_is_reported_as_a_contradiction(self):
        # 旧快照承认 orders.amount，当前 Catalog 已经没有这一列 ⇒ 必须报出来。
        sql = "SELECT o.order_id, o.amount FROM orders o"
        old = column_lineage(sql, self.catalog, schema_catalog=_OldSnapshot())
        self.assertEqual(old.contradictions, ("amount <- orders.amount",))
        # 解析本身仍然成功：矛盾是"记录"，不是"拒绝分析"。
        self.assertEqual(old.columns["amount"], (Source("base_column", "orders", "amount"),))

    def test_same_source_is_structurally_empty_and_that_is_honest(self):
        # 同源传参时两条视图来自同一份 columns，结构上不可能矛盾——如实为空。
        self.assertEqual(column_lineage("SELECT order_id FROM orders", self.catalog).contradictions, ())

    def test_result_is_deterministic(self):
        sql = "SELECT o.order_id, o.amount FROM orders o"
        first = column_lineage(sql, self.catalog, schema_catalog=_OldSnapshot())
        second = column_lineage(sql, self.catalog, schema_catalog=_OldSnapshot())
        self.assertEqual(first, second)


class InputContractTest(_LineageCase):
    """④ 输入契约与规范化层一致（同样的失败给同样的码）。"""

    def blocked(self, sql, reason):
        with self.assertRaises(LineageError) as cm:
            column_lineage(sql, self.catalog)
        self.assertEqual(cm.exception.reason, reason)

    def test_four_failure_modes_match_the_canonical_layer(self):
        self.blocked("", "EMPTY_OR_OVERSIZED_SQL")
        self.blocked("SELECT FROM WHERE", "SYNTAX_ERROR")
        self.blocked("SELECT count(*) FROM orders; SELECT count(*) FROM customers",
                     "MULTIPLE_STATEMENTS")
        self.blocked("DELETE FROM orders", "SELECT_ONLY")

    def test_reason_codes_are_a_subset_of_the_canonical_registry(self):
        from datamind.lineage import LINEAGE_REASONS
        self.assertTrue(LINEAGE_REASONS.issubset(REASONS))

    def test_unregistered_reason_is_refused(self):
        with self.assertRaises(ValueError):
            LineageError("NOT_A_REAL_REASON")


class NoDatabaseAccessTest(unittest.TestCase):
    def test_module_does_not_touch_a_database(self):
        from datamind.lineage import column_lineage as function
        code = inspect.getsource(inspect.getmodule(function))
        code = code.split('"""', 2)[2] if code.count('"""') >= 2 else code
        for forbidden in ("psycopg2", "execute(", "connect(", "commit("):
            self.assertNotIn(forbidden, code, f"血缘层不得出现 {forbidden}")


if __name__ == "__main__":
    unittest.main()
