# 查询优化与数据治理：可化用计划

> **口径**：本文件只写"已在本仓库定位到落点的改动 + 可测的验收条件"，不承诺日期与百分比，
> 不重复 [路线图](ROADMAP.md) §6 已明确不追的指标。仓库调研与许可证结论见
> [仓库调研](GOVERNANCE_REPO_SURVEY.md)，本文件只负责"怎么用到本项目"。
>
> **与既有里程碑的关系**：本计划**不新增里程碑**。P0/P1 服务于 [路线图](ROADMAP.md) M1
> （核心闭环可用性与性能守门），P2 服务于 M2（知识沉淀与跨源），P3 与 M2 的"来源换版提示"同源；
> P1 的部署形态要求与 M3 的"连接池、可观测"一致。任何一项落地都必须先跑通 M0 基线。

## 0. 结论摘要

**先化用机制，不引入服务。** 本仓库已有的治理骨架比多数开源方案更贴近"可解释、可复核"的目标
（Catalog 白名单 + AST 级 SQL Guard + 语义校验 + 权威规则 + 证据图 + Wiki 契约），
缺的不是又一个平台，而是四个主题上的收口工作：
**① 规范化与缓存（P0-1/P0-2）② 血缘与影响面（P0-3/P3-9）③ 规则与策略的可解释化（P1-4/P1-5）④ 契约与期望（P2-7/P2-8）**，
外加两项可选/独立项（P1-6 漂移检测、P1-7 索引假设检验）与一项语义模型收紧（P3-10）。

| 优先级 | 做什么 | 机制来源（化用，不引入运行时） | 落点 |
| --- | --- | --- | --- |
| P0-1 ✅ 已落地 | SQL 规范化影子层（只用于指纹/诊断，**不替换**送执行语句） | sqlglot `optimizer` 的 qualify/normalize/canonicalize/simplify | [sql_canonical.py](../datamind/sql_canonical.py) |
| P0-2 | 查询指纹缓存（只读、可关、带 catalog 版本栅栏） | 语义层与查询缓存的通行做法（规范化键 + 版本栅栏） | 新增 `datamind/sql_cache.py`，接 `sql_engine._execute` |
| P0-3 ✅ 已落地 | 列级血缘（输出列 ← 基表列），不一致记 unknown | sqlglot `lineage`；备选 SQLLineage | [lineage.py](../datamind/lineage.py) |
| ✅ 已落地 | 只读分析入口 `POST /v1/sql/analyze`（Guard → 规范化 → 血缘，**不执行查询**） | P0-1 与 P0-3 的唯一对外出口 | [api.py](../datamind/api.py) |
| P1-4 | Guard 规则注册表（规则 ID + 中文解释 + 可操作提示 + 一反例一正例） | sqlfluff 的"规则 ID/文档/反例"工程化 | `datamind/sql_guard.py` + 新增 `tests/test_sql_guard_rules.py` |
| P1-5 | 策略集中化（敏感度×单位×角色×跨源）与越权反例集 | OPA/Rego 的"策略即代码"思想，用纯 Python 判定函数 | 新增 `datamind/policy.py` |
| P1-6 | 元数据漂移检测（快照 vs 真实库），漂移 fail-closed | DataHub/OpenMetadata 的 freshness/drift 思想 | 新增 `scripts/check_catalog_drift.py` |
| P1-7（可选） | 索引假设检验：回答"这条查询为什么慢、加索引能快多少" | HypoPG 的假设索引（PG 扩展，不落盘） | 新增 `datamind/index_advisor.py` |
| P2-7 | 数据契约与四类保守期望（非空率/唯一性/枚举域/范围）+ 结果级断言 | datacontract-cli 的契约形态、pandera 的结果断言形态 | 迁移 `022` + 新增 `datamind/contracts.py` |
| P2-8 | 契约结果进入证据面（作为 `quality_findings` 附加，**不阻断**查询） | GE "Data Docs" 的非阻断报告形态 | `datamind/agent.py` / run 详情 |
| P3-9 | 影响面分析（变更 → 待重新核验清单，人工裁决） | OpenLineage 的数据模型（只借结构，不部署 Marquez） | 新增 `datamind/impact.py` |
| P3-10 | `business_metrics` 补成语义模型并收紧语义校验 | Cube / MetricFlow 的"指标+维度+时间粒度+实体"四要素 | 迁移 + `sql_engine._semantic_findings` |

**一条硬约束**：以上全部落在现有技术栈内（Python + PostgreSQL + Qdrant），
不新增 JVM/Go sidecar、不新增第二套向量链路、不引入图数据库、不做自动权威裁决
（[路线图](ROADMAP.md) §6）。

## 1. 现状盘点（本计划的地基，均带文件证据）

