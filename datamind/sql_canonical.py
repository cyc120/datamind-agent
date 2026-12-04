"""SQL 规范化影子层：只产出**指纹与诊断文本**，绝不回写为待执行 SQL。

为什么要有这一层（对应 [可化用计划](docs/QUERY_GOVERNANCE_PLAN.md) P0-1）：

* 缓存需要一个"同一个查询"的判据，而模型每次写出的 SQL 在别名、谓词顺序、大小写上
  都不同；`guard_sql` 的产物仍是原文，无法当键。
* 诊断需要一个稳定的等价形式，才能向用户解释"这两次只是写法不同"。

**安全边界（本模块的全部约定）**

1. 规则子集是**收窄**的：`qualify → normalize → canonicalize → simplify`。
   显式**不用** `sqlglot.optimizer.optimize()` 的默认规则表——它含
   `optimize_joins`/`eliminate_joins`/`merge_subqueries`/`eliminate_subqueries`，
   会真实改写连接与子查询；把那种级别的重写结果当"同一查询"，等于把语义差异
   说成写法差异（P0-1 的验收第 2 条就是钉这一点）。
2. 失败关闭：空/超长、解析失败、多语句、非 SELECT、列无法解析，一律
   `CanonicalizationError`（带稳定 `reason`），**不降级成"原文摘要"**——
   猜出来的键会让两次不同的查询互相命中。
3. **表别名参与规范化**（`canonicalize_table_aliases=True`，29.0.1 实测）：
   `orders o` / `orders x` / `orders`（无别名）三种写法收敛到同一个 `_0`。
   这是必要的——模型每次生成都会换别名，若别名进摘要，"同一个问题"永远命不中。
   投影别名**故意保留**：它决定返回结果的列名，是可观察差异（见测试
   `test_projection_alias_rename_changes_the_fingerprint`）。
4. 不执行任何 SQL、不建任何数据库连接：本模块只做纯文本/AST 变换，
   `tests/test_sql_canonical.py` 用源码断言钉住"没有数据库驱动、没有 execute"。
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass

from sqlglot import exp, parse
from sqlglot.errors import OptimizeError, ParseError
from sqlglot.optimizer.canonicalize import canonicalize
from sqlglot.optimizer.normalize import normalize
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.simplify import simplify

#: 与 `sql_guard` 对齐的上限：超过它连解析都不做（Guard 也会先拒）。
MAX_SQL_LENGTH = 20_000

#: `canonicalize_sql` 的稳定失败原因。新增原因必须同时在本文件的 docstring 与测试里出现。
#: `UNKNOWN_COLUMN` 与 `UNRESOLVED_COLUMN` 是 sqlglot 29 上两种**不同**的报错
#: （`Unknown column: x` 与 `Column 'x' could not be resolved`），实测分别对应
#: "列根本不在 Catalog 里"与"列在两表间有歧义"，因此不能合并成一个码。
REASONS = frozenset({
    "EMPTY_OR_OVERSIZED_SQL",
    "SYNTAX_ERROR",
    "MULTIPLE_STATEMENTS",
    "SELECT_ONLY",
    "UNKNOWN_COLUMN",
    "UNRESOLVED_COLUMN",
    "QUALIFY_FAILED",
})


class CanonicalizationError(ValueError):
    """规范化失败。`reason` 是稳定码；调用方只允许把它当"没有指纹"，不得当"原文等价"。"""

    def __init__(self, reason: str):
        if reason not in REASONS:
            raise ValueError(f"未登记的规范化失败原因：{reason}")
        self.reason = reason
        super().__init__(f"SQL_CANONICALIZATION_FAILED: {reason}")


@dataclass(frozen=True)
class CanonicalSQL:
    """规范化产物。`sql` 只用于展示与取摘要，**调用方不得拿它去执行**。"""

    sql: str
    digest: str
    warnings: tuple[str, ...]
    tables: tuple[str, ...]


def mapping_schema(catalog) -> dict:
    """把只读 Catalog 投影成 sqlglot 的 `{table: {column: type}}`。

    规范化与血缘共用同一份 schema 绑定，避免两处各自解析导致列归属不一致
    （P0-1/P0-3 的"同一查询"与"同一列"必须是同一个答案）。

    只接受**已在允许清单内**的表：Catalog 构造时已完成 schema/表/列的过滤，
    这里不再放宽。缺 `data_type` 时用 `"UNKNOWN"`，sqlglot 只在类型推断时用到它。
    """
    schema: dict[str, dict[str, str]] = {}
    for (table, column), record in getattr(catalog, "columns", {}).items():
        if table not in getattr(catalog, "tables", {}):
            continue
        schema.setdefault(table, {})[column] = (record.get("data_type") or "UNKNOWN")
    return schema


def _tautology_warnings(tree) -> tuple[str, ...]:
    """恒真条件的**告警**（不改写语义，只供 Guard/诊断使用）。

    两类形状在真实模型输出里反复出现：

    * 布尔真值直接出现在条件里（`OR TRUE`）；
    * 同一字面量与自身比较（`1=1`、`'a'='a'`）。

    这里扫的是**规范化之前**的树：`simplify` 会把它们折叠掉，折叠后就看不见了。
    """
    found = set()
    for node in tree.walk():
        if isinstance(node, exp.Boolean) and node.this is True:
            found.add("BOOLEAN_TRUE")
        elif isinstance(node, exp.EQ):
            left, right = node.left, node.right
            if (isinstance(left, exp.Literal) and isinstance(right, exp.Literal)
                    and left.this == right.this):
                found.add("SELF_EQUAL_LITERAL")
    return tuple(sorted(found))


def single_select_tree(sql: str):
    """解析并校验"恰好一条只读 SELECT"，供规范化与血缘共用。

    共用而不是各写一遍：两处对输入契约的理解一旦分叉，"同一查询"与"同一列"
    就会给出不同的答案（仓库在 R01/R02 上已经吃过一次两套判定的亏）。
    """
    if not sql or len(sql) > MAX_SQL_LENGTH:
        raise CanonicalizationError("EMPTY_OR_OVERSIZED_SQL")
    try:
        statements = [statement for statement in parse(sql, read="postgres") if statement]
    except ParseError as exc:
        raise CanonicalizationError("SYNTAX_ERROR") from exc
    if len(statements) != 1:
        raise CanonicalizationError("MULTIPLE_STATEMENTS")
    tree = statements[0]
    if not isinstance(tree, (exp.Select, exp.Union)):
        raise CanonicalizationError("SELECT_ONLY")
    return tree


def canonicalize_sql(sql: str, catalog) -> CanonicalSQL:
    """把一条只读 SELECT 规范化成稳定文本与摘要。

    与 `guard_sql` 的关系是**并列**而不是替换：Guard 决定"能不能执行"，
    本函数只回答"这是不是一个已经被见过的查询"。调用顺序固定为
    先 Guard 后本函数（分析入口与 P0-2 缓存都按这个顺序）。
    """
    original = single_select_tree(sql)
    warnings = _tautology_warnings(original)
    try:
        tree = qualify(original.copy(), schema=mapping_schema(catalog), dialect="postgres",
                       canonicalize_table_aliases=True)
    except OptimizeError as exc:
        message = str(exc)
        if "Unknown column" in message:
            reason = "UNKNOWN_COLUMN"
        elif "could not be resolved" in message:
            reason = "UNRESOLVED_COLUMN"
        else:
            reason = "QUALIFY_FAILED"
        raise CanonicalizationError(reason) from exc
    except (TypeError, ValueError) as exc:  # sqlglot 对畸形输入的其它失败形态
        raise CanonicalizationError("QUALIFY_FAILED") from exc
    # `normalize()` 在 sqlglot 29 上不接受 dialect 参数；`canonicalize`/`simplify` 接受。
    tree = normalize(tree)
    tree = canonicalize(tree, dialect="postgres")
    tree = simplify(tree, dialect="postgres")
    canonical_text = tree.sql(dialect="postgres")
    tables = tuple(sorted({table.name for table in tree.find_all(exp.Table) if table.name}))
    return CanonicalSQL(sql=canonical_text,
                        digest=hashlib.sha256(canonical_text.encode("utf-8")).hexdigest(),
                        warnings=warnings,
                        tables=tables)


def fingerprint(canonical: CanonicalSQL, catalog_version: str) -> str:
    """把规范化摘要与 Catalog 版本绑成一个缓存键（P0-2 的唯一键来源）。

    版本进键的理由：同一段 SQL 在不同快照下的语义可能不同（列被下线、单位变更），
    P0-1 的验收第 2 条要求"版本变化必然不命中"。
    """
    material = f"{catalog_version}\n{canonical.sql}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()
