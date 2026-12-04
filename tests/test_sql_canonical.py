"""P0-1 规范化影子层的判据。

判据分四组，对应计划里 P0-1 的四条验收：

1. **等价族**：写法不同、语义相同的 SQL 必须落到同一个摘要；
2. **语义差异**：语义不同的 SQL 必须落到不同摘要（这条比第 1 条更重要——
   把"不同查询"判成"同一查询"会让缓存返回别人的答案）；
3. **幂等与可回归**：对规范化结果再规范化必须不变；规范化文本必须仍被
   `guard_sql` 接受（否则缓存键对应的可能是一条根本不能执行的查询）；
4. **失败关闭**：解析/定列失败的输入必须抛稳定原因，不得降级成"原文摘要"。

外加一条结构性断言：本模块**不引入任何数据库访问**（它是纯 AST 变换，
不是第二条执行路径）。

用例里的列名全部取自 `demo_retail` 的真实 Catalog（`orders` 没有 `amount`/`region_id`，
`amount` 在 `order_items.unit_price` 一侧），因此每一句都是**可执行的合法查询**，
判据不是靠"反正都会报错"通过的。
"""
import inspect
import unittest

from datamind.catalog import Catalog
from datamind.sql_canonical import (CanonicalizationError, REASONS, canonicalize_sql,
                                    fingerprint)
from datamind.sql_guard import guard_sql

META = "host=127.0.0.1 port=5432 dbname=datamind_meta user=readonly_user password=readonly_dev"

#: 一句两表连接、全部列都真实存在的基准查询。
JOIN_SQL = ("SELECT o.order_id FROM orders o JOIN customers c "
            "ON o.customer_id = c.customer_id WHERE c.region_id = 1")


class _CanonicalCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = Catalog(META, "demo_retail")

    def digest(self, sql):
        return canonicalize_sql(sql, self.catalog).digest

    def assert_same(self, left, right):
        a, b = self.digest(left), self.digest(right)
        self.assertEqual(a, b, f"应判为同一查询：\n  {left}\n  {right}")

    def assert_different(self, left, right):
        a, b = self.digest(left), self.digest(right)
        self.assertNotEqual(a, b, f"不应判为同一查询：\n  {left}\n  {right}")


class EquivalenceFamiliesTest(_CanonicalCase):
    """① 写法差异必须收敛到同一摘要。"""

    def test_comparison_operand_order(self):
        self.assert_same(
            "SELECT count(*) FROM orders o JOIN customers c ON o.customer_id = c.customer_id "
            "WHERE c.region_id > 1",
            "SELECT count(*) FROM orders o JOIN customers c ON o.customer_id = c.customer_id "
            "WHERE 1 < c.region_id",
        )

    def test_join_on_operand_order(self):
        self.assert_same(
            "SELECT count(*) FROM orders o JOIN customers c ON o.customer_id = c.customer_id",
            "SELECT count(*) FROM orders o JOIN customers c ON c.customer_id = o.customer_id",
        )

    def test_whitespace_parentheses_and_case(self):
        self.assert_same(
            "SELECT count(*) FROM orders WHERE (order_status = 'paid')",
            "select    COUNT( * )\n from orders\n where ((order_status = 'paid'))",
        )

    def test_table_alias_rename(self):
        self.assert_same(
            "SELECT o.order_id FROM orders o WHERE o.order_status = 'paid'",
            "SELECT x.order_id FROM orders x WHERE x.order_status = 'paid'",
        )

    def test_aliased_and_unaliased_table_are_the_same_query(self):
        # 模型在两次生成里经常一次写别名、一次不写；不收敛就等于缓存永不命中。
        self.assert_same(
            "SELECT order_id FROM orders WHERE order_status = 'paid'",
            "SELECT o.order_id FROM orders o WHERE o.order_status = 'paid'",
        )

    def test_join_alias_rename_both_sides(self):
        self.assert_same(
            "SELECT count(*) FROM orders o JOIN customers c ON o.customer_id = c.customer_id "
            "WHERE c.region_id = 1",
            "SELECT count(*) FROM orders a JOIN customers b ON a.customer_id = b.customer_id "
            "WHERE b.region_id = 1",
        )

    def test_projection_alias_rename_changes_the_fingerprint(self):
        """投影别名**故意**参与摘要：它决定返回结果的列名，是可观察差异。

        与表别名的区别：表别名只在查询内部可见，投影别名会出现在响应 payload 的
        `columns` 里；若把它规范化掉，缓存会把 `a` 的结果当 `b` 的答案返回。
        """
        self.assert_different(
            "SELECT order_id AS a FROM orders WHERE order_status = 'paid'",
            "SELECT order_id AS b FROM orders WHERE order_status = 'paid'",
        )