| 已有能力 | 证据位置 | 本计划如何复用 |
| --- | --- | --- |
| 只读 Catalog：schema/表允许清单、列元数据（`semantic_role`/`unit`/`enum_map`/`sensitivity`/`freshness`）、已批准连接边 | [catalog.py](../datamind/catalog.py)、[02_metadata.sql](../deploy/init/02_metadata.sql) | 缓存栅栏、契约期望、策略判定、血缘对照 |
| AST 级 SQL Guard：SELECT-only、受限列、白名单函数、笛卡尔/未批准连接、强制 LIMIT、字面量参数化 | [sql_guard.py](../datamind/sql_guard.py) | 规则注册表（P1-4）在此收口；缓存必须"先 guard 后缓存" |
| 语义校验：批准指标表达式、时间范围、状态并集、连接粒度 | [sql_engine.py](../datamind/sql_engine.py) `_semantic_findings` | P3-10 把"表达式结构比对"升级为"语义模型比对" |
| 权威规则：登记/启用/撤销 + 双方原值与依据页 | [authority.py](../datamind/authority.py)、[`/v1/authority/*`](../datamind/api.py) | P3-9 影响面的下游对象之一 |
| 证据图：`evidence_nodes`/`evidence_edges`（节点/边类型白名单、边必须有依据） | [evidence_graph.py](../datamind/evidence_graph.py)、[019_evidence_graph.sql](../db/migrations/019_evidence_graph.sql) | P0-3 血缘边（列级）与 P2-8 契约结果的落点 |
| Wiki 知识投影：词条/不可变修订/断言/证据引用 | [wiki_projection.py](../datamind/wiki_projection.py)、[021_wiki_knowledge.sql](../db/migrations/021_wiki_knowledge.sql) | P3-9 "待重新核验"清单的落点 |
| 执行入口：只读角色校验、`search_path`、`statement_timeout`、101 行上限 | [sql_engine.py](../datamind/sql_engine.py) `_execute` | P0-2 缓存钩子插在 `_execute` 之前（guard 之后） |

**相对缺口（本计划要补的）**：

1. 没有"同一问题的等价 SQL"这个概念——既不能做缓存键，也不能在诊断里说明"这两次为什么只是写法不同"。
2. 没有列级血缘：证据图有 `derived_from` 类边，但没有"哪个输出列来自哪张基表的哪一列"的确定性推导。
3. Guard 的拒绝原因只有 `PolicyError.reason` 字符串，**没有规则注册表**，无法保证"新增规则必有中文解释与可操作提示"（[路线图](ROADMAP.md) M1 第 5 项已提出该要求）。
4. 元数据是**快照**，但没有"快照与真实库是否漂移"的检测；漂移后 Catalog 允许清单可能已经不是真实边界。
5. 没有数据契约/期望层：`schema_columns` 里已声明 `unit`/`enum_map`/`sensitivity`，但**没有检查它们在真实数据上是否成立**。
6. `business_metrics` 有 `grain`/`unit`/`valid_from`/`valid_to`，但校验只用表达式结构；仓库自己记录的残留是"F02 强制面仍窄（仅销售额别名族）"。

## 2. 计划

每个任务统一给四个字段：**落点**、**改动**、**验收口径**（可执行/可判真伪）、**风险与不做什么**。

### P0-1 SQL 规范化影子层

