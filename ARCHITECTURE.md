# DataMind Agent — 架构地图与接手指南（Architecture Map）

> 本文件面向新接手本仓库的工程师，目标是在 **5 分钟内** 厘清：哪些代码是真正在运行的线上主链路、哪些是仅接口/实验模块、哪些是离线评测资产，以及改动前必须知道的隐性约束与暗坑。

---

## 1. 系统全景（1 张图看清边界）

```mermaid
flowchart LR
    FE["Vue 3 SPA (frontend/src -> web/vue)"] --> API["FastAPI 入口 (datamind/api.py + datamind/routers/*, 117 路由)"]

    subgraph Core["核心在线问答链路（前端消费）"]
        API --> AGENT["DataMindAgent (datamind/agent.py)"]
        AGENT --> CONV["意图分析与自然表达 (conversation.py + frame.py + clarification.py)"]
        AGENT --> SQL["只读 NL2SQL (sql_engine.py + sql_guard.py + catalog.py)"]
        AGENT --> RAG["文档混合检索问答 (rag_engine.py + knowledge.py)"]
        AGENT --> IND["工业确定性核验 (industrial*.py)"]
        AGENT --> CS["跨源证据图核验 (cross_source.py + evidence_graph.py + binding.py)"]
    end

    subgraph Gov["在线治理、上传与 Wiki（前端消费）"]
        API --> UPL["通用上传管道 (/v1/uploads -> ingestion/upload_pipeline.py)"]
        API --> FJOB["CAD/测量登记队列 (/v1/files/* -> file_uploads.py + file_jobs.py)"]
        API --> GOV["数据治理 (field_store / fact_reviews / approvals / authority / cad_* )"]
        API --> WIKI["Wiki 知识图谱 (/v1/wiki/* -> wiki*.py)"]
        API --> AUTH["鉴权/会话/模型配置 (auth.py / sessions.py / settings_store.py)"]
    end

    subgraph Exp["仅 API / 未接前端模块（前端 0 调用）"]
        API --> PDF["私有 PDF 管线 (/v1/pdf-snapshots/*, /v1/pdf-knowledge/*)"]
        API --> VCAR["V-CAR 计划执行器 (/v1/plans/execute -> vcar.py)"]
        API --> SQLA["静态 SQL 分析 (/v1/sql/analyze -> sql_canonical.py + lineage.py)"]
    end

    COMMON["公共底座 (datamind/common/: db, errors, history, config)"] -.-> Core
    COMMON -.-> Gov
    COMMON -.-> Exp

    SQL --> PG[("PostgreSQL 16 (datamind_meta + 业务库)")]
    RAG --> PG
    RAG --> QD[("Qdrant 1.12.4")]
    Gov --> PG
    WIKI --> PG
```

---

## 2. 代码库三区划分（不要把离线/孤岛模块当核心主链路）

### 区 A：线上主产品链路（前端真实使用）

| 能力域 | 核心后端模块 | API 前缀 | 后台 Worker |
| --- | --- | --- | --- |
| **共享底座与路由层** | `datamind/common/{db,errors,history,config}.py`（含 `db_connection`/`db_cursor` 连接生命周期管理）, `datamind/routers/*` | `api.py` 装配 6 个域路由 + `auth_surface.py` | — |
| **问数与问答编排** | `datamind/agent.py`（对称阶段与 5 路执行方法）, `conversation.py`, `conversation_verify.py`, `frame.py`, `clarification.py` | `/v1/chat`, `/v1/chat/stream` | — |
| **结构化 NL2SQL** | `datamind/sql_engine.py`, `sql_guard.py`, `catalog.py` | （由 Agent 调度） | — |
| **公开知识库 RAG** | `datamind/rag_engine.py`, `knowledge.py`, `visibility.py` | `/v1/documents/*`, `/v1/runs/*` | 离线建库：`ingestion/ingest.py` |
| **工业与跨源核验** | `datamind/industrial*.py`, `cross_source.py`, `evidence_graph.py`, `binding.py` | （由 Agent 调度） | — |
| **通用文件上传** | `ingestion/upload_pipeline.py`, `upload_index.py`, `contract_store.py`, `datamind/parse_contract.py`, `datamind/plugin/*`, `ingestion/plugins/*` | `/v1/uploads/*` | `python -m ingestion.upload_worker --watch` |
| **CAD / 测量登记** | `datamind/file_uploads.py`, `file_jobs.py`, `cad_store.py`, `cad_reviews.py`, `cad_dimensions.py` | `/v1/files/*`, `/v1/drawings/*`, `/v1/dimensions/*` | `python scripts/file_job_worker.py` |
| **字段与权威治理** | `datamind/field_store.py`, `fact_reviews.py`, `approvals.py`, `authority.py`, `impact.py` | `/v1/documents/{id}/facts/*`, `/v1/authority/*`, `/v1/impact/*` | — |
| **Wiki 知识图谱** | `datamind/wiki.py`, `datamind/wiki_projection/{primitives,payload,identity,relations,conflicts,derive}.py`, `wiki_query.py`, `wiki_build.py`, `wiki_jobs.py`, `display_labels.py` | `/v1/wiki/*` | `python scripts/wiki_build_worker.py` |
| **鉴权、会话与模型** | `datamind/auth.py`, `sessions.py`, `settings_store.py`, `providers.py` | `/v1/auth/*`, `/v1/sessions/*`, `/v1/model/*` | — |

