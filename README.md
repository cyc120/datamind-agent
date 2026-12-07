# DataMind Agent

**面向企业文档与业务库的可解释问数与问答智能体。** 先理解用户意图并决定是否调用工具，再在需要证据时调度只读 SQL、知识库检索或工业跨源核验，全程保留执行轨迹、来源版本、原文定位与可追溯证据图。

`FastAPI` · `Vue 3 + TypeScript + Vite` · `PostgreSQL 16` · `Qdrant` · `OpenAI 兼容 / Anthropic Messages`

[系统架构](#系统架构) · [能力与边界](#能力与边界) · [快速开始](#快速开始) · [工作台与示例](#工作台与示例) · [开发与验证](#开发与验证) · [目录结构](#目录结构) · [文档导航](#文档导航)

> **项目定位**：DataMind 不只是“能聊起来的聊天框”，而是把**自然交互**与**可核查证据**结合在一起——日常沟通与概念咨询可直接回复；涉及业务数字、制度条款或核验结论时必须先取证、后核验、再生成自然语言回答，证据不足时诚实拒答。

---

## 系统架构

![DataMind Agent 系统架构](docs/assets/system-architecture.png)

一次完整问答在 `datamind/agent.py` 中按以下闭环运行，并通过 HTTP/SSE 实时推送执行轨迹与流式草稿：

1. **意图分析与工具决策（`datamind/conversation.py`）**：在自动模式下先分析用户真实意图，判断是否需要调用工具——日常寒暄、能力介绍、通用概念解释可直接回复（`direct`）；缺少关键查询口径时先温和追问澄清（`clarify`）；需要查证时再路由到只读 SQL、文档检索、工业核验或跨源证据图。
2. **受控工具执行与门禁**：
   - **结构化问数**：Catalog Schema Linking → NL2SQL → SQL AST 白名单/列权限门禁 → 只读数据库角色执行 → 指标口径与时间范围校验。
   - **文档证据问答**：混合检索（词法 + Qdrant 向量 RRF）→ 原文逐字摘录与数值核验 → OCR 来源诚实标注与数值保护 → 页码/定位框/关系元数据挂接。
   - **工业与跨源核验**：确定性规则比对单位、版本有效期与阈值，冲突保留双方原值，权威裁决需人工登记。
3. **受核验的自然语言生成与证据沉淀**：工具执行通过后，由模型将结构化数据行或已验证要点组织成自然、易读的中文回答（支持 SSE `answer.delta` 流式草稿），再经过数值与引用角标复检，避免编造数字或丢失引用；运行记录、轨迹事件与证据图持久化入库，并可按需整理为 Wiki 知识词条。

---

## 能力与边界

| 能力 | 已有实现 | 明确边界 |
| --- | --- | --- |
| 意图分析与自然交互 | 先判意图再决策是否调工具（`direct` / `sql` / `rag` / `industrial` / `cross_source` / `clarify`）；受数值/引用复检的自然语言回答；SSE 实时草稿；推理模型输出预算保护与截断自动重试 | 离线或未配置模型时自动降级为确定性规则与模板；不编造未查证的业务数字或文档条款 |
| 结构化问数 | Schema Linking、SQL 生成与 AST 权限门禁、只读执行、指标口径校验、受限重写与回放 | 演示范围覆盖零售、Chinook 与工业库；复杂查询与真实业务库泛化需单独验收 |
| 文档问答 | 混合检索、逐字引用与原文定位、证据不足诚实拒答、显式多文件问答（1–8 份）、私有 PDF 隔离检索与问答 | 相关片段覆盖不等于全文审阅；语义蕴含保留 `not_independently_verified` 标注；OCR 数值/公式默认逐字保护并提示对照原图 |
| 工业与跨源核验 | 温度规则、单位与半开版本有效期核对、跨源证据图、冲突双方原值并陈与显式权威规则登记 | 受控演示材料与限定规则；不构成真实工厂质量判定，模型不自行裁决冲突权威 |
| 多格式解析与治理 | 插件化解析框架，支持 PDF（原生/扫描 OCR/公式）、Office（DOCX/PPTX/XLSX）、受控二维 DXF 与图片；统一解析契约、人工复核、审批入库与尺寸核验 | 解析波次内建切片与向量，但上传文件须经复核审批且索引成功才可检索（见 [部署边界](docs/DEPLOYMENT_BOUNDARIES.md) §7）；不覆盖 DWG/三维图纸 |
| Wiki 知识图谱 | 从已运行问答沉淀候选词条、不可变版本修订、审阅与发布门禁、交互式关系图谱与证据深链 | 自动整理仅生成草稿，须经人工审阅与发布；同名实体不自动静默合并 |
| 可解释执行与会话 | HTTP/SSE 轨迹、证据星图、V-CAR 依赖计划与预算、`/v1/sessions` 会话分组、客户端自带多轮 `history`（防注入隔离） | `history` 由客户端每轮显式携带且不继承 `scope`；会话表仅做元数据分组，不隐式向模型回灌历史 |

详细实现进度见 [项目进度](PROGRESS.md) 与 [技术设计说明书 V1.3](技术文档/DataMind_Agent_技术设计说明书_V1.3.md)。

---

## 快速开始

所有命令均在仓库根目录执行。

### 1. 环境准备

- **Docker Desktop / Docker Compose**：用于启动 PostgreSQL 16 与 Qdrant 1.12.4。
- **Python 3**：应用验收环境为 Python 3.14；可选公式识别 worker 使用独立的 Python 3.10–3.12 环境。
- **Node.js 与 npm**：建议使用 Node.js 22.20+ 或 24.12+ 对应版本系列。
- 首次启动需联网拉取依赖与嵌入模型；生成式问数与文档问答需配置可用的上游模型凭据。权重与缓存路径见 [模型权重清单](docs/MODEL_WEIGHTS.md)。

```bash
git clone https://github.com/cyc120/datamind-agent.git
cd datamind-agent
```

### 2. 启动本地服务

**macOS / Linux**（先确保 Docker 已启动）：

```bash
npm --prefix frontend ci
npm --prefix frontend run deploy
bash scripts/start_local.sh --background
```

**Windows PowerShell**：

```powershell
npm --prefix frontend ci
npm --prefix frontend run deploy
powershell -ExecutionPolicy Bypass -File scripts/start_local.ps1 -Background
```

> 启动脚本会自动创建 `.venv`、安装运行依赖、启动数据库与 Qdrant、执行迁移、初始化演示数据与知识库，并拉起 API 与上传/Wiki worker（仅体验 SQL 演示可加 `--sql-only`）。脚本不会自动构建前端，缺少 `web/vue/` 构建产物时首页会返回 `503 FRONTEND_NOT_BUILT`。更新后端代码或环境变量后，请重启 API 进程使其生效。

### 3. 配置模型

推荐在启动后直接打开前端 **模型配置** 页面（`http://127.0.0.1:8000/#/model`，侧栏左下角入口）添加并测试模型配置；也可在启动 API 前通过环境变量提供兜底配置：

```bash
# macOS / Linux
export NEW_API_BASE_URL="https://api.deepseek.com/v1"
export NEW_API_MODEL="<可用的模型 ID>"
export NEW_API_KEY="<你的 API Key>"
```

```powershell
# Windows PowerShell
$env:NEW_API_BASE_URL = "https://api.deepseek.com/v1"
$env:NEW_API_MODEL = "<可用的模型 ID>"
$env:NEW_API_KEY = "<你的 API Key>"
```

- 支持 **OpenAI 兼容接口**（默认）与 **Anthropic Messages**（`NEW_API_PROTOCOL=anthropic`）。
- **带密钥的已启用页面配置优先于环境变量**；使用推理型模型时，建议在模型配置中将 `max_tokens` 设为 `0`（不限制）或足够大的上限（系统亦内置推理截断自动重试保护）。切勿将真实密钥提交到仓库。

### 4. 访问入口

| 页面 / 接口 | 地址 | 说明 |
| --- | --- | --- |
| 项目首页 | [http://127.0.0.1:8000/#/](http://127.0.0.1:8000/#/) | 产品概览与场景入口 |
| 问数与问答工作台 | [http://127.0.0.1:8000/#/app](http://127.0.0.1:8000/#/app) | 自动意图路由、流式回答、结果表、原文引用、证据星图与会话历史 |
| 知识图谱（Wiki） | [http://127.0.0.1:8000/#/wiki](http://127.0.0.1:8000/#/wiki) | 词条目录、力导向关系图谱、草稿审阅与发布 |
| 我的文件 | [http://127.0.0.1:8000/#/files](http://127.0.0.1:8000/#/files) | 多格式上传、解析状态、复核审批与可检索状态 |
| 数据治理聚合页 | [http://127.0.0.1:8000/#/governance](http://127.0.0.1:8000/#/governance) | 字段复核（`/#/fields`）、来源权威（`/#/authority`）、图纸（`/#/cad`）、尺寸核验（`/#/dimensions`） |
| 运行记录 | [http://127.0.0.1:8000/#/runs](http://127.0.0.1:8000/#/runs) | 历史运行查询、轨迹回放与错误诊断 |
| 模型配置 | [http://127.0.0.1:8000/#/model](http://127.0.0.1:8000/#/model) | 多配置管理、连通性探测与代理设置 |
| OpenAPI / 健康检查 | [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) · [/health](http://127.0.0.1:8000/health) | 接口文档与基础设施健康检查（`/health` 正常不代表上游模型密钥可用） |

后台日志位于 `.cache/api/server.log` 与 `.cache/api/upload_worker.log`。

---

## 工作台与示例

在 `/#/app` 默认的 **自动判断** 模式下，可直接输入不同类型的问题体验意图分流与核验闭环，也可手动切换数据范围或勾选已审批文件限定检索：

| 意图与路径 | 示例问题 | 系统行为 |
| --- | --- | --- |
| 直接对话（不调工具） | 你好，你能帮我做什么？ / 什么是 GMV 和客单价？ | 意图识别为日常咨询或通用概念，直接自然回复，不触发查库 |
| 零售问数（SQL） | 2025 年销售额最高的前三个产品是什么？ | 生成并校验只读 SQL，执行后输出自然语言总结与完整结果表 |
| 文档问答（RAG） | 七天无理由退款的条件是什么？ / 无线降噪耳机充一次电能听多久？ | 混合检索知识库，核验逐字引用与数值后输出带可点击 `[n]` 角标的回答 |
| 追问澄清（Clarify） | 退款情况怎么样？ / 销售额最高的产品是哪个？ | 识别口径或时间缺失，温和追问并提供一键补槽候选 |
| 工业跨源核验 | 2026 年 9 月 A102 工序 30 哪些批次温度超限？生产记录和质检报告是否一致？ | 确定性规则比对生产库与质检报告，双值并陈冲突与核验表 |

---

## 开发与验证

### 前端热更新开发

完成本地初始化并停止占用 `8000` 端口的原 API 后，在两个终端分别启动后端与 Vite：

```bash
# 终端一：启动允许 Vite 开发来源的后端
DATAMIND_ALLOWED_ORIGINS="http://127.0.0.1:5173,http://localhost:5173" \
  .venv/bin/uvicorn datamind.api:app --host 127.0.0.1 --port 8000 --no-proxy-headers --reload

# 终端二：启动 Vue 开发服务（自动代理 /v1 与 /health 到 8000）
npm --prefix frontend run dev
```

前端源码更新后，执行 `npm --prefix frontend run deploy` 重新构建供 FastAPI 托管的 `web/vue/` 产物。

### 可选解析依赖

```bash
# Office / DXF 适配器
.venv/bin/python -m pip install -r requirements-office.txt
.venv/bin/python -m pip install -r requirements-cad.txt

# 扫描表头模型与独立公式识别 worker
.venv/bin/python scripts/setup_ocr_models.py
.venv/bin/python scripts/setup_formula.py --python /path/to/python3.12
```

- 严格复现锁定的 Python 依赖请使用 `requirements.lock`。
- 通用上传管道由 `ingestion.upload_worker` 推进；DXF / 测量 JSON 登记批次由独立的 `scripts/file_job_worker.py` 推进，两者不可互替。

### 验证与回归

```bash
# 1. 独立 Python 3.14 环境校验依赖锁
python3.14 -m venv .cache/regression-env
source .cache/regression-env/bin/activate
python -m pip install -r requirements.lock && python -m pip check
python -m unittest tests.test_dependency_lock

# 2. 基础设施、只读权限与数据库/知识库不变量
python scripts/verify.py

# 3. 隔离元数据库副本运行完整回归（不污染本地演示数据与模型密钥）
python scripts/test_isolated.py

# 4. 前端类型检查、构建与布局/可点性验证
npm --prefix frontend run build
python scripts/verify_frontend_layout.py

# 5. 检查文档状态表是否与机读回归记录一致
python scripts/status_sync.py --check
```

全量回归结果写入 `reports/latest_full.json`（成功且无跳过另存 `reports/last_passing_full.json`），过滤回归写入 `reports/latest_filtered.json`，同步发布摘要保存在 `data/evaluation/regression_status.json`。

| 记录项 | 值 |
| --- | --- |
| 代码 API | **0.39.0** |
| 最近全量回归 | 执行 3093，失败 0，错误 0，跳过 0；提交 `658d3bd`，工作树有改动 |
| 最近通过的全量基线 | 执行 3093，失败 0，错误 0，跳过 0；提交 `658d3bd`，工作树有改动 |

> 上表对应各自运行时的工作树与提交，不跨阶段拼接成绩；各阶段详细评测见 [PROGRESS](PROGRESS.md)。

---

## 目录结构

```text
datamind/       Agent 编排、意图分析与自然表达、SQL/RAG 引擎、核验、认证、Wiki、证据图与 HTTP/SSE API
frontend/       Vue 3 + TypeScript 页面源码与依赖锁
web/vue/        前端构建产物（由 npm run deploy 生成，不入库）
ingestion/      解析插件、多格式适配器、摄取索引、上传管道与 worker
db/             元数据库迁移、业务演示数据与 Schema Catalog
deploy/         PostgreSQL / Qdrant Compose 配置、初始化 SQL 与参考镜像定义
data/           演示材料、知识库 manifest、冻结评测集与解析契约
scripts/        本地启动、隔离回归、验证、评测与模型准备脚本
tests/          单元、契约、安全、前后端行为与隔离集成测试
docs/           产品定义、接口契约、解析/插件/Wiki/部署规范与架构图
技术文档/       技术设计说明书 V1.3 与历史实施说明
```

演示知识库见 [manifest](data/knowledge_base/manifest.json)，Chinook SQL 随仓库提供；OHR-Bench 原始 Parquet 为可选外部数据（重抽样见 [sample_ohrbench.py](ingestion/sample_ohrbench.py)）。模型权重、虚拟环境、密钥与运行缓存均不随源码交付。

---

## 文档导航

| 主题 | 文档入口 |
| --- | --- |
| 产品定位与进度 | [产品定义](docs/PRODUCT.md) · [路线图](docs/ROADMAP.md) · [项目进度](PROGRESS.md) |
| 架构与技术设计 | [架构地图与接手指南](ARCHITECTURE.md) · [技术设计说明书 V1.3](技术文档/DataMind_Agent_技术设计说明书_V1.3.md) · [系统架构图](docs/assets/system-architecture.svg) |
| 对话、会话与前端 | [多轮上下文](docs/MULTI_TURN.md) · [会话契约](docs/SESSIONS.md) · [前端六视图契约](docs/FRONTEND_VIEWS.md) · [前端演进建议](docs/FRONTEND_NEXT_STEPS_20261010.md) |
| 文件解析、插件与上传 | [统一解析契约](docs/PARSE_CONTRACT.md) · [解析插件系统](docs/PLUGIN_SYSTEM.md) · [上传管道](docs/UPLOAD_PIPELINE.md) · [多文件并发](docs/MULTIFILE_CONCURRENCY.md) |
| 私有 PDF 全链路 | [离线准备](docs/PDF_PREPARATION.md) · [快照登记](docs/PDF_SNAPSHOT_REGISTRY.md) · [知识发布](docs/PDF_KNOWLEDGE_PUBLICATION.md) · [私有检索与回答](docs/PDF_PRIVATE_SEARCH.md) |
| Wiki 知识图谱 | [领域契约](docs/WIKI_DOMAIN.md) · [接口契约](docs/WIKI_API.md) · [UI 规范](docs/WIKI_UI_SPEC.md) |
| CAD 与尺寸治理 | [图纸资产流程](data/cad_demo/ASSET_WORKFLOW.md) · [关联复核](data/cad_demo/ASSOCIATION_REVIEW_WORKFLOW.md) · [尺寸核验](data/cad_demo/DIMENSION_SERVICE_WORKFLOW.md) |
| 编排、治理与性能 | [V-CAR](docs/VCAR.md) · [任务预算](docs/TASK_BUDGET.md) · [性能基线](docs/PERFORMANCE.md) · [查询治理调研](docs/GOVERNANCE_REPO_SURVEY.md) · [治理计划](docs/QUERY_GOVERNANCE_PLAN.md) |
| 部署与权重 | [部署边界](docs/DEPLOYMENT_BOUNDARIES.md) · [模型权重与缓存](docs/MODEL_WEIGHTS.md) |

---

> **安全与部署提醒**：本项目默认面向本机回环演示（`127.0.0.1`），跨机或生产部署前请按 [部署边界](docs/DEPLOYMENT_BOUNDARIES.md) 配置认证、来源白名单、代理、只读数据库角色与密钥管理。