- **落点**：新增 `datamind/sql_canonical.py`；调用点仅两处——诊断输出与 P0-2 的缓存键。
- **改动**：按**收窄的规则子集**做规范化——`qualify(schema=...)` → `normalize()` →
  `canonicalize()` → `simplify()`，输出 `canonical_sql`（postgres 方言）与
  `canonical_digest`（对规范化文本 + Catalog 版本取摘要）。
  **显式不使用 `sqlglot.optimizer.optimize()` 的默认全规则**：其默认规则含
  `optimize_joins`/`eliminate_joins`/`merge_subqueries`/`eliminate_subqueries`，
  会真实改写连接与子查询（[§6](#6-可行性验证记录) 已核对该默认规则表），
  对"同一查询"的判定过于激进。
  **规范化结果绝不回写为待执行 SQL**——它只用于"是否为同一查询"和"诊断展示"；
  `OR TRUE`、`1=1` 一类恒真条件的折叠只产生**告警**（可被 Guard 采纳为拒绝原因，见 P1-4），
  不静默改写语义。
  版本事实（已在 29.0.1 实测）：`normalize()` **没有** `dialect` 参数，
  `canonicalize()`/`simplify()` 有；`qualify()` 默认开启列校验，遇到歧义列会抛
  `OptimizeError`——这是**可利用的第二道语义检查**，按第 4 条失败关闭处理。
- **验收口径**：
  1. 幂等：`digest(canonical(x)) == digest(canonical(canonical(x)))`（同一 SQL 两次规范化稳定）。
  2. 等价族：至少 6 组人工构造的等价写法（别名互换、谓词顺序、`IN` 与 `OR` 等值集合、
     多余括号、`WHERE 1=1` 拼接）得到**同一** digest；至少 4 组**语义不同**的写法得到不同 digest。
  3. 不回归：`tests/test_sql_module.py`、`tests/test_sql_scope_variants.py`、
     `tests/test_metric_semantics.py` 全绿，且待执行 SQL 文本逐字节不变（对固定题集断言）。
  4. 失败关闭：规范化抛错时**不产生** digest（记为 `canonicalization_failed`），不猜测、不降级成原文摘要。
- **风险与不做什么**：不把"规范化后等价"当作执行等价（有 `LIMIT`/`OFFSET`/类型转换的边角），
  因此缓存键必须同时含参数与 Catalog 版本；不做跨方言转写（本产品只跑 PostgreSQL）。

### P0-2 查询指纹缓存

- **落点**：新增 `datamind/sql_cache.py`；在 [sql_engine.py](../datamind/sql_engine.py) `ask()` 内
  **Guard 通过之后、`_execute` 之前**接入。
  **并发约束（2026-11-23 实测）**：该文件当前有**并发写入者的未提交改动**
  （`_call_model` 与 `ask` 附近），因此这条接线要等该文件收敛后再做，
  或把接线压成**单点最小 patch**（一行调用 + 一个开关读）以便随时重放；
  新增模块本身不受影响，可以先写、先测。
- **改动**：键 = `(source_id, catalog_version, canonical_digest, params_hash)`；
  值 = 结果行 + 列名 + 行数 + 首次耗时 + 写入时间 + `catalog_version`。
  命中时返回值里显式带 `cache` 字段（`hit`、`key_digest`、`catalog_version`、`age_ms`），
  并把它作为一条 Evidence 关联到本次 run（**命中缓存也是可解释的事实，不是"答案一样"**）。
  默认有 TTL；开关默认遵循"未显式开启不启用"，与环境变量一起记录在 [性能](PERFORMANCE.md) 的测量口径里。
- **验收口径**：
  1. 同一题连续两次：第二次 `cache.hit == true`，且 `rows`/`columns` 与第一次逐值相等。
  2. 版本栅栏：`catalog_version` 变化后**必然不命中**（用重建快照的测试桩验证）。
  3. 参数参与键：同一规范化 SQL、不同参数不得互相命中（参数化后仍不同）。
  4. 顺序：被 Guard 拒绝的 SQL **不产生**缓存读写（先 guard 后缓存，用调用顺序断言）。
  5. 关闭开关后行为与未实现缓存时**逐字节一致**（回归守门）。
  6. **不劣化**：三表 JOIN @10 万行 p95 不高于当前基线（[路线图](ROADMAP.md) §0）。
- **风险与不做什么**：不缓存"未命中即猜结果"；不做跨源共享缓存（`source_id` 是键的一部分）；
  不在只读连接之外引入新的写路径——缓存是进程内结构，**不落库**（避免第二个一致性面）。

### P0-3 列级血缘

- **落点**：新增 `datamind/lineage.py`；对外经**只读分析入口**暴露。
  现状更正（2026-11-23 核对 [api.py](../datamind/api.py)）：现有 `POST /v1/diagnostics/sql`
  是一条**固定自检**（内置 SQL 走一遍浏览器→Agent→Guard→只读库），并不接收任意 SQL，
  因此接线有两条路——(a) 只给它那条固定 SQL 附血缘（改动最小、价值也最小），
  (b) 新增 `POST /v1/sql/analyze`：接收 SQL，依次跑 Guard → 规范化 → 血缘并返回分析，
  **不执行查询**。**默认取 (b)**：它同时是 P0-1 与 P0-3 的唯一用户可见出口，
  且天然满足"只读"边界（不建连接、不查数据）。
- **改动**：用 `sqlglot.lineage.lineage()` 对 Guard 后的 SQL 求每个顶层输出列的来源
  （基表列 / CTE 中间列 / 聚合 / 常量 / 未知），产出
  `{output: [{table, column, kind, confidence}]}`；与 `catalog.relations` 对照，
  **对不上的一律标 `unknown` 并保留原始 resolver 结果**，不做推断补全。
  调用形状（29.0.1 实测）：`lineage(<输出列名>, sql, schema=..., dialect="postgres")`——
  必须用**投影后的输出列名**，传 `o.amount` 这类表限定名会抛
  `SqlglotError: Cannot find column`；随后**递归走 `node.downstream`**：
  叶子节点的 `expression` 是 `Table` 时得到基表，是常量/表达式时记 `unknown`。
  CTE 聚合在 29.0.1 下可被递归解开（实测 `total → t.total → SUM(o.amount) → o.amount → orders AS o`），
  因此 **SQLLineage 只作备选**。
- **验收口径**：
  1. 三个确定性形状（单表投影、两表 JOIN、CTE 聚合）的边集合与人工标注完全一致。
  2. `SELECT *` 与派生表：明确返回 `unknown`（Guard 本就拒绝 `SELECT *`，此处是诊断路径的兜底）。
  3. 血缘边与 `catalog.relations` 的**已批准边**不矛盾；矛盾时输出 `LINEAGE_CONTRADICTS_CATALOG`
     并只记录，不修改任何既有数据。
  4. 不新增依赖即可跑（sqlglot 已在 [requirements.lock](../requirements.lock) 中固定为 29.0.1）；
     若最终必须用 SQLLineage（备选），需单独记录新增依赖与其许可证复核。
- **风险与不做什么**：血缘是**静态推导**，不等于运行时数据流；输出不得写成"字段变更必然影响该列"，
  只写"该 SQL 的该输出列在静态上来自这些列"。

### P1-4 Guard 规则注册表

- **落点**：`datamind/sql_guard.py` 增加 `SQL_GUARD_RULES` 模块级注册表；
  新增 `tests/test_sql_guard_rules.py`。
- **改动**：每条规则一个稳定 ID（如 `SQL_GUARD.SELECT_STAR`）、中文解释、可操作提示、严重级；
  `PolicyError` 携带 `rule_id`；API 错误载荷同时给 `reason`（现状不变）与 `rule`（新增），
  前端可据此给"怎么改才对"的提示。**不改变既有 reason 字符串**（有回归钉住）。
- **验收口径**：
  1. 注册表与代码里实际抛出的 reason 集合**双向相等**（新增规则未登记即测试失败）。
     当前事实基线：`sql_guard.py` 里共有 **21 个**不同 reason（[§6](#6-可行性验证记录)），
     因此该项至少要覆盖 21 条规则。
  2. **每条规则**至少一个反例（必须被拒且 `rule_id` 正确）与一个正例（必须放行），
     即 ≥42 个判据；正例必须来自**合法 SQL 集合**而不是"另一个反例的补集"。
  3. 变异检验：删掉注册表里任一条规则，对应测试变红（证明扫描非空转）。
  4. 既有 `tests/test_sql_scope_variants.py` 的 reason 断言全绿。
- **风险与不做什么**：注册表是**解释层**，不是新的判定层；判定逻辑仍只有一处（避免两套真相）。

### P1-5 策略集中化与越权反例集

- **落点**：新增 `datamind/policy.py`；[sql_guard.py](../datamind/sql_guard.py) 的敏感度判定改为调用它。
- **改动**：把"哪张表的哪一列、在何种用法下可读"集中为一个纯函数
  `decide(column_meta, usage, source_id) -> allow|deny(reason)`，输入来自 Catalog 的
  `sensitivity`/`semantic_role`/`unit` 与调用来源；现有 `RESTRICTED_COLUMN` 行为必须**逐例保持**。
- **验收口径**：新增反例集 ≥8 条（跨源列引用、CTE 同名遮蔽、派生表掩蔽、聚合包裹受限列、
  别名重命名、大小写与引号变体、`USING` 连接、嵌套子查询），全部必须被拒；
  同时 ≥6 条合法 SQL 必须放行。**既有 R01 反例（`public.customers` 与 CTE 同名）必须仍在拒绝侧。**
- **风险与不做什么**：不做"行级安全/多租户数据隔离"（当前形态是本机演示，先不做半实现的能力）；
  不引入 OPA/Rego 运行时，只借用"策略即代码、可反例检验"的工程纪律。

### P1-6 元数据漂移检测

- **落点**：新增 `scripts/check_catalog_drift.py`、`tests/test_catalog_drift.py`。
- **改动**：对每个 `data_sources` 最新快照与真实库 introspection 比对表/列/类型/可空性，
  输出机器可读报告（新增、删除、类型变化、允许清单外对象）；
  **漂移时 fail-closed**：报告以非零退出码结束，并在问答链路里让 Guard 拒绝该源的执行
  （理由码 `CATALOG_DRIFT`），而不是继续用陈旧白名单当边界。
- **验收口径**：1) 无漂移时退出码 0；2) 故意加列 → 检出并给出对象名；
  3) 故意改类型 → 检出；4) 允许清单外的表出现 → 检出且**不**自动纳入；
  5) 真实库不可达时 fail-closed（非零退出），不得报"无漂移"。