### 区 B：仅 API / 未接入前端的子系统（前端 0 调用；可通过 `DATAMIND_ENABLE_EXPERIMENTAL_API=0` 关闭挂载）

- **私有 PDF 全链路（18 个端点）**：`/v1/pdf-snapshots/*` + `/v1/pdf-knowledge/*`，对应 `datamind/pdf_{publications,index,vectors,search,answer,maintenance}.py`、`ingestion/pdf_{prepare,checkpoint,geometry}.py` 与独立 worker `scripts/pdf_index_worker.py`。
- **V-CAR 通用 DAG 编排器（1 个端点）**：`/v1/plans/execute` → `datamind/vcar.py` + `datamind/task_budget.py`。注意：`DataMindAgent` 自身**不调用** `vcar.py`。
- **静态 SQL 规范化与血缘（1 个端点）**：`/v1/sql/analyze` → `datamind/sql_canonical.py` + `datamind/lineage.py`。
- **运维诊断与插件清单（2 个端点）**：`/v1/diagnostics/sql`、`/v1/parsers`。

### 区 C：非生产离线评测与基准资产

- **`evals/`**：`evals/binding_eval.py`、`evals/ablation.py`、`evals/complexity.py`（已从 `datamind/` 剥离，任何生产请求路径均不导入）。
- **`scripts/eval_*.py` & `data/evaluation/`**：冻结评测集与离线评测脚本。

---

## 3. 历史命名对照表（防踩坑速查）

仓库经过多轮演进，以下名字在字面上容易误导，请直接按此表定位：

| 容易误解的名称 | 实际含义 / 真实入口 |
| --- | --- |
| `datamind/pdf_publications.py` vs `datamind/pdf_index.py` | **名称倒挂**：`/v1/pdf-snapshots/*` 由 `pdf_publications.py` 实现；`/v1/pdf-knowledge/publications/*` 由 `pdf_index.py` 实现 |
| `/v1/files/uploads` + `file_jobs.py` vs `/v1/uploads` + `upload_pipeline.py` | **两套独立队列，不可互替**：前者仅服务 CAD DXF 与测量 JSON 登记（`scripts/file_job_worker.py`）；后者是通用多格式上传管道（`ingestion/upload_worker.py`） |
| `datamind/conversation.py` | 负责**意图分类 + 自然语言合成**（纯逻辑数值/角标/拒答核验已独立到 `datamind/conversation_verify.py`）；多轮历史校验在 `datamind/common/history.py`，会话分组在 `datamind/sessions.py`，指代解析在 `datamind/frame.py` |
| `FieldsPage.vue` / `field_store.py` vs `document_facts` / `approvals.py` | UI 与存储层叫「字段（fields）」，API 与库表叫 `document_facts`；`approvals.py` **仅**审批文档事实 |
| `frontend/src/views/NotMigrated.vue`（路由名 `not-migrated`） | 实际是 **404 兜底页**（旧版前端已退役，保留名称仅兼容既有引用） |
| `NEW_API_BASE_URL` / `NEW_API_MODEL` / `NEW_API_KEY` | 通用 OpenAI 兼容 / Anthropic 上游模型配置键（沿用早期网关命名，由 `datamind/common/config.py` 统一解析） |
| `cad_dxf.py` + `cad_contract.py` vs `cad_dxf_v2.py` + `cad_contract_v2.py` | **v1/v2 双轨并存**：`/v1/drawings/*` 与 `/v1/dimensions/*` 走冻结的 v1；通用上传 `/v1/uploads` 通过 `cad_adapter.py` 默认走 v2 |

---

## 4. 数据库、角色与 Worker 运行机制

1. **三类数据库角色**（见 `deploy/init/01_roles.sql`）：
   - `postgres`：容器初始化建表属主（`deploy/init/02_metadata.sql` 中创建的核心表归属 `postgres`）。
   - `datamind_app`：应用读写角色（`db/migrate.py` 运行身份，拥有迁移 001–021 新建的表）。
   - `readonly_user`：NL2SQL 与公开表只读角色；`app_settings`、`auth_*`、`chat_sessions` 与 8 张 `wiki_*` 表均对其 `REVOKE ALL`，因此这些私有表即使**读操作**也必须走 `meta_write_dsn()`。
