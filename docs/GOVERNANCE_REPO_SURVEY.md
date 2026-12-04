# 仓库调研：查询优化与数据治理（面向本项目的化用筛选）

> **验证口径**：下表条目在 **2026-11-23** 通过 `api.github.com/repos/<owner>/<repo>`、
> `img.shields.io/github/{stars,license,last-commit}/...` 或 PyPI 元数据直读。
> 标 **⚠️未复核** 的只来自二手聚合页或官方 README，**未逐条验证**，引用前必须补验。
> 括注 **(一手)** 表示由本仓库的一次调研子代理读取原始 `LICENSE`/PyPI 元数据文本后回报，
> 未在本文件复核；按"最保守"处置。
>
> **筛选标准**（与本项目形态绑定）：
> 1. 优先 Python 可 `pip` 安装、或有可直接照搬的数据模型/工程纪律；
> 2. 许可证必须允许在本项目内嵌使用（排除 AGPL/ELV2/无许可证类）；
> 3. **能"机制化用"才考虑**；只能整体部署的重型平台默认不引入
>    （与 [路线图](ROADMAP.md) §6"不新增基础设施"一致）；
> 4. 与本项目目标（中文问数、只读 SQL、可解释与可复核）相关性优先于通用先进性。
>
> 落地方式见 [可化用计划](QUERY_GOVERNANCE_PLAN.md)。

## 1. A 组：查询生成与查询优化