class SemanticDifferenceTest(_CanonicalCase):
    """② 语义不同的写法**不得**互相命中。"""

    def test_different_constant(self):
        self.assert_different(
            "SELECT count(*) FROM customers WHERE region_id = 1",
            "SELECT count(*) FROM customers WHERE region_id = 2",
        )

    def test_extra_predicate(self):
        self.assert_different(
            "SELECT count(*) FROM orders",
            "SELECT count(*) FROM orders WHERE order_status = 'paid'",
        )

    def test_different_table(self):
        self.assert_different("SELECT count(*) FROM orders", "SELECT count(*) FROM customers")

    def test_different_aggregate(self):
        self.assert_different(
            "SELECT SUM(quantity) FROM order_items WHERE order_id = 1",
            "SELECT COUNT(quantity) FROM order_items WHERE order_id = 1",
        )

    def test_different_limit(self):
        self.assert_different(
            "SELECT order_id FROM orders LIMIT 10",
            "SELECT order_id FROM orders LIMIT 20",
        )


class IdempotenceAndRoundTripTest(_CanonicalCase):
    """③ 幂等 + 规范化文本仍是 Guard 接受的查询。"""

    def test_second_pass_changes_nothing(self):
        first = canonicalize_sql(JOIN_SQL, self.catalog)
        second = canonicalize_sql(first.sql, self.catalog)
        self.assertEqual(first.sql, second.sql)
        self.assertEqual(first.digest, second.digest)

    def test_canonical_text_is_still_guard_acceptable(self):
        canonical = canonicalize_sql(JOIN_SQL, self.catalog)
        # 不抛异常即通过：摘要对应的必须是一条 Guard 放行的查询，否则缓存键没有意义。
        checked = guard_sql(canonical.sql, self.catalog)
        self.assertIn("orders", checked.tables)
        self.assertIn("customers", checked.tables)

    def test_tables_are_reported_without_alias_prefix(self):
        self.assertEqual(canonicalize_sql(JOIN_SQL, self.catalog).tables,
                         ("customers", "orders"))


class TautologyWarningTest(_CanonicalCase):
    """恒真条件只留告警，不做静默语义改写。"""

    def test_self_equal_literal_is_reported(self):
        self.assertIn("SELF_EQUAL_LITERAL",
                      canonicalize_sql("SELECT count(*) FROM orders WHERE 1=1 LIMIT 5",
                                       self.catalog).warnings)

    def test_boolean_true_is_reported(self):
        self.assertIn("BOOLEAN_TRUE",
                      canonicalize_sql("SELECT count(*) FROM orders "
                                       "WHERE created_at >= '2024-01-01' OR TRUE",
                                       self.catalog).warnings)

    def test_normal_query_has_no_warning(self):
        self.assertEqual(
            canonicalize_sql("SELECT count(*) FROM orders WHERE order_status = 'paid' LIMIT 5",
                             self.catalog).warnings, ())

    def test_folded_tautology_leaves_no_trace_in_the_text_but_keeps_the_warning(self):
        with_tautology = canonicalize_sql("SELECT count(*) FROM orders WHERE 1=1 LIMIT 5",
                                          self.catalog)
        without = canonicalize_sql("SELECT count(*) FROM orders LIMIT 5", self.catalog)
        # `1=1` 被 simplify 折叠 ⇒ 文本相同（这是正确的：两者语义相同），
        # 区别只存在于告警里——这正是"告警而非静默改写"的含义。
        self.assertEqual(with_tautology.sql, without.sql)
        self.assertEqual(without.warnings, ())
        self.assertNotEqual(with_tautology.warnings, ())