2. **迁移机制**：`db/migrate.py` 无迁移版本表，每次运行都会在事务锁内**全量重放** `db/migrations/001_*.sql` 至 `022_*.sql`（`022_app_settings.sql` 已收口原先散落在运行期建表的 `app_settings`），因此所有迁移脚本必须保持幂等；且因早期核心表属主为 `postgres`，迁移脚本无法直接 `ALTER` 它们（例如 `ingest_job_claims` 由此拆成伴生表）。
3. **4 个后台 Worker**：
   - 通用上传：`python -m ingestion.upload_worker --watch`
   - CAD/测量登记：`python scripts/file_job_worker.py`
   - Wiki 词条构建：`python scripts/wiki_build_worker.py`
   - 私有 PDF 向量发布：`python scripts/pdf_index_worker.py`
4. **本地测试**：
   - 纯单测（无需 Postgres）：`PYTHONPATH=.:tests .venv/bin/python -m unittest tests.<module>`
   - 全量隔离回归（需 Docker 中运行 `datamind-postgres`）：`.venv/bin/python scripts/test_isolated.py`

---

## 5. 改动代码前必读的 3 条隐性约束（高危暗坑）

1. **SHA-256 哈希冻结的源码文件（勿随意改动）**
   以下文件的字节摘要被锁定在 `data/cad_demo/` 与 `data/evaluation/frozen/` 的 manifest 中；修改它们会直接导致冻结契约验证失败，除非同步走重新冻结流程：
   - `ingestion/cad_contract.py`、`ingestion/cad_dxf.py`、`ingestion/cad_render.py`、`ingestion/cad_dimension_contract.py`
   - `ingestion/cad_dxf_v2.py`、`ingestion/cad_contract_v2.py`、`ingestion/cad_adapter.py`
   - `datamind/parse_contract.py`
2. **源码静态检查测试（`inspect.getsource` 与跨语言锁步）**
   - `tests/test_profile_resolver_unification.py` 会 `inspect.getsource(sql_engine.settings)`、`api.resolve_profile`、`resolve_profile_values`；
   - `tests/test_auth_hardening.py`、`test_ingest_contract_coverage.py`、`test_ingest_ordering.py`、`test_lineage.py`、`test_sql_canonical.py`、`test_sql_analyze_api.py` 均有源码级断言；
   - `tests/test_display_labels.py` 会逐字比对 `datamind/display_labels.py` 与前端 Vue 文件（`NodeDetail.vue`、`WikiEntryPage.vue`、`WikiForceGraph.vue`）中的中文枚举表。
3. **证据表与 Wiki 投影的历史数据兼容**
   - `evidence_nodes` 中 `node_type='SQLRow'` 同时存在工业路径的扁平 dict 与 SQL 路径的 `{columns, rows, row_count}` 两种 payload；
   - `conflict_records.selected_fact_ref` 历史行存储了 JSON 字面量 `null` 而非 SQL `NULL`，查询时不可仅靠 `IS NOT NULL` 判定；
   - `datamind/wiki.py` 与 `datamind/wiki_projection/` 子包刻意延迟导入 `psycopg2`，以支持在无数据库驱动的解释器中运行纯逻辑单测；
   - `DataMindAgent` 提供显式参数 `enable_conversation_llm: bool | None = None` 控制是否启用对话 LLM 层，新代码与新测试请显式传参，不再依赖隐式 monkeypatch 探测；
   - 澄清槽位由 `DataMindAgent._finish()` 直接根据结构化 `missing_slots` 写入响应与 `trace_events`（不再依赖自然语言锚点词正则回解析或 SSE `sink` 就地篡改事件）。

---

## 6. 后续演进方向（剩余 P1 / P2 简化路线）

- **已完成（P0 + P1 后端 + 类型拆分 + P2 后端模块解耦）**：公共底座 `datamind/common/` 收口（含确定性关闭连接的 `db_connection`/`db_cursor` 覆盖 22 个持久化模块 85+ 连接点）、非生产评测迁出至 `evals/`、`DataMindAgent` 显式对话 LLM 开关与 `run()` 对称阶段化拆解、结构化 `missing_slots` 端到端直传与纯只读事件 `sink`、`conversation_verify.py` 独立与 `_run_synthesis()` 去重、`datamind/api.py` 拆分为 `datamind/routers/*` 域路由与声明式 `auth_surface.py`、瘦身 `datamind/plugin/`、`DATAMIND_ENABLE_EXPERIMENTAL_API` 开关、`wiki_projection.py`（2,430 行）拆分为无环 6 模块子包 `datamind/wiki_projection/`、`frontend/src/api/types.ts` 按 8 业务域拆分、`022_app_settings.sql` 正式迁移收口。
- **剩余 P1（待前端本地改动稳定后执行）**：拆分前端 `ChatPanel.vue`（3,403 行）与 `api/client.ts`（1,162 行），并引入 Vitest 逐步替代 49 个 Python 驱动 Node 的前端测试。
- **剩余 P2（深度治理）**：统一早期 `postgres` 属主表权属并引入版本化迁移；收敛重复的文件队列与 CAD v1；按真实产出裁剪 Wiki 过度设计并建立前后端单一枚举源；统一前端 CSS 方案（清理 Tailwind v4 与 1.87 万行手写 `<style scoped>` 的双轨冲突）。