| 仓库 | 语言 | 许可证 | 规模（2026-11-23） | 活跃度 | 本项目的可化用面 | 成本 | 主要风险 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [tobymao/sqlglot](https://github.com/tobymao/sqlglot) | Python | MIT | 9,810★ | 当日有推送 | **本项目已在用**（[requirements.lock](../requirements.lock) 固定 29.0.1）。增量化用：`optimizer` 的 qualify/normalize/simplify 做规范化指纹与恒真条件告警；`lineage` 做列级血缘；`MappingSchema` 做 schema 绑定 | 低 | 规范化等价 ≠ 执行等价，只能做指纹与告警，不能回写执行语句；PG 专有语法偶有缺口，需保留"解析失败即拒绝"的兜底 |
| [HypoPG/hypopg](https://github.com/HypoPG/hypopg) | C（PG 扩展） | PostgreSQL License **(一手；shields 未识别)** | 1.8k★ | 2026-11 有推送 | **假设索引**：不落盘即可回答"加这个索引代价降多少"，是"这条查询为什么慢"的直接解释材料 | 低 | 需 `CREATE EXTENSION` 权限；必须在 `finally` 里 `hypopg_reset()`，否则污染会话；统计信息不如真实索引 |
| [datafusion-python](https://github.com/apache/datafusion-python) | Python（Rust 内核） | Apache-2.0 | 612★（子代理读数） | 2026-11 有推送 | 在进程内拿到**可读的计划树**（`optimized_logical_plan()` / `explain()`），可做"离线试算式"执行解释，不触碰生产库 | 中 | 不是 PostgreSQL，方言需转译；只适合样本数据上的解释，不能替代执行 |
| [apache/calcite](https://github.com/apache/calcite) | Java | Apache-2.0 | 5,217★ | 当日有推送 | 借其**连接重排/代价模型**思想（本项目已有 `JoinEdge.cost` 与 `_join_plan`） | 中（只借思想为低） | JVM 依赖、与 Python 栈割裂；且它优化不了 PG 自己的 planner |
| [ossc-db/pg_hint_plan](https://github.com/ossc-db/pg_hint_plan) | C（PG 扩展） | BSD-3-Clause **(一手；shields 未识别)** | 929★ | 2026-10 有推送 | 受控演示"同一 SQL 换连接策略代价差多少" | 中 | hint 是反模式（把计划钉死，schema 变化后可能劣化）；需改 `shared_preload_libraries` |
| [sqlfluff](https://github.com/sqlfluff/sqlfluff) | Python | MIT | 10,035★ | 前一日有推送 | 借其**规则 ID + 文档 + 反例**的工程化：把本项目 Guard 的拒绝原因升级为可回归的规则注册表 | 低 | 它是风格 linter，规则语义与安全规则不同，只借工程形态 |
| [andialbrecht/sqlparse](https://github.com/andialbrecht/sqlparse) | Python | BSD-3-Clause | 4,023★ | 2026-11 有推送 | 廉价的语句切分与美化展示（多语句检测的辅助） | 极低 | `get_type()` 靠首关键词判断，可被注释/CTE 绕过，**绝不能作为唯一护栏** |
| [cube-js/cube](https://github.com/cube-js/cube) | Rust | 一手 `LICENSE` 为**双许可 (i) Apache-2.0 (ii) MIT，默认全仓 Apache-2.0**（GitHub API 报 NOASSERTION） | 21,283★ | 当日有推送 | 借其"指标 + 维度 + 时间粒度 + 实体"的语义层建模；需要时可用 `/cubejs-api/v1/meta` 当**指标口径服务**（只读） | 低（只借建模）/ 中（起服务） | 起服务需额外进程与语义模型同步成本；GitHub 元数据不可识别，入库前仍应复核 |
| [dbt-labs/metricflow](https://github.com/dbt-labs/metricflow) | Python | Apache-2.0 | 1,892★ | 2026-11 有推送 | 指标四要素与"时间/实体粒度"的显式化 | 低（只借建模） | 强绑定 dbt 项目结构；本项目不引入 dbt 运行时 |
| [XGenerationLab/XiYan-SQL](https://github.com/XGenerationLab/XiYan-SQL) | Python | Apache-2.0 | 1,017★ | 2026-05 后未见更新 | 多生成器 + 候选重组的**自一致投票**思路，可借鉴为"多候选 SQL 取证" | 中 | 研究风格代码、需模型服务；榜单分数不能迁移为本仓库验收（[路线图](ROADMAP.md) §6） |
| [DB-GPT](https://github.com/eosphoros-ai/DB-GPT) | Python | MIT | 20,327★（子代理读数） | 当日有推送 | 中文 Text2SQL 参考实现；其 `DB-GPT-Hub` 的微调/评测流水线可作思路来源 | 高 | 平台型框架（自带 Web/Agent/向量/调度），整体引入与本项目架构重复 |
| [vanna-ai/vanna](https://github.com/vanna-ai/vanna) | Python | MIT | 23,787★（PyPI/子代理读数） | **疑似已停更**：shields 最近提交为 2 月（子代理报告 `archived: true`，最后推送 2026-02-02） | **反面教材**：RAG 式 question→SQL 记忆，恰好说明"没有 Guard 与证据链的生成式问数"的风险面 | — | 已停更；子代理报告其存在 SQL 注入与生成代码执行类安全问题（**本文件未逐条复核**）。**不作为依赖引入** |
| [ShayanTalaei/CHESS](https://github.com/ShayanTalaei/CHESS) | Python | Apache-2.0 | 289★（子代理读数） | 2025-05 后停更 | schema 剪枝 → 证据检索 → 候选生成 → 单元测试选择四段流水线的**架构蓝图** | 低（只读代码） | 研究代码、停更 |
| [defog-ai/sqlcoder](https://github.com/defog-ai/sqlcoder) | Notebook | Apache-2.0 | 4,045★（子代理读数） | 2024-05 后休眠 | "专用小模型 vs 通用大模型"的选型历史基线 | 中 | 中文能力弱、已被后续模型超越 |
| [wbbeyourself/MAC-SQL](https://github.com/wbbeyourself/MAC-SQL) | Python | ⛔ **无许可证**（默认保留全部权利） | 352★（子代理读数） | 2025-02 后停更 | 其 Refiner（错误修复）分工值得读 | 法律上不可用 | **不得复制代码**；仅可读论文与公开描述 |
| PostgreSQL 侧（`pg_stat_statements` / `EXPLAIN (FORMAT JSON)` / `auto_explain`） | SQL/C | 随 PostgreSQL | — | — | 真实执行计划与慢查询读数：P0-2 缓存与 P1-6 漂移检测的**测量手段** | 低 | 属部署配置，需与 M3 的边界一起考虑 |
| [bm25s](https://github.com/seanmacavaney/bm25s) | Python | 未复核 | 未复核 | 未复核 | 与 M1"检索候选剪枝/倒排索引"直接相关（词法打分 @5000 切片 p50 470.407 ms 是已知瓶颈） | 低 | 属检索侧优化，**不在本计划范围**，单列以免与 M1 抢口径 |

## 2. B 组：数据治理

| 仓库 | 语言 | 许可证 | 规模（2026-11-23） | 活跃度 | 本项目的可化用面 | 成本 | 主要风险 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [datahub-project/datahub](https://github.com/datahub-project/datahub) | Python | Apache-2.0 | 13,016★ | 当日有推送 | 元数据模型（dataset/schema/ownership/tag/glossary/assertion）与"血缘 + 影响面"的表达方式 | 低（只借模型） | 平台本体是 Kafka + Elasticsearch + 图存储的重型栈，不引入 |
| [open-metadata/OpenMetadata](https://github.com/open-metadata/OpenMetadata) | TypeScript | Apache-2.0 | 16k★（shields 取整；子代理 API 读数 15,845★） | 当日有推送 | 同上；其**业务术语表 + PII 分类 + 数据契约 + Profiler 断言**是 P2-7 契约表设计的主要参照 | 低（只借模型） | 服务化部署成本高（PG + ES/OpenSearch）；issue 面较大 |
| [reata/sqllineage](https://github.com/reata/sqllineage) | Python | MIT | 1,688★ | 前一日有推送 | 列级血缘的**备选实现**（sqlglot `lineage` 覆盖不足时） | 低 | 引入第二套解析器（sqlfluff/sqlparse）会增加"两套解析真相"的风险；只做静态血缘 |
| [OpenLineage/OpenLineage](https://github.com/OpenLineage/OpenLineage) | Java（Python 客户端可 pip） | Apache-2.0 | 2,778★ | 当日有推送 | 只借 **job/run/dataset + facets**（含列级血缘 facet）的结构化事件模型，用于 P0-3/P3-9 的落库形状 | 低（只借结构） | 规范本体是 Java 生态；本项目不部署其 collector |
| [MarquezProject/marquez](https://github.com/MarquezProject/marquez) | Java | Apache-2.0 | 2,310★（子代理读数） | 2026-11 有推送 | 血缘服务的参考实现（版本化 dataset、run 状态机） | 高（若部署） | 需要服务 + 数据库；本项目已有 `evidence_graph` 与 run 表，重复建设 |
| [unionai-oss/pandera](https://github.com/unionai-oss/pandera) | Python | MIT | 4.5k★ | 2026-11 有推送 | **最轻的结果级断言**：列/类型/可空/范围/唯一性，失败时给出 `failure_cases`，天然可渲染为可解释原因 | 极低 | 结果集大时有内存开销（配合既有 100 行上限即可）；只用其结果校验形态，不强制引入 |
| [fivetran/great_expectations](https://github.com/fivetran/great_expectations) | Python | Apache-2.0 | 12k★ | 2026-11 有推送 | 期望（expectation）分类与"检查即声明"形态；非阻断报告的思路 | 中 | 依赖与配置面大；1.x 起 API 变动大，会把报告格式变成第二套真相。**原 `great-expectations` 组织已重定向到 `fivetran`** |
| [datacontract/datacontract-cli](https://github.com/datacontract/datacontract-cli) | Python（仓库语言统计失真） | MIT | 1.1k★ | 当日有推送 | 数据契约的**版本化声明 YAML + lint/test/export** 形态；`export sql --dialect postgres` 可生成只读视图/DDL | 低 | 其契约格式面向数据产品交付，本项目只需其中四类可判定期望的子集 |
| [open-policy-agent/opa](https://github.com/open-policy-agent/opa) | Go | Apache-2.0 | 12,508★（子代理读数） | 当日有推送 | "策略即代码 + 反例检验"的工程纪律（Rego 的声明式策略与 `opa test`） | 中（sidecar）/ 低（只借纪律） | 为一个本机演示引入 Go sidecar 属过度设计；策略判定仍应留在 Python 单一实现 |
| [awslabs/deequ](https://github.com/awslabs/deequ) | Scala | Apache-2.0 | ~3.7k★（聚合页读数） | 2026-10 有更新 | 数据质量指标（完整性/唯一性/分布）的定义清单 | 高 | Spark/Scala 运行时，与 Python 栈不符 |
| [sodadata/soda-core](https://github.com/sodadata/soda-core) | Python | ⛔ **Elastic License 2.0 (ELv2)**（一手读取；shields 报"无法识别"） | 2,464★（子代理读数） | 2026-11 有推送 | SodaCL 的声明式检查写法 | 技术上低 | **ELv2 明文禁止"作为托管/管理服务提供给第三方"**，与本产品形态冲突。**默认不引入** |
| [sqlfluff](https://github.com/sqlfluff/sqlfluff) | Python | MIT | 10,035★ | 前一日有推送 | 同 A 组：规则注册表与反例工程化，用于治理侧"策略可解释" | 低 | 见 A 组 |

### 2.1 补充候选（已核验，但本项目不优先）

| 仓库 | 语言 | 许可证 | 规模 | 结论 |
| --- | --- | --- | --- | --- |
| [SQLMesh/sqlmesh](https://github.com/SQLMesh/sqlmesh) | Python | Apache-2.0 | 3,360★（子代理读数） | 内建列级血缘（基于 sqlglot），但它是转换框架；同能力用 sqlglot 更轻 |
| [malloydata/malloy](https://github.com/malloydata/malloy) | TypeScript | MIT | 2,627★（子代理读数） | "分析意图写成可读代码"的中间表示很契合可解释性，但需引入 Node 运行时 |
| [elementary-data/elementary](https://github.com/elementary-data/elementary) | Python | Apache-2.0 | 2,435★（子代理读数） | 无 dbt 则无 Elementary |
| [z3z1ma/dbt-osmosis](https://github.com/z3z1ma/dbt-osmosis) | Python | Apache-2.0 | 641★（子代理读数） | "把真实列同步进声明文件"的机制值得借鉴为中文列描述流水线；绑定 dbt |
| [Canner/WrenAI](https://github.com/Canner/WrenAI) | Python | ⚠️ 当前目录 Apache-2.0，但**仓库根预置 `LICENSE-AGPL-3.0`**（一手） | 18,373★（子代理读数） | 与本项目是竞品且许可证会演化，**不深绑** |
| [amundsen-io/amundsen](https://github.com/amundsen-io/amundsen) | Python | Apache-2.0 | 4,781★（子代理读数） | **已归档**（子代理报告 0 open issues），不选 |
| [dataease/dataease](https://github.com/dataease/dataease) | Java | ⚠️ NOASSERTION（疑 GPL，**待法务确认**） | 24,729★（子代理读数） | 中文 BI 标杆，属"看数据"层；仅作展示层/对标 |
| [apache/atlas](https://github.com/apache/atlas) | Java | Apache-2.0 | 2,163★（子代理读数） | 面向 Hadoop 世界（HBase + Solr + Kafka），对本场景过重 |

## 3. 许可证与合规结论

1. **可直接内嵌（宽松许可）**：sqlglot（MIT）、sqlfluff（MIT）、sqlparse（BSD-3）、
   SQLLineage（MIT）、pandera（MIT）、datacontract-cli（MIT）、
   DataHub / OpenMetadata / OpenLineage / Marquez / Calcite / Deequ / MetricFlow /
   Great Expectations / XiYan-SQL / DB-GPT（Apache-2.0）、
   HypoPG（PostgreSQL License）、pg_hint_plan（BSD-3）。
2. **许可证陷阱（本文件按最保守处置）**：
   - **pglast**：技术上是最接近"真正的 PostgreSQL 解析器"的方案，
     但 shields 无法识别其许可，一手读取的 PyPI 元数据为 **GPL-3.0-or-later**。
     **不引入到产品代码**；本项目已有的 sqlglot 是 MIT 的正确替代。
   - **Soda Core**：**ELv2**，禁止"作为托管/管理服务提供给第三方"。**不引入**；
     其能力用本项目自有期望引擎 + pandera 形态覆盖。
   - **MAC-SQL**：**无许可证**（默认保留全部权利）。**不复制任何代码**。
   - **WrenAI**：当前目录宽松，但仓库根预置 AGPL-3.0 文件，属"许可证会演化"的红旗。
   - **dataease**：GitHub 无法识别，疑 GPL，未确认前不引入、不复制。
   - **Cube**：GitHub 报 NOASSERTION，但一手 `LICENSE` 为双许可 (i) Apache-2.0 (ii) MIT。
     风险等级从"陷阱"降为"元数据噪声"，但入库前仍应复核一次。
3. **默认排除**：AGPL/SSPL/ELv2 类与"无许可证"项目——本仓库是自有产品口径，
   不引入会污染分发条件的依赖。
4. **待复核清单**：MetricFlow 许可证随版本的变更点、asking 继任项目（`asksql`）的一手核验、
   Vanna 的安全问题条目、PostgreSQL 扩展在本机演示形态下的部署条件、bm25s 的许可。

## 4. 明确不引入的（含原因）

| 方案 | 不引入的原因 |
| --- | --- |
| DataHub / OpenMetadata 平台本体 | Kafka + Elasticsearch + 图存储的重型栈；[路线图](ROADMAP.md) §6 明确不新增基础设施 |
| Apache Calcite 作为服务 | JVM 依赖面与 Python 栈割裂；其价值可以按思想落在 `Catalog.join_edges` + PostgreSQL 统计上 |
| Marquez / OpenLineage collector | 本项目已有 `runs`/`evidence_graph`/`wiki_*` 的表形状；重复建设带来第二套真相 |
| Great Expectations / Soda / Deequ 运行时 | 依赖面大、报告格式与本项目"证据即答案"的纪律冲突；只借期望分类与非阻断报告形态 |
| dbt / MetricFlow 运行时 | 会改变本项目的 Catalog 与迁移权威（[路线图](ROADMAP.md) M3 第 5 项正在收口单一权威） |
| Vanna / DB-GPT / WrenAI 作为生成框架 | 会绕开已建成的 Guard、语义校验与证据链纪律；本项目的问题不在"生成不出来" |
| pglast / Soda Core / MAC-SQL | 许可证（GPL-3.0 / ELv2 / 无许可证）不允许在本产品内使用 |
| OPA 作为 sidecar | 本机演示形态下属过度设计；策略判定保持 Python 单一实现，只借"策略可反例检验"的纪律 |

## 5. 推荐短名单（按与本项目的匹配度排序）

1. **sqlglot**（已在依赖内）：规范化指纹 + 列级血缘 + 诊断展示，零新增依赖。
2. **sqlfluff 的规则工程化**（只借形态）：把 Guard 的 `PolicyError.reason` 升级为可回归的规则注册表。
3. **datacontract-cli 的契约形态 + pandera 的结果断言形态**（只借形态）：
   `data_contracts` 版本化声明 + 四类可判定期望 + 非阻断报告。
4. **OpenLineage 的数据模型**（只借结构）：job/run/dataset + facets 表达血缘与影响面，落进既有表。
5. **DataHub / OpenMetadata 的元数据与断言模型**（只借模型）：为 `schema_columns` 的
   `sensitivity`/`unit`/`semantic_role` 补齐"标签 + 断言 + 影响面"三件事的表达方式。

**短名单外、按需加入的两个**：

- **HypoPG**：唯一能轻量回答"这个查询为什么慢、加索引能快多少"的组件，
  只加假设索引不落盘，与只读定位兼容；需扩展权限，故列为可选能力（见计划 P1-7）。
- **datafusion-python**：进程内拿计划树做"离线试算式"解释；只在需要"不碰生产库就能讲计划"时考虑。

## 6. 诚实边界

- 本文件是**相关性调研**，不是性能或质量评测：没有对这些仓库做同口径对比测量，
  星标与活跃度只用于判断"是否仍在维护"，不作优劣结论。
- 未复核项已逐条标注；标注为"未复核/**一手**"的事实不得在后续文档里被转述为本文件已复核。
- 调研结论可能随时间失效（许可证与活跃度都会变），引用前应重新验证并更新本文件日期。