class FailClosedTest(_CanonicalCase):
    """④ 失败必须给出稳定原因，不得产出"原文摘要"。"""

    def blocked(self, sql, reason):
        with self.assertRaises(CanonicalizationError) as cm:
            canonicalize_sql(sql, self.catalog)
        self.assertEqual(cm.exception.reason, reason)
        self.assertEqual(str(cm.exception), f"SQL_CANONICALIZATION_FAILED: {reason}")

    def test_empty_and_oversized(self):
        self.blocked("", "EMPTY_OR_OVERSIZED_SQL")
        self.blocked("SELECT count(*) FROM orders -- " + "x" * 20_000,
                     "EMPTY_OR_OVERSIZED_SQL")

    def test_syntax_error(self):
        self.blocked("SELECT FROM WHERE", "SYNTAX_ERROR")

    def test_multiple_statements(self):
        self.blocked("SELECT count(*) FROM orders; SELECT count(*) FROM customers",
                     "MULTIPLE_STATEMENTS")

    def test_non_select(self):
        self.blocked("DELETE FROM orders", "SELECT_ONLY")

    def test_unknown_column(self):
        # `orders` 里没有 `amount`（金额在 `order_items.unit_price` 一侧）。
        self.blocked("SELECT o.amount FROM orders o", "UNKNOWN_COLUMN")

    def test_ambiguous_unqualified_column(self):
        self.blocked("SELECT o.order_id FROM orders o JOIN customers c "
                     "ON o.customer_id = c.customer_id WHERE customer_id = 1",
                     "UNRESOLVED_COLUMN")

    def test_every_reason_in_the_registry_is_a_stable_string(self):
        # 反向断言：注册表与实现一致（`REASONS` 是本模块对外承诺的失败码集合）。
        self.assertTrue(all(isinstance(reason, str) and reason for reason in REASONS))
        self.assertIn("QUALIFY_FAILED", REASONS)  # 兜底码：无法用输入稳定触达，故只登记

    def test_the_two_distinct_sqlglot_failures_are_not_merged(self):
        # 实测依据：sqlglot 29 对"列不在 schema 里"与"列有歧义"给的是两条不同消息，
        # 混成一个码会让使用者无法区分"改列名"与"加表限定"两种修法。
        self.assertNotEqual(self.digest("SELECT count(*) FROM orders"),
                            self.digest("SELECT count(*) FROM customers"))
        with self.assertRaises(CanonicalizationError) as unknown:
            canonicalize_sql("SELECT o.amount FROM orders o", self.catalog)
        with self.assertRaises(CanonicalizationError) as ambiguous:
            canonicalize_sql("SELECT o.order_id FROM orders o JOIN customers c "
                             "ON o.customer_id = c.customer_id WHERE customer_id = 1",
                             self.catalog)
        self.assertNotEqual(unknown.exception.reason, ambiguous.exception.reason)

    def test_unregistered_reason_is_refused(self):
        with self.assertRaises(ValueError):
            CanonicalizationError("NOT_A_REAL_REASON")


class FingerprintTest(_CanonicalCase):
    """P0-2 的键：摘要相同且版本相同才相同。"""

    def test_catalog_version_participates(self):
        canonical = canonicalize_sql("SELECT count(*) FROM orders", self.catalog)
        self.assertNotEqual(fingerprint(canonical, "v1"), fingerprint(canonical, "v2"))

    def test_same_version_is_stable(self):
        canonical = canonicalize_sql("SELECT count(*) FROM orders", self.catalog)
        self.assertEqual(fingerprint(canonical, "v1"), fingerprint(canonical, "v1"))


class NoDatabaseAccessTest(unittest.TestCase):
    """结构性断言：这一层不引入第二条执行路径。"""

    def test_module_does_not_touch_a_database(self):
        module = inspect.getmodule(canonicalize_sql)
        code = inspect.getsource(module)
        # 只扫代码（docstring 里会**提到**这些词来说明边界，那不是违规）。
        code = code.split('"""', 2)[2] if code.count('"""') >= 2 else code
        for forbidden in ("psycopg2", "execute(", "connect(", "commit("):
            self.assertNotIn(forbidden, code, f"规范化层不得出现 {forbidden}")


if __name__ == "__main__":
    unittest.main()