- **风险与不做什么**：不做自动重建快照（白名单变更必须走人工评审，与既有 Catalog 流程一致）；
  不写真实库（脚本只读）。

### P1-7（可选）索引假设检验

- **前置**：本机 PostgreSQL 能 `CREATE EXTENSION hypopg`；**装不上就不做**，
  不引入替代服务、不伪造"建议索引"结论。
- **落点**：新增 `datamind/index_advisor.py`；在诊断面（`/v1/diagnostics/sql`）以**独立字段**返回。
- **改动**：对一个已通过 Guard 的 SQL，在**只读会话**里 `hypopg_create_index(...)` 若干候选索引，
  对比 `EXPLAIN (FORMAT JSON)` 的代价估算，输出
  `{candidate_index, reason, cost_before, cost_after, source: "hypothetical"}`。
  **`hypopg_reset()` 必须放在 `finally`**；假设索引不落盘、不改变真实库。
- **验收口径**：
  1. 扩展缺失时返回明确的"能力不可用"码，**不返回任何建议**（诚实降级）。
  2. 同一 SQL 连续两次调用不残留假设索引（用 `hypopg_list_indexes()` 断言集合为空）。
  3. 建议必须带 `source: hypothetical` 与"代价估算不等于实测加速"的说明字段。
  4. 该能力失败**不影响**主执行路径（主查询结果与未启用时逐值一致）。
