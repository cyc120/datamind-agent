"""列级血缘：静态推导"这个输出列来自哪张基表的哪一列"，不执行任何查询。

对应 [可化用计划](docs/QUERY_GOVERNANCE_PLAN.md) P0-3。

**这份结论的边界（必须随结果一起对外说明）**

* 它是**静态推导**，不是运行时数据流：只能说明"该 SQL 的该输出列在语法上来自这些列"，
  不能写成"这些列的变更必然影响该列为该值"。
* 解析不开的输出列（窗口、某些方言构造、无法归属的表达式）一律进 `unknowns`，
  **不猜、不用分页/表名近似**；`kind="unknown"` 的来源也不带假的表列名。
* 与 `catalog.columns` 对不上的来源进 `contradictions`：**只记录，不改数据、不改结论**，
  因为这里是只读分析面，没有裁决权。

实现上复用 P0-1 的 `single_select_tree` 与 `mapping_schema`：输入契约与 schema 绑定
必须与规范化层完全一致，否则"同一查询"和"同一列"会分叉。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.lineage import lineage as sqlglot_lineage

from .sql_canonical import CanonicalizationError, mapping_schema, single_select_tree

#: 来源类型。`base_column` = 直接取自基表列；`aggregate` = 该列由聚合产生；
#: `constant` = 字面量/无来源常量；`unknown` = 无法归属。
KINDS = frozenset({"base_column", "aggregate", "constant", "unknown"})

#: 与 `sql_canonical.REASONS` 的前四个对齐：血缘与规范化接受同一份输入契约。
LINEAGE_REASONS = frozenset({
    "EMPTY_OR_OVERSIZED_SQL",
    "SYNTAX_ERROR",
    "MULTIPLE_STATEMENTS",
    "SELECT_ONLY",
})


class LineageError(ValueError):
    def __init__(self, reason: str):
        if reason not in LINEAGE_REASONS:
            raise ValueError(f"未登记的血缘失败原因：{reason}")
        self.reason = reason
        super().__init__(f"SQL_LINEAGE_FAILED: {reason}")


@dataclass(frozen=True)
class Source:
    """一个输出列的一个来源。`kind="unknown"` 时表与列都是 `None`。"""

    kind: str
    table: str | None = None
    column: str | None = None

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(f"未登记的血缘来源类型：{self.kind}")


@dataclass(frozen=True)
class ColumnLineage:
    columns: dict[str, tuple[Source, ...]] = field(default_factory=dict)
    contradictions: tuple[str, ...] = ()
    unknowns: tuple[str, ...] = ()
    #: 实测行为（2026-11-24）：sqlglot 的 `lineage()` 会先对**整句**做 qualify，
    #: 因此只要有一列解析不开，同一句里**所有**输出列都会一起退化成 unknown。
    #: 这个标志把它显式化：为真时 `columns` 不是"部分可信"，而是"整句没有血缘"。
    statement_unresolved: bool = False
    engine: str = "sqlglot.lineage"


def _has_aggregate(expression) -> bool:
    if expression is None:
        return False
    return any(isinstance(node, exp.AggFunc) for node in expression.walk())


def _leaf_sources(node, *, aggregated: bool, out: list[Source]) -> None:
    """递归收集叶子来源。节点的 `expression` 是 `Table` 时它才是基表列。

    `expression` 要先脱掉 `Alias`：投影在树上是 `'x' AS tag` / `o.order_id AS order_id`
    这种形状，不脱壳会把字面量误判成"无法归属"。
    表达式（算术、函数）不作单独一类：它归到**它消费的基表列**上，
    因为那才是"这一列来自哪里"的答案；只有不含任何基表列的才落到常量/未知。
    """
    aggregated = aggregated or _has_aggregate(node.expression)
    if not node.downstream:
        expression = node.expression
        if isinstance(expression, exp.Alias):
            expression = expression.this
        if isinstance(expression, exp.Table):
            name = node.name or ""
            out.append(Source(kind="aggregate" if aggregated else "base_column",
                              table=expression.name,
                              column=name.split(".")[-1] if name else None))
            return
        if isinstance(expression, (exp.Literal, exp.Null, exp.Boolean)):
            out.append(Source(kind="constant"))
            return
        if expression is None:
            out.append(Source(kind="unknown"))
            return
        # 例如 `COUNT(*)`、`CAST(...)`：没有基表列可归属，但**不编造**表列名。
        out.append(Source(kind="aggregate" if aggregated else "unknown"))
        return
    for child in node.downstream:
        _leaf_sources(child, aggregated=aggregated, out=out)


def column_lineage(sql: str, catalog, *, schema_catalog=None) -> ColumnLineage:
    """求每个顶层输出列的来源。输入应是**已通过 Guard** 的 SQL 文本。

    `schema_catalog` 是"用来解析列归属"的 Catalog，默认与 `catalog` 相同。
    两者**分开**的理由是 P1-6 的漂移场景：一条 SQL 可能是在旧快照下通过 Guard 的，
    而如今列已被下线——那时解析用旧快照、核对用当前 Catalog，
    `contradictions` 才会真的非空。同源传参时该字段结构上恒为空，
    这是**如实为空**，不是"没有检查"。
    """
    try:
        tree = single_select_tree(sql)
    except CanonicalizationError as exc:
        raise LineageError(exc.reason) from exc
    schema = mapping_schema(schema_catalog if schema_catalog is not None else catalog)
    known_columns = set(getattr(catalog, "columns", {}))
    columns: dict[str, tuple[Source, ...]] = {}
    unknowns: list[str] = []
    contradictions: list[str] = []
    statement_unresolved = False
    for projection in tree.selects:
        output = projection.alias_or_name
        if not output:
            continue
        try:
            root = sqlglot_lineage(output, tree.copy(), schema=schema, dialect="postgres")
        except (SqlglotError, KeyError, ValueError):
            # 解析不开就如实记未知：`unknowns` 与 `columns[output]` 两处都留痕。
            # 注意这是**整句**退化：见 `statement_unresolved` 的说明。
            unknowns.append(output)
            columns[output] = (Source(kind="unknown"),)
            statement_unresolved = True
            continue
        collected: list[Source] = []
        _leaf_sources(root, aggregated=False, out=collected)
        # **排序**而不只去重：实测 sqlglot 的 downstream 遍历顺序在进程间不稳定
        # （PYTHONHASHSEED 不同即变），照遍历顺序输出会让"同一 SQL 两次分析结果相同"
        # 这条验收时真时假。按 (kind, table, column) 排序才是可复核的确定性。
        deduped = sorted(set(collected),
                         key=lambda source: (source.kind, source.table or "", source.column or ""))
        if not deduped or all(source.kind == "unknown" for source in deduped):
            unknowns.append(output)
        for source in deduped:
            if source.kind in {"base_column", "aggregate"} and source.table and source.column:
                if (source.table, source.column) not in known_columns:
                    contradictions.append(f"{output} <- {source.table}.{source.column}")
        columns[output] = tuple(deduped)
    return ColumnLineage(columns=columns,
                         contradictions=tuple(sorted(set(contradictions))),
                         unknowns=tuple(sorted(set(unknowns))),
                         statement_unresolved=statement_unresolved)