- **风险与不做什么**：不做自动建索引（那是写操作）；不把估算说成实测；
  不引入 `pg_hint_plan`（本质是把计划钉死，与本项目"保守、可解释"的取向相反）。

### P2-7 数据契约、期望与结果级断言

- **落点**：新增迁移 `db/migrations/022_data_contracts.sql`（必须遵守
  [migrate.py](../db/migrate.py) 的"每次启动重放、单事务、必须自身幂等"约束）、
  新增 `datamind/contracts.py`。
- **改动**：`data_contracts`（契约：source/table/column、期望 JSON、版本、状态、owner）
  与 `contract_checks`（检查结果：run 时间、通过/失败、观测值、样本行数）。
  期望只做四类可判定项：非空率阈值、唯一性、枚举域（读 `enum_map`）、范围
  （复用 [binding.py](../datamind/binding.py) 的 `inclusive_range_status` 与单位换算）。
  **契约是声明，不是权限**：检查失败只产生 finding。
  **两层落点**：(a) 表级——离线对有界样本跑期望；(b) 结果级——对**本次查询返回的 100 行以内结果**
  跑同一套期望中的列级子集，失败信息直接附在答案旁。
  两层共用同一个期望引擎（不写两套判定）；pandera 只作为(b)的**参考实现**——
  若最终引入它（MIT），必须保留"失败原因可渲染为中文"的映射，否则自己实现同类检查。
- **验收口径**：1) 对演示库三张表跑出 pass/fail，且**失败项可复现**（固定数据 + 固定期望）；
  2) 期望本身非法（阈值越界、列不存在）时**拒绝登记**而不是静默通过；
  3) 重复登记同一契约幂等；4) 在**隔离回归**里跑（不污染原库）；
  5) 迁移在既有库与新库上都幂等（连跑两次无变化）。
- **风险与不做什么**：不引入 Great Expectations / Soda 运行时（依赖面大、且会带来第二套配置与报告格式）；
  不做"自动生成期望"（那会把数据现状当成规范）；不做行级/全量扫描（只做有界采样并在结果里写明样本量）。

### P2-8 契约结果进入证据面

- **落点**：run 结果的 `quality_findings`（或等价字段）；[agent.py](../datamind/agent.py) 的证据写入路径。
- **改动**：把本次查询涉及表的契约检查结果**附加**到运行结果与证据图上，
  用既有 `verified_by` 语义之外的独立边类型或独立字段承载（不得复用 `verified_by` 造成语义混淆）；
  前端在答案旁显示"数据健康：N 项通过 / M 项未通过"，**未通过不等于答案错误**。
- **验收口径**：1) 有契约时结果带检查摘要与检查时间；2) 无契约时**不出现**该字段（不伪造"全通过"）；
  3) 契约失败不改变 `status`、不阻断回答；4) 证据图读回后能追到具体契约与检查行。
- **风险与不做什么**：不做"数据质量分"这类合成指标；不把检查结果写进权威裁决路径。

### P3-9 影响面分析

- **落点**：新增 `datamind/impact.py`；与 [wiki_projection.py](../datamind/wiki_projection.py) 的
  "待重新核验"状态对接（[路线图](ROADMAP.md) M2 第 3 项）。
- **改动**：输入一次 schema 快照 diff（或列级血缘变更），输出受影响对象清单：
  引用该列的 `business_metrics`、`authority_rules`、Wiki 词条与断言、
  以及历史 run 的 SQL（按 P0-3 血缘反查）。输出**只是清单 + 依据**，处置由人决定。
- **验收口径**：1) 对已知变更给出确定性清单（与人工标注一致）；
  2) 清单为空时明确说"未发现受影响对象"，**不说"无影响"**；
  3) 血缘为 `unknown` 的对象必须出现在"无法判定"分组里，不得漏报；
  4) 幂等：同一 diff 重复分析结果一致。
- **风险与不做什么**：不做自动重核、不自动改词条状态（[路线图](ROADMAP.md) §6 明确不做自动权威判定）；
  不部署 Marquez/Kafka——只借鉴其"job/run/dataset + facets"的数据模型表达方式。

### P3-10 `business_metrics` 语义模型收紧

- **落点**：迁移补 `business_metrics` 的维度/时间粒度/过滤/实体字段；改
  [sql_engine.py](../datamind/sql_engine.py) `_metric_expression_is_structurally_verifiable`
  与 `_semantic_findings`。
- **改动**：把"指标 = 表达式字符串"升级为"指标 = 表达式 + 允许维度 + 时间粒度 + 状态域 + 实体粒度"
  （四要素取自 Cube/MetricFlow 的建模方式，但**不引入其运行时**）。
  校验从"顶层投影是否为批准表达式"扩展为"投影/分组/过滤是否都在批准集合内"。
- **验收口径**：1) 至少 4 类反例被拒：用未批准维度分组、时间粒度粗于批准粒度、
  状态过滤并集不等于批准集合、指标被非批准函数二次加工（既有"乘 0/加常量/挪子查询"反例必须仍被拒）；
  2) 至少 3 类合法变体放行（别名、`ROUND`/`COALESCE` 包装、参数化字面量）；
  3) 现有 `tests/test_metric_semantics.py` 全绿；4) "无法独立校验"的复合指标继续**如实记录**，不升格为通过。
- **风险与不做什么**：不做自动口径推导；`grain` 缺失时**不猜**，按"无法校验"记录（与现有诚实降级一致）。

## 3. 执行顺序与并行建议

```text
P0-1 规范化 ──► P0-2 缓存            （P0-1 是 P0-2 的前置）
P0-3 血缘   ──┬─► P1-6 漂移检测
              └─► P3-9 影响面（依赖血缘与快照 diff）
P1-4 规则表 ──► P1-5 策略集中化      （都改 Guard，串行以免冲突）
P2-7 契约   ──► P2-8 契约进证据面
P3-10 语义模型收紧（独立，可与 P2 并行）
P1-7 索引假设检验（可选，独立；装不上扩展即不做）
```

- P0-1/P0-3 可并行（都是纯新增模块，不改既有判定路径）。
- P1-4 与 P1-5 必须串行（同一文件同一判定面）。
- P2 与 P3 共用"表结构变更 → 重新核验"的语义，建议 P2 先行，P3-9 复用其契约与快照原语。
- P1-7 只在环境允许时做，且必须先有 P1-4 的失败码体系（"能力不可用"也要有稳定码）。

## 4. 度量口径

- 只记录**可复核的读数**：缓存命中后省去的执行耗时（同机同口径）、
  漂移检测发现的真实对象数、契约检查的通过/失败项数与样本量。
- 不写"准确率提升 N%"，不写端到端 P95 承诺（[路线图](ROADMAP.md) §6）。
- 任何新读数写回 [性能](PERFORMANCE.md) 时必须带适用范围与样本量；
  替换基线阈值时同步更新 [路线图](ROADMAP.md) §0。

## 5. 明确不做的（与既有边界一致）

1. 不引入 DataHub / OpenMetadata / Calcite / Marquez / Deequ / Kafka / Elasticsearch 作为运行时；
   它们的能力以"机制化用"的方式落到本项目自有表与自有模块里。
2. 不引入第二套向量链路或图数据库（[路线图](ROADMAP.md) §6）。
3. 不做自动权威判定、自动实体归并、自动冲突裁决（同上）。
4. 不让缓存、血缘、契约中的任何一项改变"答案必须可追溯到证据"的既有纪律；
   三者都只**增加解释**，不充当结论。
5. **许可证红线**：不引入 pglast（GPL-3.0-or-later）、Soda Core（ELv2）、
   MAC-SQL（无许可证）、WrenAI（预置 AGPL-3.0 文件）的任何代码；
   只使用 [仓库调研](GOVERNANCE_REPO_SURVEY.md) §3 判定为宽松许可的方案。
6. 不引入 OPA/Rego sidecar：策略判定保持 Python 单一实现（P1-5），
   只借其"策略必须能被反例检验"的纪律。
7. 不引入 `pg_hint_plan` 一类把执行计划钉死的机制（与"保守、可解释"取向相反）。

## 6. 可行性验证记录

本节记录"计划里被当成事实的前提"是怎么被核对的，避免把设想写成结论。
全部在仓库自带的 `.venv` 上执行，未改动任何源码与数据。

| 前提 | 核对方式 | 结果（2026-11-23） |
| --- | --- | --- |
| sqlglot 版本与 `optimizer`/`lineage` 可用 | `.venv/bin/python` 导入并打印版本 | `sqlglot 29.0.1`，与 [requirements.lock](../requirements.lock) 一致 |
| `optimize()` 的默认规则是否会做激进改写 | `inspect.signature(sqlglot.optimizer.optimize)` 打印规则表 | 默认含 `optimize_joins`/`eliminate_joins`/`merge_subqueries`/`eliminate_subqueries` → 因此 P0-1 改用**收窄子集** |
| 规范化能否区分"写法不同"与"语义不同" | 对两组等价写法与一组不同常量写法跑 `qualify → normalize → canonicalize → simplify` | 等价组产出**逐字符相同**的规范化 SQL；不同常量组不同；对规范化结果再跑一次结果不变（幂等） |
| 规范化遇到歧义列会怎样 | 构造 `ON customer_id = o.customer_id`（两表同名） | `qualify()` 抛 `OptimizeError: Column 'customer_id' could not be resolved` → P0-1 第 4 条"失败关闭"成立 |
| 列级血缘能否穿透 CTE 聚合 | 对 `WITH t AS (SELECT SUM(...) ...) SELECT ...` 递归走 `downstream` | 可穿透：`total → t.total → SUM(o.amount) → o.amount → orders AS o` → SQLLineage 仅作备选 |
| 血缘的调用形状 | 分别用 `amount` 与 `o.amount` 调用 | 必须传**投影输出列名**；表限定名抛 `SqlglotError: Cannot find column` |
| Guard 规则集合是有限可枚举的 | 提取 `datamind/sql_guard.py` 里全部 `PolicyError("<REASON>")` 字面量并去重（`grep` + `sort -u`） | **21** 个不同 reason → P1-4 的规模与判据数可预先声明 |

**本节未验证的**：缓存命中对实际耗时的收益（需在 P0-2 落地后按同机同口径测量）、
HypoPG 在本机 PostgreSQL 容器中的可用性（P1-7 的前置条件，未测）、
`pandera` 在 100 行结果集上的实际开销（未测，仅列为参考实现）。

## 7. 立即可动工清单（2026-11-23 核对）

核对方式：`git status --short` 看目标文件是否被并发写入者占用；
`docker ps` 看 PostgreSQL 是否可用；`ls db/migrations` 看编号是否空闲；
直接跑一次 `.venv/bin/python -m unittest tests.test_sql_scope_variants tests.test_sql_module`
验证测试通道（结果：**66 项通过、0.5 秒**）；`.venv` 上实测 sqlglot API（见 [§6](#6-可行性验证记录)）。

**A. 无前置、无新增依赖、可立刻开工（互不冲突）**

> 状态列于 2026-11-24 更新：P0-1 与 P0-3 已落地（见 [§8](#8-本轮落地记录2026-11-24)），
> 下面保留当初的判断依据，便于复核"为什么当时判定它可以立刻动"。

| 任务 | 为什么可以立刻动 | 只需确定的一件事 | 状态 |
| --- | --- | --- | --- |
| P0-1 规范化影子层 | 纯新增 `datamind/sql_canonical.py`；sqlglot 已在锁文件；API 已实测 | `canonical_digest` 是否把 `catalog_version` 纳入摘要（建议：模块只出文本摘要，版本由调用方拼） | ✅ 已落地（31 项测试） |
| P0-3 列级血缘（模块部分） | 纯新增 `datamind/lineage.py`；`lineage()` 调用形状与 CTE 穿透已实测 | 输出契约字段名（建议 `{output, table, column, kind, confidence}`） | ✅ 已落地（21 项测试 + 确定性复跑） |
| P1-4 Guard 规则注册表 | `sql_guard.py` 当前**干净**（无并发改动）；21 条 reason 已枚举 | 新错误字段名（建议 `rule`，`reason` 保持不变） | 未开始 |
| P1-6 元数据漂移检测 | 脚本 + 测试均为新增；PostgreSQL 容器 `datamind-postgres` **健康运行中** | `CATALOG_DRIFT` 是否纳入 P1-4 注册表（建议纳入） | 未开始 |
| P2-7 数据契约与期望 | 迁移编号 **022 空闲**；`datamind/contracts.py` 为新增 | 契约 JSON 的字段名（建议照 `schema_columns` 的 `unit`/`enum_map` 命名） | 未开始（022 仍空闲） |

**B. 有前置，但可在同一批内连续完成**

| 任务 | 前置 | 说明 |
| --- | --- | --- |
| P0-2 查询指纹缓存 | P0-1 的 `canonical_digest` | 模块可先写；**接线**需等 `sql_engine.py` 的并发改动收敛（见 P0-2 落点注释） |
| P1-5 策略集中化 | P1-4 先落地 | 两者改同一判定面，必须串行 |
| P2-8 契约进证据面 | P2-7 先落地 | 复用契约表与检查结果 |
| P3-9 影响面分析 | P0-3 血缘 + 快照 diff | 清单本身只是新增模块，但必须有血缘结果才有意义 |

**C. 现在不要动（有外部前置或决策）**

| 任务 | 卡在哪 |
| --- | --- |
| P1-7 索引假设检验 | 需先确认本机 PostgreSQL 能 `CREATE EXTENSION hypopg`（**未测**）；装不上就不做 |
| P3-10 语义模型收紧 | 改 `business_metrics` 表 + `sql_engine.py` 的 `_semantic_findings`；该文件正被并发写入，且表结构变更需与 M3 的"迁移权威收敛"一起排 |

## 8. 本轮落地记录（2026-11-24）

### 8.1 已交付

| 交付物 | 文件 | 接口/函数 | 判据（全部在本机实跑） |
| --- | --- | --- | --- |
| 规范化影子层 | [sql_canonical.py](../datamind/sql_canonical.py) | `canonicalize_sql(sql, catalog)`、`fingerprint(canonical, catalog_version)`、`single_select_tree(sql)`、`mapping_schema(catalog)` | `test_sql_canonical.py` **31 项** |
| 列级血缘 | [lineage.py](../datamind/lineage.py) | `column_lineage(sql, catalog, schema_catalog=None)` | `test_lineage.py` **21 项** |
| 只读分析入口 | [api.py](../datamind/api.py) | `POST /v1/sql/analyze` | `test_sql_analyze_api.py` **12 项** |

定向回归（仓库自带 `unittest discover -s tests` 跑法，与 `scripts/test_isolated.py` 一致）：
`test_sql*.py` **109 项**、`test_lineage.py` **21 项**、`test_*auth*.py` **55 项**、
`test_route*.py` **10 项**、`test_security*.py` 全绿。

### 8.2 实现期发现的、计划里没有预料到的事实

这些都已写进对应模块的注释与测试，避免下一轮重新踩：

1. **必须开 `canonicalize_table_aliases=True`**：默认（False）下 `orders o` / `orders x` /
   `orders`（无别名）是三个不同摘要，而模型每次生成都会换别名——不开这个开关，
   "同一个问题"永远命不中缓存，P0-2 会直接失效。
2. **投影别名故意保留在摘要里**：它决定响应的 `columns`，是可观察差异；
   规范化掉它会让缓存把 `a` 的结果当 `b` 的答案返回。表别名与投影别名因此**结论相反**，
   计划原文没区分这两者。
3. **sqlglot 29 的两种列错误必须分开**：`Unknown column: x`（列不在 Catalog 里）
   与 `Column 'x' could not be resolved`（多表歧义）是两条消息、两种修法，
   分别映射为 `UNKNOWN_COLUMN` / `UNRESOLVED_COLUMN`；合并会让人无法判断该怎么改。
4. **血缘解析失败是整句粒度**：`lineage()` 先对整句 qualify，一列解析不开会让**同一句所有
   输出列**退化成 unknown。已显式化为 `statement_unresolved` 标志——
   否则下游会把退化结果当成"部分可信"。
5. **血缘来源顺序在进程间不稳定**（受 `PYTHONHASHSEED` 影响）：实测同一 SQL 两次分析
   得到过不同顺序。已改为按 `(kind, table, column)` 排序；并用 3 个不同哈希种子的独立进程
   复跑确认输出逐字段一致。
6. **常量识别要先脱 `Alias` 壳**：投影在树上是 `'x' AS tag`，不脱壳会把字面量误判成"未知"。
   `NULL` 同 `Literal` 处理。
7. **矛盾的 `contradictions` 字段需要两个 Catalog 才有意义**：解析与核对同源时它结构上恒为空
   （这是如实为空，不是没检查）。因此入口留了 `schema_catalog` 参数，
   供 P1-6 漂移场景把"旧快照解析、当前 Catalog 核对"表达出来；测试用旧快照替身钉住。
8. **测试目录不是 Python 包**（无 `tests/__init__.py`），仓库规范跑法是
   `unittest.defaultTestLoader.discover(tests/)`，模块以**顶层名**导入：
   新测试必须写 `import auth_fixtures`，写 `from . import auth_fixtures` 在规范跑法下会
   直接 ImportError（本轮先踩后修，已按规范改正并在 discover 下复跑通过）。

### 8.3 本轮**没有**做（如实列出）

1. **未跑 `scripts/test_isolated.py` 全量隔离回归**：本机有并发写入者（`sql_engine.py`
   等文件正在被改，前端与文档也在动），全量跑会克隆/重建元数据库并覆写
   `reports/latest_regression.json`，可能与对方的运行互相干扰。因此本轮只发布
   **定向**读数，不宣称新的全量分母；M0 的"基线可复核"仍是全量回归的前置。
2. **未改 `PROGRESS.md`**：该文件当前有其他写入者的未提交改动，本轮不与其争用；
   本轮记录留在本文件 §8。
3. **未接线到问答主链路**：P0-2 缓存的接线点在 `sql_engine.py::ask()`，
   该文件正被并发修改（计划 P0-2 落点注释已记录该约束）；
   本轮的规范化与血缘只经只读分析入口对外暴露。
4. **未做前端入口**：`POST /v1/sql/analyze` 目前只有接口与测试，没有页面；
   按计划它属于 P0（机制层），前端接入不在本轮范围。
