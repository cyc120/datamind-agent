# 前端六视图接口契约与诚实边界（Vue 迁移）

本文件是 `frontend/src/views/` 下**六个治理视图**（模型接入、字段复核、来源权威规则、
图纸与实体、尺寸核验、我的文件）的规范来源：每个页面用哪些接口、每个方法要什么角色、
哪些话在数据面前**不许说**。实现与后端路由对齐时以本文为准。

**这些页面是 Vue 应用里的真实路由**，不再是「未迁移」占位页。侧边栏入口与路由定义见
`frontend/src/router/index.ts`；视图文件名与路由的对应关系见下表。请求内核
（`fetch` / CSRF / 错误信封解析）集中在 `frontend/src/api/client.ts`，本文只描述契约，
不改写该文件。

约定的三层边界：

* **鉴权面**由默认拒绝中间件决定（`datamind/api.py: identity_permissions` 与
  `_required_permission`），不在前端。
* **请求面**由 `client.ts` 统一实现：错误信封、422、CSRF、相对路径同源。
* **诚实面**由各视图自己承担：接口返回什么、以及**它证明不了什么**，必须一起渲染。

---

## 0. 路由 / 视图 / 接口 / 角色总表

`/#/...` 是 hash 路由，构建产物由后端挂在 `127.0.0.1:8000`。`admin` 通过**所有**角色门，
所以「admin」表示该方法的门槛就是超管；「任意已登录」表示 `_required_permission` 返回
`None`，只要求身份、不做角色门。

| 路由 | 视图 | 用到的接口 | 各方法所需角色 | CSRF |
| --- | --- | --- | --- | --- |
| `/#/model` | `ModelPage.vue` | `GET /v1/model/config`；`GET/POST /v1/model/profiles`；`PUT/DELETE /v1/model/profiles/{id}`；`POST /v1/model/profiles/{id}/activate`；`GET /v1/model/profiles/export`；`POST /v1/model/profiles/import`；`POST /v1/model/config/test`；`POST /v1/model/config/models`；`DELETE /v1/model/config`；`GET /v1/auth/me` | **全部 `admin`**（含全部 GET） | 非 GET 必须；GET 还要**同源**（敏感读前缀） |
| `/#/fields` | `FieldsPage.vue` | `GET /v1/documents`；`GET /v1/documents/{id}/facts`；`GET …/facts/{fact_id}/reviews`；`GET …/facts/{fact_id}/approvals`；`POST …/facts/{fact_id}/reviews`；`POST …/facts/{fact_id}/approvals`；页面图 `GET …/pages/{n}`；`GET /v1/auth/me` | GET：**匿名可读**（`/v1/documents` 在公开读前缀里）；`POST …/reviews` → `reviewer`；`POST …/approvals` → `approver` | 非 GET 必须 |
| `/#/authority` | `AuthorityPage.vue` | `GET /v1/authority/candidates`；`GET /v1/authority/rules`；`GET /v1/authority/rules/{id}/events`；`POST /v1/authority/rules`；`POST /v1/authority/rules/{id}/events`；`GET /v1/auth/me` | candidates GET → `admin`；rules / events 的 GET → 任意已登录；登记 `POST /rules` → `admin`；`POST /rules/{id}/events` → `approver` | 非 GET 必须 |
| `/#/cad` | `CadPage.vue` | `GET /v1/drawings`；`GET /v1/drawings/sources`；`GET /v1/drawings/{id}`；`GET …/versions`；`GET …/entities`；`GET …/features`；`GET …/features/{fid}/reviews`；`GET …/file`；`GET …/preview`；`GET …/viewer`；`POST /v1/drawings`；`POST …/features/{fid}/reviews`；`GET /v1/auth/me` | 明细类 GET → 任意已登录；`GET /v1/drawings/sources` → `admin`；登记 `POST /v1/drawings` → `admin`；`POST …/reviews` → `reviewer` | 非 GET 必须 |
| `/#/dimensions` | `DimensionsPage.vue` | `GET /v1/dimensions/sources`；`GET /v1/dimensions/measurements`；`GET …/measurements/{id}`；`GET /v1/dimensions/bindings`；`GET …/bindings/{id}`；`GET …/bindings/{id}/comparisons`；`GET /v1/dimensions/comparisons/{id}`；`POST /v1/dimensions/measurements`；`POST /v1/dimensions/bindings`；`POST …/bindings/{id}/approvals`；`POST …/bindings/{id}/comparisons`；`GET /v1/auth/me` | `GET /v1/dimensions/sources` → `admin`；明细类 GET → 任意已登录；measurements / bindings / comparisons 的 POST → `admin`（对照按 `admin` 处理，见 §6）；`POST …/approvals` → `approver` | 非 GET 必须 |
| `/#/files` | `FilesPage.vue` | `POST /v1/uploads?filename=&provenance=`；`GET /v1/uploads`；`GET /v1/uploads/{id}`；`POST /v1/uploads/{id}/approve`；`GET /v1/auth/me` | **全部 `admin`** | 非 GET 必须 |

> `GET /v1/auth/me` 每个状态化视图都会先读一次：既拿到当前身份（用于把 403 解释成
> 「权限不足」而不是「加载失败」），也顺带拿到 CSRF 令牌（`client.ts` 的 `csrf()` 缓存）。

---

## 1. 六视图共享规则

### 1.1 默认拒绝（default-deny）

只有下列路由可以匿名访问（`datamind/api.py` 的 `PUBLIC_PATHS` /
`PUBLIC_READ_PREFIXES` / `PUBLIC_WRITE_PATHS`）：

* 匿名路径：`/`、`/health`、`/v1/auth/login`、`/v1/auth/me`；
* 匿名只读前缀（**仅 GET/HEAD/OPTIONS**）：`/v1/documents`、`/v1/runs`、`/assets/`；
* 匿名写路径只有 `/v1/chat`、`/v1/chat/stream`，且必须先设 `DATAMIND_PUBLIC_CHAT=1`。

**其余一切路由都必须有身份。** 六视图里只有 `GET /v1/documents*` 落在匿名只读前缀内；
`/v1/model/*`、`/v1/authority/*`、`/v1/drawings*`、`/v1/dimensions/*`、`/v1/uploads*`
一律默认拒绝。

* 未登录 → `401 {"detail":{"error_code":"LOGIN_REQUIRED"}}`；会话失效 → `401 SESSION_INVALID`。
* 已登录但角色不够 → `403 {"detail":{"error_code":"PERMISSION_DENIED"}}`。
* 角色词表恰为 `viewer | reviewer | approver | admin`，且 **admin 通过所有角色门**。
  所以「任意已登录」不等于「viewer 专属」，也不要把它写成「viewer 才能访问」。

### 1.2 CSRF：令牌来自 `GET /v1/auth/me`

* 每一次**非 GET**（POST / PUT / PATCH / DELETE）且路由不在公开清单里，都必须带请求头
  `X-CSRF-Token`，值取自 `GET /v1/auth/me` 响应里的 `csrf_token`。
  `client.ts` 的 `csrf()` 会缓存它，写内核 `write()` 自动附带。
* 缺头 → `403 CSRF_REQUIRED`；跨源 → `403 ORIGIN_NOT_ALLOWED`。**同源是硬要求。**
* `/v1/model/*` 的 **GET 也要同源校验**（敏感读前缀），但不需要 CSRF。因此模型页的读取
  也必须走相对路径或同源代理——直接用 `http://127.0.0.1:8000/...` 绝对地址会被
  `ORIGIN_NOT_ALLOWED` 拒绝。
* 一个容易被忽略的后果：写请求拿不到身份时 `csrf()` 会先失败（`auth/me` 401），
  视图应把它显示成「需要登录」，而不是「网络错误」。

### 1.3 错误信封恒为 `{"detail":{"error_code":"…"}}`

* 业务错误一律是 `{"detail":{"error_code":"CODE"}}`，有时再加 `details` 子对象。
  解析入口是 `client.ts` 的 `apiError()`，它把 `error_code` 挂到 `Error.errorCode`。
* **绝不允许**把 `{ok:false,…}` 当作通用错误形状：那只是 `/v1/model/config/test`、
  `/v1/model/config/models` 这类**探针**接口的响应体（见 §2）。
* 视图必须把 `error_code` 本身显示出来，不要让用户只看到「请求失败」。

### 1.4 FastAPI 自己的 422 **不带** `error_code`

* pydantic 请求体校验、`Query(...)` 边界失败时，FastAPI 返回
  `422 {"detail":[{loc,msg,…}]}`——`detail` 是**数组**，没有 `error_code`。
* `apiError()` 显式识别这一形状并归一成 `VALIDATION_ERROR`，把 `loc.msg` 拼成人能读的
  一行。视图遇到 `VALIDATION_ERROR` 时要说明「参数未通过框架校验」，而不是编一个业务码。
* 与之相对，业务 422（如 `CAD_TITLE_REQUIRED`、`AUTHORITY_VALIDITY_INVALID`）**带**
  `error_code`。两者同名 422、含义不同，不能互相冒充。

### 1.5 `Cache-Control: no-store`

服务端对 `_NO_STORE_PREFIXES` 下的路径恒定下发 `Cache-Control: no-store`。与六视图相关的
是 `/v1/model/profiles`、`/v1/model/config`、`/v1/drawings`、`/v1/dimensions`、`/v1/uploads`，
以及根入口 `/`（`index.html` 是指向内容哈希产物的指针，缓存旧 HTML 会白屏）。

**诚实提醒**：`/v1/authority/*` 与 `/v1/documents*` **不在**该清单里。所以：

* 字段复核读的是公开文档数据，可被浏览器按常规规则缓存，页面不能宣称「服务端保证不缓存」；
* 权威规则列表/事件没有 `no-store` 头，刷新后**必须重新拉取**再判断 `payload_valid`，
  不能拿上一次渲染的结论当作当前注册表状态。

### 1.6 前端共同实现约束（本仓库反复踩过的坑）

* `style scoped` + `var(--color-*)` 设计变量；**每个视图给类名加前缀**（如 `.mpe-`、`.cad-`、
  `.dim-`、`.files-`），避免 Tailwind v4 `@layer utilities` 重名（历史事故：`.collapse`、
  `.result-caption` / `table-caption`）。
* 测试或人需要找到的元素都加 `data-testid`。
* 只用**相对 URL**（同源）；模型读取绝不使用绝对地址，否则触发 `ORIGIN_NOT_ALLOWED`。
* 状态化页面沿用 `RunsPage.vue` 的外壳（`SideNav` + `.center`、顶栏、加载/错误守卫、
  加载更多），会话式状态参考 `composables/useSessions.ts`。
* **失败必须留一个重试入口，且重试要真的重试**：`RunsPage` 的列表首次加载失败时
  「加载更多」是隐藏的（`v-if="hasMore && !loading"`），所以错误提示旁边要单独给「重试」；
  详情的「重试」**不能**走 `open()`——那是开关语义（再点同一行是收起），
  点重试会把详情收起来，看起来像「重试把内容清空了」。判定与例外见
  `components/runs/runRetry.ts`：`RUN_NOT_FOUND`（记录就是不存在）**不给**重试，
  给个按钮等于假装「再试可能成功」。
* **静态判据抓不到「整页白屏」**：`<script setup>` 里在 `const X = …` **之前** 使用 `X`
  （例如把 `watch(sessionId, …)` 写在 `useSessions()` 解构之前）是**暂时性死区**引用，
  setup 阶段直接 `ReferenceError`，整页只剩 `<div id="app"><!----></div>`——
  `tsc`/`build`/文本判据**全都不会报**，只有真的把页面渲染出来才看得见。
  **现在有了离线判据**：`tests/test_frontend_setup_order.py` 逐个 `.vue` 检查「顶层（列 0）
  `watch(NAME, …)` 的 `NAME` 是否在此之前已声明/已导入」，并自带**扫描覆盖断言**
  （仓库里确实存在若干顶层 watch）——第一版正则没考虑参数换行的写法，于是「全绿」其实什么
  都没查；覆盖断言就是为了让这种假保证不可能悄悄发生。判据的**边界**写明了：只看 `watch`、
  只看列 0（宁可漏报也不误报——误报会训练人忽略判据）。数组形式只取**裸标识符**那一项
  （`[currentIndex, () => words.value.length]` 里的属性访问不算读取）。

  `tests/test_frontend_app_smoke.py` 用无头 Chrome 打开正在服务的页面，断言应用容器确实渲染出
  关键交互元素（输入框、发送键、限定文件、服务状态灯、视图切换、会话行、导航）；
  环境缺浏览器或服务未启动时**明确跳过并说明缺什么**，不伪装成通过。
* **状态标记不许「兜底即成功」**：思考步骤的四种服务端状态（succeeded / failed / warning /
  running）逐个映射（`chat/traceMark.ts`）——`running` 画 `…`、未知状态画 `?`，
  只有 `succeeded` 才是 `✓`。模板里写 `failed ? '✕' : warning ? '!' : '✓'` 会让「工具已开始
  但没有结束事件」这一步永久显示成功。同样地，`frontend/index.html` 显式声明
  `<link rel="icon" href="data:," />`，把「没有图标」说清楚而不是让浏览器每次都去撞一个 404。

* **`.vue` 的脚本没有任何类型检查**：仓库没有 `vue-tsc`，`tsc --noEmit` 不检查 `.vue`，
  `vite build` 只转译——所以「用了 `computed` 却忘了 `import`」会一路通过 build，直到浏览器里
  白屏（本仓真实写出过一次）。`tests/test_frontend_hygiene.py::VueImportHygieneTests` 逐文件
  扫描「用了 vue 的组合式 API 却没从 'vue' 导入」，是这条空白唯一的兜底；新增组件时必须让它保持绿。

### 1.7 统一页面骨架（工作台）

`style.css` 的 `:root` 提供四项骨架令牌：`--topbar-h: 56px`、`--page-pad-x: 28px`、
`--content-max-form: 1280px`、`--content-max-data: 1440px`。各工作台页遵守同一套语法：

| 项 | 取值 |
|---|---|
| 顶栏 | `min-height: var(--topbar-h)`，左右 `var(--page-pad-x)`，底部 1px `--color-line` |
| 页标题 | 深色 `--color-text`，16px / 600；说明 13.5px `--color-muted`，标题与说明纵向排（gap 2px） |
| 顶栏操作 | 蓝色实心按钮：13.5px / 600，`padding: 7px 16px`，圆角 8px |
| 正文 | `padding: 20px var(--page-pad-x) 40px` |
| 内容宽度 | 表单页（模型 / 权威）`--content-max-form` 居中；数据页（图纸 / 尺寸）`--content-max-data` 居中；列表与聊天铺满 |
| 窄宽（内容 ≤760px） | 隐藏顶栏说明，顶栏 `padding: 10px 16px; min-height: 48px` |

* 列表/表单的宽屏重排统一用**容器查询**（各页 `.center` / `.wiki-work` 声明
  `container: <page> / inline-size`），不跟整屏走：运行记录详情 ≥1000px 两列；我的文件 ≥1240px 上传区与记录并排；
  模型 ≥1100px 「当前启用 / 已保存」与「编辑器 / 探活」各自两列；权威规则 ≥1100px 步骤 1/2 并排、步骤 3 跨列。
* 数据治理外壳只有一层顶栏 + 分栏 tabs；嵌入的子页用 `:deep(.mainpage .topbar)` 收成 44px 细工具条并隐藏重复标题
  （子页面文件不改）。见 `GovernancePage.vue` 文件头约定。
* Wiki 顶栏是同一骨架的变体：左「← 工作台」+ 深色「知识图谱」+ 说明，右侧搜索框；已删除旧的独立 `<h1>`。
* ≤768px 视口所有顶栏（`.topbar` / `.files-topbar` / `.wiki-top` / `.gov-topbar`）左内边距 52px，
  给抽屉开关让位；全局规则用双写类名压过组件 scoped 样式与窄宽容器查询。

---

## 2. 模型接入（`/#/model`，`ModelPage.vue`）

三件**互不蕴含**的事实分开渲染，谁也不许冒充谁：

1. **配置存在** ← `GET /v1/model/config`、`GET /v1/model/profiles`；
2. **连通性** ← `POST /v1/model/config/test`（按需发起，是唯一能证明「模型能应答」的证据）；
3. **上游模型名** ← `POST /v1/model/config/models`（只说明该密钥能看到哪些模型名）。

权限特别说明：`/v1/model/*` **全部**路由（**包括 GET**）都要求 `admin`。所以
`403 PERMISSION_DENIED` 是**正常结果**，必须渲染成权限说明，不能显示成「加载失败」或
「没有配置」。

| 方法 | 路径 | 角色 | CSRF |
| --- | --- | --- | --- |
| GET | `/v1/model/config`、`/v1/model/profiles`、`/v1/model/profiles/export` | `admin` | —（但要同源） |
| POST | `/v1/model/profiles`、`/v1/model/profiles/import`、`/v1/model/profiles/{id}/activate`、`/v1/model/config/test`、`/v1/model/config/models` | `admin` | 必须 |
| PUT | `/v1/model/profiles/{id}` | `admin` | 必须 |
| DELETE | `/v1/model/profiles/{id}`、`/v1/model/config` | `admin` | 必须 |

关键返回形状：

* `POST /v1/model/config/test`、`POST /v1/model/config/models` 是**探针**：响应体形如
  `{ok:true/false, …}`，**不是**错误信封；只有出错时才落到 §1.3 的 `detail.error_code`。
* `DELETE /v1/model/config` 返回**窄结构** `{"has_key","key_masked","source"}`（3 个键），
  刻意不复用 21 个键的配置视图。只能当「已清空」读，不能再从它读端点/模型。
* 密钥清空哨兵有两条不同通道：
  * `api_key` 传 `"clear"` / `"none"` / `"-"`（大小写不敏感）才是清空；
  * `__clear__`（`settings_store.CLEAR_SENTINEL`）**只**对**敏感请求头**与**代理**有效。
* 跨源探针：如果 `base_url` 指向与已存配置不同的主机、又不自带密钥，后端返回
  `400 MODEL_KEY_NOT_INHERITED`——这是刻意的「不给已存密钥外泄」，不是配置损坏。

### 本页拒绝夸大的地方

* **`has_key` 不是可用性。** `has_key=true` 只等于「密钥字段填过值」，它不证明密钥有效、
  更不证明模型能应答。这三件事必须在界面上分开，任何一处把 `has_key` 渲染成「可用/已就绪」
  都是过度声称。
* **`key_masked` 绝不回传。** 掩码只准进 `placeholder`。后端**没有**任何「这是掩码」的
  服务端防呆：把 `key_masked` 当 `api_key` 提交，就会用掩码字面量**永久覆盖**真实密钥。
  本页因此不提供任何「回填/复制密钥」动作。
* **`__clear__` 不是 `api_key` 的哨兵。** 把它填进 `api_key` 会被当作普通值存成字面量
  `"__clear__"`；它只用于删除敏感请求头与代理。留空 = **保持不变**，不是清空。
* **`DELETE /v1/model/config` 的返回体是窄结构。** 只有 `has_key` / `key_masked` / `source`
  三个键；不能拿它当完整配置视图继续渲染端点或模型名。
* **每个 `/v1/model/*` 路由都要求 `admin`，读取也不例外。** 403 不是异常，是权限事实；
  非管理员看到的是「权限不足」，而不是「未配置」。
* **跨源探针的 400 是保护，不是故障。** `MODEL_KEY_NOT_INHERITED` 说明服务端拒绝把已存
  密钥带到另一个主机，页面要如实说明，不能提示「密钥错误」。

---

## 3. 字段复核（`/#/fields`，`FieldsPage.vue`）

数据链：文档列表 → 文档事实 → 单条事实的抽取复核链 / 审批链。读取走公开读前缀
（匿名可读），写入必须登录并满足角色。

| 方法 | 路径 | 角色 | CSRF |
| --- | --- | --- | --- |
| GET | `/v1/documents`、`/v1/documents/{id}/facts`、`…/reviews`、`…/approvals`、`…/pages/{n}` | 匿名可读（公开读前缀） | — |
| POST | `/v1/documents/{id}/facts/{fact_id}/reviews` | `reviewer` | 必须 |
| POST | `/v1/documents/{id}/facts/{fact_id}/approvals` | `approver` | 必须 |

关键字段语义：

* 列表用 `doc_version` / `sha256`，事实接口用 `document_version` / `source_sha256`，
  这是同一行的**同一个值**，命名陷阱，不要当成两份数据。
* 列表附带 `searchable` / `index_state` / `index_note` 三个派生字段：**收录 ≠ 可检索**。
* 审批必须绑定一条 `decision='confirmed'` 的人工复核，且复核人 ≠ 审批人。

### 本页拒绝夸大的地方

* **文档列表不按 `searchable` 过滤。** 工业演示文档有 **0 个 chunk**（`searchable=false`）
  却承载 **17 条事实**；如果按 `searchable` 过滤，用户会看不到这些事实，等于用「检索得到」
  冒充「事实存在」。`searchable` / `index_state` / `index_note` 只作为**信息**显示，并配一句
  说明：审批 ≠ 可检索。
* **旋转或坐标系不受支持的定位器只出标签，绝不按猜测位置绘制。** 本屏只接受
  `coordinate_system === 'pdf_points'` 且 bbox / page_size / page_no 全部合法的引用；
  其余（旋转页、别的坐标系、缺页码、0 面积框）一律渲染成「无法绘制：<原因>」标签。
  画错一个框比不画更糟——用户会把猜出来的区域当成证据来源。
* **`reviewer_user_id` 为 null 的复核是「历史未认证」，永远不能获批。** 页面对这种记录
  只给说明，不给审批动作；后端也会以
  `CONFIRMED_AUTHENTICATED_REVIEW_REQUIRED` 拒绝。
* **`formal_approval_status='stale'` 表示审批已失效。** 审批有效的前提是它绑定的那条复核
  仍是当前链尾；复核链一旦变化，旧审批作废。stale / rejected 必须用警示色，不能和
  「已批准」长得一样。

---

## 4. 来源权威规则（`/#/authority`，`AuthorityPage.vue`）

这一页只为**一个已存在的数值冲突**登记「以哪一侧为准」，再由**另一个**账户启用。
来源名字（「质检报告」）不构成任何权威，只有显式登记 + 独立启用才算数。

| 方法 | 路径 | 角色 | CSRF |
| --- | --- | --- | --- |
| GET | `/v1/authority/candidates` | `admin` | — |
| GET | `/v1/authority/rules`、`/v1/authority/rules/{id}/events` | 任意已登录 | — |
| POST | `/v1/authority/rules` | `admin` | 必须 |
| POST | `/v1/authority/rules/{id}/events` | `approver` | 必须 |

关键语义：

* `payload_valid`：登记载荷与 `payload_sha256`（或契约字段集合）是否对得上。
* `eligible`：报告侧事实是否已拿到「已认证的确认复核 + 独立审批」，决定能否登记。
* 有效期是**半开区间**：`valid_from ≤ produced_at < valid_to`，且时间串**必须带显式时区
  偏移**（如 `+08:00`）；naive 串（`2026-10-01T08:00`）被后端 `422 AUTHORITY_VALIDITY_INVALID`。
  时区是规则语义的一部分，前端不许替用户悄悄补。

### 本页拒绝夸大的地方

* **`payload_valid=false` 只渲染「登记完整性校验失败」并拒绝一切审批动作。** 那一行不展示
  载荷细节、不给启用按钮；`payload_valid` 缺失时同样「未取得结论」，不得当作有效依据。
* **`eligible=false` 直接封住登记动作。** 它表示报告侧事实尚未独立审批；此时不能登记规则，
  页面要给出门槛说明，不能靠禁用按钮「静默失败」。
* **有效期是半开的，且必须带时区。** 起点包含、终点不包含；没有时区的时间不是「差一点」，
  而是会被服务端 422 拒绝。页面显示的必须是**原样时间串**，不做本地化改写。
* **两条适用规则同时命中时失败即关闭（fail closed），没有优先级。** 运行时返回
  `AUTHORITY_RULE_OVERLAP`；本页不得暗示「有冲突会按先后/具体度选一条」。
* **注册表里任何一条 `payload_valid=false`，整体裁决就失败即关闭。** 运行时返回
  `AUTHORITY_REGISTRY_INVALID`；一条坏规则会拖住全部，而不是被跳过。页面必须在
  注册表级给出这条警示。
* **登记 ≠ 生效 ≠ 当前适用。** 规则要另一账户启用，运行时还要再核验版本、审批、依据与重叠。

---

## 5. 图纸与实体（`/#/cad`，`CadPage.vue`）

两类数据必须分开显示，不能合并成一句「已识别」：

* `features` = **冻结的机器抽取**（原始抽取 / 对象一致性）；
* `review_gate` 与 `association_reviews` = **人的关联决定**（哪条标注对应哪个对象）。

| 方法 | 路径 | 角色 | CSRF |
| --- | --- | --- | --- |
| GET | `/v1/drawings`、`/{id}`、`/{id}/versions`、`/{id}/entities`、`/{id}/features`、`…/features/{fid}/reviews`、`/{id}/file`、`/{id}/preview`、`/{id}/viewer` | 任意已登录 | — |
| GET | `/v1/drawings/sources` | `admin` | — |
| POST | `/v1/drawings`（登记版本） | `admin` | 必须 |
| POST | `/v1/drawings/{id}/features/{fid}/reviews` | `reviewer` | 必须 |

`association_reviews` 里的 `latest_review` 为 `null`，代表该要素**从未**被人工确认过。
`confirmed` 决策必须带属于 `target_candidates` 的 `selected_target`。

### 本页拒绝夸大的地方

* **`features` 是冻结的机器抽取，复核永不改写它。** 人工决定落在 `review_gate` 与
  `association_reviews`；页面不能因为「有人复核过」就声称 `features` 被修正了。
* **登记不是批准。** `POST /v1/drawings` 只是版本登记，返回体语义明确写着
  `not formal approval or production binding`；页面不得把它渲染成「已批准/可生产」。
* **viewer iframe 保持 `sandbox allow-scripts`，不含 `allow-same-origin`。** 这是服务端
  CSP 的刻意隔离，客户端**不许补** `allow-same-origin`；补上等于把图纸脚本放回同源上下文。
* **本读取器要求源文件带 handle，缺 handle 的图纸会 422。** 位置式（positional）身份与
  由此产生的 `partial` 结果属于**上传页**的处理范围，本页不猜测对象身份；`CAD_TITLE_REQUIRED`
  这类业务 422 与 §1.4 的框架 422 要分别显示。
* **关联复核不构成正式批准或生产绑定。** `review_gate` 只说明人已确认「标注 ↔ 对象」的
  对应关系，不是图纸的正式审批结论。

---

## 6. 尺寸核验（`/#/dimensions`，`DimensionsPage.vue`）

记录链四步、顺序不能糊在一起：**注册**（append-only 版本链，admin）→ **绑定**（admin，
必须引用一条已 `confirmed` 的人工关联复核）→ **独立使用审批**（approver）→ **对照**
（落快照，之后可回放）。

| 方法 | 路径 | 角色 | CSRF |
| --- | --- | --- | --- |
| GET | `/v1/dimensions/sources` | `admin` | — |
| GET | `/v1/dimensions/measurements`、`…/measurements/{id}`、`/v1/dimensions/bindings`、`…/bindings/{id}`、`…/bindings/{id}/comparisons`、`/v1/dimensions/comparisons/{id}` | 任意已登录 | — |
| POST | `/v1/dimensions/measurements`、`/v1/dimensions/bindings`、`…/bindings/{id}/comparisons` | `admin` | 必须 |
| POST | `/v1/dimensions/bindings/{id}/approvals` | `approver` | 必须 |

关键语义：

* 绑定必须先有 `confirmed` 关联复核，否则 `409 DIMENSION_CONFIRMED_ASSOCIATION_REQUIRED`；
  上游版本变了是 `DIMENSION_INPUT_VERSION_CHANGED`。
* `POST …/bindings` 返回体**只有**新登记的绑定，不含审批链与当前结论——那两样要再 GET 详情。
* 列表路由**没有** `version` 查询参数（只有单条详情有）；返回体的 `truncated` /
  `current_version` 才是唯一可信信息，`version` 不能当已生效的过滤条件。
* 对照按 `admin` 处理（`POST …/comparisons`；见上表）。

### 本页拒绝夸大的地方

* **两个都叫 `authentication` 的事实不能合并。**
  * 结果**自身**的 `authentication_verified=false`：这份输入是**合成的、作者自述的**，
    不是质量结论；它说的是「这份数据能不能当依据」；
  * 信封的 `authentication.verified=true`：**本地服务**确实用了已认证的记录。
  两者是不同层面的两件事，同屏出现时必须分别标注，绝不能用外层的 `true` 去掩盖内层的
  `false`，也不能反过来。
* **登记人与复核人永远不能审批。** 审批人必须独立于登记人与该复核的复核人；页面在提交前
  就要说明这道独立性要求。
* **撤销（revoke）需要链尾存在生效中的审批。** 链尾结论不是 `approved` 时撤销是非法请求，
  后端 `409`；页面不能用「撤销」按钮假装随时可撤回。
* **回放的对照是当时落库的快照，逐字节相同，绝不在前端或服务端重算。** `replay=true`
  表示返回的是已存记录；「历史仍可复现」靠的就是这份快照，页面不得把回放描述成新一次计算。
* **对照结果不是制造授权，也不是产品质量判定。** 它是限定规则下的单条比较。

---

## 7. 我的文件（`/#/files`，`FilesPage.vue`）

唯一上传入口是 `POST /v1/uploads?filename=&provenance=`，请求体是**原始字节**
（`Content-Type: application/octet-stream`），**不是** multipart。所有 `/v1/uploads*`
路由都要求 `admin`。

| 方法 | 路径 | 角色 | CSRF |
| --- | --- | --- | --- |
| POST | `/v1/uploads?filename=&provenance=` | `admin` | 必须 |
| GET | `/v1/uploads`、`/v1/uploads/{id}` | `admin` | — |
| POST | `/v1/uploads/{id}/approve` | `admin` | 必须 |

本页**不使用**退役的 `/v1/files/uploads` + `/v1/files/jobs` 两步家族。

### 本页拒绝夸大的地方

* **只用 `/v1/uploads`，上传就是原始字节。** 不做 multipart；把请求包装成表单会直接失败。
  退役的 file_jobs 契约不接。
* **本地预检是服务端准入规则的镜像，不是另立一套规则。** 点上传前先在本地判一次
  （文件名为空/超 200 字符/带路径分隔符/带控制字符、后缀不在已启用插件声明的集合里、
  空文件、超过该后缀上限），命中即**逐条说明原因**、绝不上传；这些判据必须与服务端
  `staged_name_valid`/`target`/`UPLOAD_LIMITS` 逐条一致，长度按**码点**数（Python 的 `len()`）
  而不是 UTF-16 单元，否则 emoji 文件名会被本地误拦。镜像关系由
  `tests/test_client_server_upload_limits.py` 与 `tests/test_frontend_upload_precheck.py` 守
  （后者把同一组文件名同时喂给两侧，断言结论逐条相同）。
* **审批是检索的前提，但不是充分条件。** `approve` 只解开复核闸门；能否检索还取决于解析
  波次是否成功写入 `chunks`。正常路径下审批后 `searchable=true`、文件进入问答文件选择器；
  建索引失败时 `index_error_code` 非空、`index_state='no_chunks'`，页面必须如实显示，不能在
  索引未建立时说「已可检索」。
* **索引状态如实呈现。** `vector_index` 取值 `pending` / `embedded` / `failed` / `deferred`
  （列表项与详情都带这个字段）；页面不得在 `failed` 或 `deferred` 时暗示已建立向量索引或
  语义检索。
* **`pending` 期间不得提供「复核通过」。** 当前代次还在建索引时服务端 `approve` 一律
  409 `UPLOAD_INDEX_IN_PROGRESS`；照旧亮着按钮就是把「等待」伪装成「失败」。此时页面改为
  说明**为什么**不能复核（措辞只有一处来源：`uploadHonesty.approveBlockedText`），完成后
  才出现按钮。`failed` **不**拦：服务端允许复核并如实回报 `indexed=false`，拦掉它会把
  「已复核但暂不可问答」偷换成「无法复核」。`vector_index` 缺失（历史行）只能是 `null`＝未知，
  既不当作 `pending` 锁死，也不当作 `embedded` 放行。
* **有 `pending` 行时本页自行有界刷新，且停下要说清原因。** 列表只在挂载时读一次，
  「完成后才能复核」如果没有人去重读，就永远不会变成可复核——这与本批上传行（会自动轮询到
  索引落定）不一致。所以：**只在确实存在 pending 行时**每 1.5 秒重读一次列表（列表项自带
  `vector_index`，无需先展开详情）；**次数有界**（`INDEX_WATCH_MAX_ATTEMPTS`，到上限停下并
  提示手动刷新）；**处理器确定未运行（`alive=false` 且非心跳读取失败）时立即停**并说明
  「索引不会自行推进」；离开页面即停。决策是纯函数 `uploadHonesty.nextIndexWatch`，
  措辞是 `indexWatchNotice`，两者都有可执行判据（不是只在源码里找字符串）。换一批 pending
  文件、或用户点「应用筛选」主动重载，都会重新获得次数预算。
* **`worker.alive=false` 时排队中的任务不会自己前进。** 解析只由独立 worker 进程推进，
  没有任何 HTTP 路由会推进它；此时 `queued` 必须说「后台处理器未运行」，不能渲染成「解析中」。
* **列表数量就是本页大小（page size），不是总数。** `GET /v1/uploads` 不返回 total；
  页面不能把当前页条数说成「共 N 条」。
* **本页没有重试入口，且「重试」不等于全量重解析。** 服务端没有重试路由，这个 UI 也没有
  任何重试入口；PDF 重新领取时可以复用已保存且有效的页级解析结果，而公式、索引与其他格式
  仍可能需要重新处理——所以既要说明「此处不提供重试」，也不能把重试一律说成「从头再解析
  一遍」，更不能放一个假的重试按钮。

---

## 8. 问答主视图（`/#/app`，`MainPage.vue` / `ChatPanel.vue`）

主视图此前不在本文档范围内（本文档从「六个治理视图」起家），但它的诚实边界同样必须被钉住。
用到的接口：`POST /v1/chat/stream`；`GET /v1/documents`（限定文件选择器）；`GET /v1/runs/{id}`
（失败后跳转的运行记录）；`POST /v1/wiki/builds`（整理为知识词条）；`GET /v1/auth/me`。

**限定文件（`document_refs`）**

* 只有 `searchable === true` **且四元组逐字段合服务端要求**的文件可以勾选；其余照常列出并
  给出原因（`index_note` 或缺少哪个字段）但勾选框禁用——不给一个「选了也不会有证据」的入口。
  校验是 `datamind/knowledge.py::document_selection` 的**镜像**（`chat/documentSelection.ts`
  的 `selectionProblem`）：`document_id` 要匹配 `[A-Za-z0-9][A-Za-z0-9_.-]{0,63}`、
  `doc_version` 必须是 ≥1 的整数、`sha256` 必须是 64 位小写十六进制、`parser_version` 长度
  1..64。只查 `parser_version` 是不够的：不合规的行能勾选、提交后被 422
  `DOCUMENT_SELECTION_INVALID` 拒，用户按界面提示「选好了、可以问」却得到一个他无从理解的错误。
* 一次最多 8 份（服务端 `MAX_SELECTED_DOCUMENTS`），超出由本地拦下。
* 提交的是四元组 `document_id / document_version / source_sha256 / parser_version`；一旦选中
  文件，本次请求按 `rag` 提交且模式选择器禁用并说明原因（服务端对其它路由返回
  `DOCUMENT_SELECTION_MODE_INVALID`，不在客户端制造这次失败）。
* 文件列表是**打开菜单时读一次的缓存**，所以菜单里有「重新读取」（`loadDocuments(true)`）与
  失败时的「重试」；没有这两个入口时，刚复核通过的文件在本页永远选不到。
* 刷新时**不许悄悄换掉用户选中的那份文件**：选择时记下四元组身份，刷新后消失的、换了版本的
  （`doc_version`/`sha256`/`parser_version` 任一与当时不同）、以及当前缺少完整身份的，都会
  **取消选择并如实说明原因与个数**（列表刷新是系统行为，已选数量不能无声变少）。身份未知的
  一侧不算「变了」——保留选择，由服务端在提交时最终裁决。

**提问之前先说「模型没配密钥」**

* 问答页同时读两个互不蕴含的事实：`GET /health`（服务活着）与 `GET /v1/model/config`（配了没有）。
  此前只读前者，没填密钥的用户要**先问一次、拿一个失败的回答**才知道要去「模型接入」——大众
  AI 应用会把这件事前置。
* 只在**确实缺密钥**（`configState === 'ok'` 且 `has_key === false`）时提示，并给出去「模型接入」
  的入口；文案点明现在提问会以「模型未配置」失败（用户回头能对上日志）。
* **密钥存在时一个字都不说**：`has_key` 只说明「配了」，**不代表密钥有效**，能不能应答要另做
  连通性检测（`POST /v1/model/config/test`）。说「模型已就绪」就是伪造证据。
* **还在读配置时不提示**（不先报一个还不知道的警）；**读不到配置**时说「无法确认」而不是
  「没配密钥」——未知不等于没有。`has_key` 字段缺失时同样不按「没配」处理。
* 判定与文案的唯一来源是 `components/chat/modelNotice.ts`（两个语气：`warn` 确实没配 /
  `unknown` 读不到配置），提示只在「对话」页显示（证据轨迹页与提问无关）。

**服务状态灯可点：重新检测**

* 顶栏那颗状态灯是**按钮**（`data-testid="service-recheck"`），点它调用
  `useModelAccess.refresh()` 重新读 `/health` 与 `/v1/model/config`——后端离线时不必刷新整页。
  此前它是个**死状态**：`refresh()` 早就导出，问数页却从没调过（能力写了、入口忘了）。
* 重新检测会先如实进入「检测中」（否则点完状态灯纹丝不动，用户以为按钮没生效）；检测中禁用，
  避免连点出一串请求。
* 提示语只谈**服务**：密钥是否配了、模型是否能应答是另外两个事实，不在这颗灯上冒充。
  状态未知时既不显示「在线」也不显示「离线」。提示语的唯一来源是
  `useModelAccess.ts::serviceHint`。
* 布局纪律：**模型提示条必须在 `<header class="topbar">` 之外**。顶栏是 `display:flex` 的一行
  （左标题 / 中切换 / 右状态），提示挤进去会变成第四个 flex 子项，排版错乱（本轮修掉的一处
  自己引入的问题，并留了布局判据）。

**刷新后「思考过程」要能取回来（按需）**：`thinking` 只由**实时 SSE** 填，`rebuildMessages`
从不设置它——所以刷新会话后每条回答的过程**不声不响地没了**（模板只写 `v-if="m.thinking…"`）。
过程并没丢：`GET /v1/runs/{run_id}/events` 返回同源的 `trace_events`，客户端也早就导出
`getEvents()`（**此前全仓没有任何地方调用**，本轮才接上：能力写了、入口忘了）。现在回放出来的
已结束回答会给一行「查看这次运行的过程」（`chat/traceRestore.ts` 判「能不能取」，`title` 说清
「没随会话回放 / 过程没丢 / 也可以去运行记录看」），**点了才请求**（一次会话最多回放 20 轮，
进来就为每轮拉一遍事件既慢也没必要）；读取中有 `chat-trace-loading`、失败有 `chat-trace-error`
且**必须带退路**（「仍可在运行记录里查看」）；读取期间切走会话就不写回（否则会把上一段的步骤
显示在新会话里）。

**引用角标可点**：正文里的 `[n]`（渲染器 `wiki/markdown.ts` 包出的 `.wkm-marker`）点一下会
**滚到并高亮**下面第 n 条来源（`chat/citationMarker.ts` 解析序号 + `.cite[data-cite-index]` 定位，
闪一下确认「就是这条」）。这是答案里最有信息量的可点元素——此前它只是个 `<span>`，
点上去什么也不会发生（真实浏览器看 DOM 才发现是惰性的）。角标指向的来源**不在**下方列表里时
（回答与来源不一致），把原因写在角标 `title` 上，**不静默无效**。点击的判定排在代码块复制之前：
带代码块的回答里两者都委派在同一个容器上（`@click="onAnswerClick"`），顺序写错会让角标被吃掉。

**引用来源类型**：三态 `contains_unverified_ocr`（true / false / **null=未知**）由服务端给出，
界面**不得**自己从 `source_blocks` 重推布尔值；未知必须渲染成「无法确认」而不是「没问题」。
完整契约（包含提示词与答案改写）见 [证据来源类型契约](EVIDENCE_PROVENANCE.md)。

**失败的运行**

* 失败消息必须把服务端 `error_code` **原样**渲染出来（含不在已知清单里的码），并给出通往
  那次运行的站内深链 `/#/runs?run=<run_id>`；运行记录页必须按 query 直接打开详情
  （**包括不在当前加载页里的运行**：详情是按 id 取的，不要求那条运行已在列表里），
  **并且把选中的运行写回地址**（`runs/runUrl.ts`：展开写 `run=`、收起清掉），
  否则地址栏永远停在 `/#/runs`——刷新丢详情、也没法把某一次运行发给别人。
  写之前要判「是否已经一致」：本页有 `watch(route.query.run)` 在**跟随**地址，
  无条件写会变成「写 → 跟随 → 再写」；
  **不要求**那条运行已经在本页列表里。
* 说明与建议由服务端 `answer` 负责（`datamind/agent.py::MODEL_ERROR_MESSAGES` 等），
  前端**不复述**，避免两处必然漂移；本地网络/流中断没有服务端码时不编一个。
* 思考过程里失败/警告的每一步同样带出 `error_code`。

**生成中可停止，且停止不等于失败**

* 运行中发送键变成「停止生成」（`data-testid="chat-stop"`），点击中断**本次流式读取**
  （`AbortController` → `streamChat(..., { signal })`）。此前运行中发送键是 disabled 的，
  用户问错了问题只能等它跑完，而 `running` 期间又不能再发消息。
* 停止**不是**运行失败：不显示错误码、不显示「运行失败」，改为如实说两件事——
  ①这条回答没有生成完、不能当作最终答案；②中断的只是本页接收，**服务端那次运行可能仍在继续**
  （运行记录里仍会有它，拿到 `run_id` 时给出深链）。措辞的唯一来源是
  `chat/runErrors.ts::runStoppedNotice`，行为判据见 `tests/test_frontend_chat_controls.py`。

**滚动跟随：只在用户本来就在底部时**

* 距底部 48px 以内视为「在底部」（阈值不是宽容，而是因为相邻两次布局之间 `scrollHeight`
  会因图片/SVG 延迟而变化）。用户一旦往上翻读旧内容就不再把他拽回底部，改为出现
  「回到底部」（`data-testid="chat-jump-bottom"`，仅当内容确实溢出时才显示）。
* 自己发消息 / 点建议问题 / 点「回到底部」视为**明确要看最新内容**，重新开始跟随
  （用户意图优先于当前位置）。判定是纯函数 `chat/scrollFollow.ts::isAtBottom`。
* **已知差异（记录，不在本页解决）**：后端目前只在结束时发 `answer.completed`，没有 token
  增量事件，所以答案是整段出现而不是逐字流式（思考步骤是逐步更新的）。要做到参考产品那样
  的逐字流式，需要后端先发增量事件。

**答案呈现：安全 Markdown 渲染 + 复制**

* 助手答案走 `components/wiki/markdown.ts` 的**安全渲染器**（源文本**先整体转义**、
  再插入渲染器自己写出的标签，因此可交给 `v-html`），支持标题 / 段落 / 有序无序列表 /
  引用 / 行内 code / **围栏代码块** / 表格 / 粗体，并把 `[1]` 这类引用标记渲染成 `.wkm-marker`。
  没有它时模型返回的表格与列表是原样一堆 `|` 和 `-`——大众 AI 应用的默认呈现是排版后的正文。
* **围栏代码块**（` ```lang … ``` ` → `<pre class="md-pre" data-lang="…">`）是**因为聊天页复用了
  这个渲染器才补的**：词条正文由服务端模板生成、语法是封闭集合、永远没有围栏；而**模型输出**会
  给出 ` ```sql ` 这类块。不识别它时三反引号会被当成行内 code 的分隔符，渲染成一串空的 `<code>`
  ——比不渲染更糟（这是本仓真实出现过的回归）。闭行长度必须 ≥ 开行，未闭合时取到文末而**不补**
  一个闭行；围栏内的内容同样先转义，因此 ` ```html ` 里的标签只是文本。代码块在聊天页有块级
  样式（等宽、横向滚动、右上角语言标记），长 SQL 换行会读不出结构。
* **安全边界**：`v-html` 只允许接 `renderMarkdown(...)` 的输出。模型输出是不可信文本，
  任何「直接把内容插进 DOM」的写法都是注入面（渲染器的测试里有一条 `<img onerror=…>`
  必须只以实体形式出现的判据）。用户气泡保持纯文本：用户敲什么就显示什么。
* **渲染只做排版，不改写正文**：数字、警示句（例如「以下证据包含未经核验的图片文字识别结果…」）
  与引用原文必须逐字保留；分割线上方的 quote 仍由引用卡片渲染，不参与这里的排版。
* **代码块各有一个复制按钮**（`chat/codeBlocks.ts`）：用户要的往往就是那段 SQL/命令，
  而消息级「复制」会把整段说明文字一起带走。按钮由**渲染之后**的纯函数插入
  （`decorateCodeBlocks`：只往渲染器写出的固定形状里插**常量**标记，代码正文一个字节都不动），
  点击用**事件委派**（按钮属于 `v-html` 的内容，重新渲染不需要重新绑），复制的是**这一块**的
  代码，结果直接写在按钮上（失败显警示色，与消息级复制同一套口径）。装饰**不改渲染器**：
  `wiki/markdown.ts` 是词条页与聊天页共用的安全渲染器，不该渗进聊天专用的界面关切。
* **复制**复制的是**原文**（Markdown 源文本），不是渲染后的 HTML（用户要的是能贴进别处的文字）。
  失败必须说出来：非安全上下文 / 剪贴板权限被拒时显示「复制失败（浏览器拒绝了剪贴板访问）：
  请手动选中文本复制。」，空内容显示「没有可复制的内容。」并且**不调用剪贴板**
  （避免覆盖用户已有的剪贴板内容）。实现与文案的唯一来源是 `chat/clipboard.ts`。

**重新生成**

* 只对**最后一条**回答开放（更早的回答被后来的对话取代，重跑它会让这段对话前后矛盾），
  且必须用**那条回答当时**的提问参数（模式、限定文件）重跑——参数在发送时记在那条用户消息上
  （`ChatMessage.request`）。用当前模式选择器里的值重跑会**变成另一个问题**，所以那不是
  「重新生成」，本页不提供。
* **历史会话回放不出这些参数**（`rebuildMessages` 只回放问题与回答，`runs` 里也没有模式）：
  原先一律**拒绝**，结果是**刷新之后重新生成/编辑两个按钮都不见了**——用真实浏览器打开旧会话
  才看出来（主流用户会直接当成 bug）。现在改成**有依据地兜底**：问题**原文**是可靠的、模式不是，
  于是用「问题原文 + `auto`」重跑，并把「参数是兜底的」显式返回（`assumed` + `note`），
  由外壳在输入框上方用 `data-testid="chat-rerun-notice"` **明确显示**「没有记录当时的模式与
  限定文件：本次按『自动判断』重跑，检索范围可能与你当时选的不同」。连问题原文都没有时才拒绝。
* **事件负载的形状必须两边对上**：模板写 `@regenerate="regenerate"` 时，Vue 把
  `emit('regenerate', { messageId })` 的**负载对象**整体传给处理器。第 9 轮处理器按裸 id 写
  （`messageId: string`）→ 永远匹配不到消息 →「重新生成」是个**静默空操作**，而静态判据只看
  「有没有调用」，构建与十几条判据全都通过；只有真的用浏览器点一下才发现（点完什么都不发生）。
  现在处理器读 `payload.messageId`，判据也钉住这个形状。
* 旧回答在**原位**被替换（正文/思考/表格/引用/核验/停止与失败标记一并清空后再跑），
  但那一次**运行**仍留在运行记录里——这里不删任何服务端数据。
* **刷新后那条被替换的运行会再次出现**（会话历史是按 run 回放的：一个 run 一条问答，
  `GET /v1/sessions/{id}` 的载荷只有 `question/answer/status/...`，**没有**「被谁取代」的标记）。
  所以「同一问出现两条」是如实回放，不是重复写入。**刻意不做「相邻同题自动折叠」**：那会把
  「用户就是想对同一个问题再跑一次」（数据更新后重跑，正是这个功能的用途）误当成重复而藏起来
  ——宁可在按钮提示里把这件事说清（`title` 已写明），也不猜。要真正区分二者需要服务端记录
  「这次运行取代了哪一次」，属后端改动。
* `send` 与 `regenerate` 共用**同一条**运行路径（`runInto`）：停止生成、错误码、证据图、
  置信度的处理只能有一处，否则停止按钮对新生成的那次会不生效。

**编辑已发问题**

* 只允许编辑**最后一条**提问，且必须沿用**当时**的参数（模式、限定文件）——与「重新生成」
  同一套判定（`chat/regenerate.ts::editSource`），按钮的显示条件与外壳的动作同源。
  更早的提问不允许原位替换：后面的对话是建立在它之上的，改掉会让整段历史前后矛盾；
  页面给出的替代做法是**直接重新提问**，而不是默默截断历史。
* 编辑器就地在气泡位置展开（输入框 + 「取消」+「重新提问（Ctrl/⌘+Enter）」），旁边**如实写出
  「这次会按什么重问」**：模式标签与当时选定的文件数。单 Enter 是换行（问题是多行的），
  Esc 取消。
* 提交后：改写那条提问的文本与它记录的 `request`（**编辑之后这条提问在本会话内就有参数了**，
  再次编辑/重新生成不必再兜底），**原位**清空并重跑它的回答（与「重新生成」共用 `resetAnswer`
  与 `runInto`）。旧回答被替换，那次运行仍留在运行记录里。
* 历史会话回放没有参数时与重新生成**同一套兜底**（问题原文 + `auto`，并把兜底这件事显示出来）；
  只有这一问没有对应回答时才如实拒绝。
* **提交被拒时不许静默丢掉用户刚写的内容**：编辑器的提交会被二次校验（目标消息可能刚被重新加载
  而不在了），此前一旦校验不过就 `cancelEdit()`——**编辑器一闭、什么也没发生**，用户写的问题就
  没了（与「重新生成是静默空操作」同一类问题，只是路径不同）。现在：编辑器**保持打开**、把原因
  显示在 `data-testid="chat-edit-error"`，用户可以直接改或取消；外壳侧任何绕过它的拒绝路径也走
  提示通道说出原因。空内容时不提交（提交键本就是禁用态，没有内容会丢）。

**键盘与失败重试**

* **输入法合成期间的按键不能当快捷键**（中文用户最常踩的一类）：输入框里按 **Enter 选字**
  不能被当成「发送」（半句话直接发出去）、编辑框里按 **Esc 取消候选**不能被当成「取消编辑」、
  全局的 **Esc（＝停止生成）** 更不能把正在跑的那次运行误停。判定同时看 `event.isComposing`
  与 `event.keyCode === 229`（部分浏览器/输入法只给后者），唯一来源是 `chat/ime.ts::isComposingKey`。
  **顺序有硬约束：先判合成、再 `preventDefault`**——对「选字用的 Enter」调 `preventDefault`
  会打断输入法自身的候选提交，所以输入框不再用 `@keydown.enter.exact.prevent`（`.prevent`
  会先于任何判断执行），改成 `@keydown="onComposerKeydown"` 由处理器自己判。判据里钉了顺序。
* **快捷键提示按平台说话**：`Ctrl/⌘+K` 的处理器**两个修饰键都收**，但提示不能写死——macOS 上
  显示 `Ctrl K` 就是让用户按一个不管用的键。文案与探测的唯一来源是 `chat/shortcut.ts`
  （`newChatShortcutLabel` / `editSubmitShortcutLabel` + `currentPlatformBlob`），侧边栏徽标、
  输入框下的提示行、编辑提交按钮三处都走它。探测同时看 `navigator.userAgentData.platform`、
  `navigator.platform`、`navigator.userAgent`（只看一个会在某些浏览器上判错）。
  **判不出来就当非 Mac**（默认 `Ctrl K`）：宁可让 Mac 用户多看到一个 Ctrl（他按 ⌘ 照样生效），
  也不要在 Windows 上显示一个按不出来的 ⌘。
* **Esc = 停止生成**（主流 AI 应用最常用的中断方式），只在**正在生成**且**没有在编辑提问**时
  生效；编辑框自己的 Esc 是「取消编辑」。两个状态互斥（生成中不允许编辑），代码里仍各判一次，
  以免将来松绑后互相抢。全局监听在卸载时移除。
* **停止必须覆盖「建连接」那一段**：`fetch()` 在建立起连接前被 abort 时会**自己**拒绝
  （浏览器给的是 `signal is aborted without reason`），根本不进读流的 try/catch——只包读流的话，
  刚点发送就点停止会被报成**运行失败**并把那句英文原文当原因显示（浏览器实测抓到过）。
  所以 `streamChat` 对 fetch 那一步也要把「signal 已 abort」翻译成 `ChatAbortedError`；
  与此同时**真正的网络错误必须原样抛出**，不许被翻译成「用户停止」（两条都有判据钉住）。
* **打开对话即聚焦输入框**：省掉一次点击。
* 失败按钮分两种说辞：**跑过一次运行**（有 `run_id` 或终态，含服务端失败）→「重新生成」；
  **请求根本没跑起来**（网络失败、后端未启动，一个事件都没收到）→「重试」。把「重试」写成
  「重新生成」会让用户以为刚才已经有过一条回答。判定是 `chat/regenerate.ts::regenerateLabel`。
* **为什么不做逐字流式（记录一次有意的取舍）**：后端在生成之后还要**校验并可能改写**答案
  （例如含机器识别文字的数字断言会被替换成证据原文转录），逐字流式会把**随后会被推翻的文本**
  先呈现给用户，与本仓库「不把未经核验的内容当答案」的纪律冲突。要做逐字流式，需要后端先给出
  增量事件并明确「草稿 / 最终」两态，属独立改动，不能只在前端拼。当前形态是「思考步骤逐步更新、
  答案整段出现」。

**错误信封只解码一次（四种形状）**

* 所有非 2xx 路径都走 `client.ts::apiError` → **纯函数** `decodeErrorBody(body, status, name)`，
  它把四种信封形状都落到「有一条能显示的消息 + 一个能对照日志的码」：
  `{"detail":{"error_code":"…"}}`（契约形状，`details` 一并带出）、字符串 detail、
  FastAPI 自己的 422 数组（码记 `VALIDATION_ERROR`，`loc` 里的 `body` 前缀剥掉）、
  以及**空体/非 JSON**（回落到 `HTTP_<status>`，消息里带上请求名与状态码）。
* 此前这段解码被**手抄了三份**（`streamChat` / `modelConfig` / `testModelConfig`），三份行为各不
  相同：聊天那份遇到契约形状会把整段 JSON 当消息显示、并且**丢掉 error_code**（用户看到一坨
  JSON 却查不到码）；模型检测那份一律把码写成 `HTTP_<status>`，让「按码翻译」的措辞表失效。
  现在 `res.json()` 只出现在成功路径与该解码器里——判据直接钉「`if (!res.ok…)` 块里不许自己
  解析错误体」（`getRun` 那种按状态码映射 `RUN_NOT_FOUND` 的写法不算手抄，它不解析信封）。
* 聊天把码带到界面：抛错路径现在会设 `assistant.error = e.errorCode`，消息卡片因此显示
  「错误码：X」（此前抛出的错误只有 message，码在传输层就丢了）。
* 「**没有开始运行**」与「运行失败」是两件事：前者服务端在开始运行前就拒了（或请求压根没发出去），
  运行记录里**不会有**它，因此也没有可点的运行记录链接。措辞的唯一来源是
  `chat/runErrors.ts::runNotStartedText`：已知码走已有措辞表（上传/权限那张与字段/文档选择那张
  **各归各的界面所有**，这里只查询、不重抄），无码则如实说是网络/服务未启动——不把没到服务端的
  请求说成「服务端拒绝」。

**证据图：把「没有证据」与「没读出来」分开**

* 证据区有三种互不相同的状态，各有各的说法（`components/chat/evidenceState.ts` 是唯一来源）：
  **加载中**（且还没有任何节点时才说话）、**确实没有证据**（`loaded` 且 0 节点：例如被澄清、
  证据不足而拒绝作答）、**没读出来**（`failed`）。
* 失败态**必须**说清「因此无法确认这次运行有没有证据」，并带出原始原因（含服务端错误码）
  与一个**重试**入口（`data-testid="graph-evidence-retry"`）。此前 `getEvidence()` 的失败被
  `catch { /* 证据图不可用不阻断 */ }` **静默吞掉**（本次运行与历史回放两处），证据区只剩一张
  0 节点的空图——用户分不清「本来就没有」与「没读出来」。把缺口显示成结论就是伪造事实。
* 0 节点**只有**在确实加载成功时才说「没有产生证据」。
* 本次运行与历史回放共用**一个** `loadEvidence`（只有一处 `getEvidence(` 调用点）：
  失败处理、状态归零、竞态校验都只有一份。历史路径必须显式传 `forSession`，否则
  「写 graph 前重新校验会话归属」这道防串台校验是可选的就等于没有。
* 切换会话 / 开始新一轮时先**归零**证据状态：否则上一段的「没读出来 / 没有证据」提示会留在
  屏幕上，说的却是另一个会话或另一轮的事。

**失败必须给出出路：会话列表与运行记录是同一条纪律**

* 侧边栏的会话列表此前失败时**只有一句提示**，只能刷整页——与第 18 轮之前的运行记录同一个毛病。
  现在提示后面跟一个「重试」按钮（`data-testid="session-retry"`），调组合式函数的 `refresh`
  （它的契约是「失败只写 `error`、不抛异常」，所以重试失败会**更新那句提示**而不是静默），
  重试期间按钮换成「重试中…」以免连点。
* **这条失败路径本身没有端到端证据**：要让它失败就得让 `/v1/sessions` 出错（本机服务是好的，
  场景接口也不支持请求拦截），所以覆盖它的是接线判据 + 变异证明；浏览器侧只验证了**健康时不出现**
  这个按钮（没有假按钮）。这一点如实记在这里，不假装验证过。

**窄屏覆盖台账（哪些验过、哪些没验、以及为什么验不了）**

* **已验（390×844，元素可达性）**：`#/app`（☰ 38ms、抽屉开合、输入区可用）、`#/runs`
  （☰ 29ms、抽屉可开、列表照常渲染）、`#/wiki`（☰ 65ms、页面 2ms）、`#/`（「历史对话」68ms、
  主 CTA 1ms、无页面错误）；1280×800 下 ☰ **隐藏**、侧栏在流里。
  > **上述是 2026-11 上旬的实测记录，保留原样。** 2026-11-24 侧栏历史改版后（见
  > `CONVERSATION_HISTORY_DESIGN.md` §2.3），「列表照常渲染」应读作「**入口按钮**照常渲染」——
  > 会话列表已收进按钮后面的历史视图，首屏**故意**不渲染它；计时数字不再代表新形态。
* **未验**：`#/files`、`#/fields`、`#/model`、`#/dimensions`、`#/cad`、`#/authority`、`#/governance`
  的窄屏表现；**横向溢出**（任何页面）也没有实测。
* **为什么测不了溢出**：场景接口不提供 JS 求值，取不到 `scrollWidth/clientWidth`；截图虽然能拿到
  （`at_end: ["screenshot"]`，本轮拿到了 FieldsPage 的 203KB PNG），但**当前模型不能读图**
  （`read_image` 明确拒绝：no image input），所以「看起来有没有被挤坏」这条路也走不通。
  要下「界面已响应式」的结论，需要一次**带 JS 求值或人眼看图**的巡检。
* **一个已知风险但**不**改**：`FieldsPage` 是唯一用真 `<table>` 的页面，且没有 `overflow-x`
  容器——窄屏下可能撑破页面。**没有实测到溢出，就不动它**：宁可把它记为未知，也不做一次
  「看起来更安全」的投机改动（改了也没人能证明修好了什么）。

**窄屏：侧栏变成离屏抽屉（≤768px）**

* **先纠正一个说法**：第 45 轮我看「`chat-send` 在 390px 下可见」就写了「至少能正常提问」，
  这是把**可见**当成了**可用**——侧栏一直是固定的 `width: 240px; flex-shrink: 0` 且**没有任何
  窄屏规则**，390px 下主区只剩约 150px，读不了答案。
* 现在：≤768px 时侧栏改为**离屏抽屉**（`position: fixed` + `translateX(-100%)`，打开时 `is-open`），
  左上角固定一个 ☰（`data-testid="nav-toggle"`，带 `aria-expanded`），点遮罩
  （`data-testid="nav-backdrop"`）或**选中会话/新对话**后收起。抽屉写在 `SideNav.vue` 里，
  而**8 个页面共用同一个 SideNav**，所以一处改动全覆盖；顶栏让位统一在 `style.css` 的
  `@media (max-width: 768px)` 里处理（覆盖 `.topbar` / `.files-topbar` / `.wiki-top` / `.gov-topbar`，
  用 `html .topbar.topbar` 这种双写类名压过组件 scoped 样式和窄宽容器查询的 `padding` 简写）。
* **宽屏行为一点不变**：☰ 默认 `display: none`，抽屉规则全部写在 `@media (max-width: 768px)` 内。
* **实测**：390×844 下 ☰ 可见(38ms) → 初始是关的(3ms) → 点开后抽屉可见(1ms)+遮罩可见(1ms)
  → 点遮罩收起(31ms) → 输入区仍在(1ms)；运行记录页同样有 ☰ 且列表照常渲染（29/39/1/1ms）；
  1280×800 下 ☰ **隐藏**(35ms)、侧栏在流里、无遮罩、输入区正常(2ms)。

**同一个状态，两处必须同词（`ABSTAINED` 的教训）**

* 真实缺陷：`ABSTAINED` 在运行记录页写「拒答」，在聊天页却写「证据不足」。这不是措辞偏好——
  服务端把 `ABSTAINED` 当**状态**（系统选择不作答），「证据不足」是它**其中一个原因**
  （`error_code = INSUFFICIENT_EVIDENCE`）。把原因当状态说，用户在两处看到的是两件事。
* 现在状态 → 说法只在 `components/runs/runStatus.ts` 定义（`RUN_STATUS_TEXT` / `runStatusText` /
  `runStatusTone`），聊天页与运行记录页**都调它**；原因（`error_code`）另起一行原样显示，
  不揉进状态词里。`tests/test_frontend_run_status.py` 里有一条**跨语言判据**：从 `datamind/agent.py`
  扫出「服务端会出现的状态」，每个都必须在映射表里有说法，否则新增状态会在界面上裸奔。
* 运行记录详情新增「错误码」一行（`data-testid="run-error-code"`），数据来自它已经在抓的终态事件
  ——这样「拒答/失败」旁边永远有原因，与聊天页对齐（第 43 轮那条「审计面不该比聊天面少说」）。
* 实测（真实 `ABSTAINED` 运行 `run-d2f2345bf1354d2e`）：记录页详情出现错误码行（107ms）且内容为
  `INSUFFICIENT_EVIDENCE`（2ms）、行徽章写「拒答」（1ms）；回放同一会话时聊天页的状态行写「拒答」
  （122ms），且「证据不足」**不再出现**在该行（1ms）。
* ⚠️ 命名教训：这个「运行自身的错误码」和已有的「读取运行记录失败的错误码」是两个不同的东西，
  我第一版都叫 `detailErrorCode` → **`vite build` 报重复声明**（`tsc --noEmit` 不检查 `.vue`，
  又一次是构建兜住的），现已改名为 `runOwnErrorCode` 并在注释里写明两者区别。

**运行记录详情 = 审计面：事实 + 产出一并呈现**

* 详情显示四类内容：元信息（运行 ID / 置信度 / 会话归属）、**执行事实**（与聊天页同一批、
  同一个模块）、**查询**（SQL 代码块 + 行数 + 数据源，`data-testid="run-sql"`）、
  **引用**（编号 + 文档标题 + 页码；OCR 未核验的沿用 `citationHonesty.ts` 的标记，
  `data-testid="run-citations"`），最后是回答正文与「打开该会话」深链。
* 数据来源同上一节：`GET /v1/runs/{id}/events` 的终态事件（`GET /v1/runs/{id}` **没有**这些字段）。
* 一个「运行记录」看不出它跑了什么查询、引了哪些材料，是本页此前最不像审计的地方；
  数据本来就在手上，所以这里只是把它渲染出来，而不是再取一次。

**逐字流式（方案 B：先只在文档问答路线做）——前端已就绪，后端待接**

* **事件契约**（唯一形状，别的形状客户端一律忽略）：
  `{"event_type":"answer.delta","run_id":"run-…","output_summary":{"text_delta":"…"}}`
* **语义**：delta 是**未经校验**的草稿（答案生成后还要过校验/改写，所以流出来的不是最终答案）；
  **终态事件仍是唯一权威**（`answer.completed` / `abstained` / `clarification` / `run.failed`），
  **客户端可以完全不理会 delta 也不影响正确性**——这是「加了它不能改变今天任何行为」的前提。
* **前端已实现**：`chat/answerDraft.ts`（`deltaText` 只认上面那种事件、`appendDraft` 累加并有
  20000 字符上限且截断要如实说）+ `MainPage` 的 SSE 回调累加草稿/终态清掉 + `ChatPanel` 的草稿块
  （`data-testid="chat-draft"`，标题写明「生成中（未校验）」并给出「最终答案可能略有出入」的说明）。
  判据：`tests/test_frontend_answer_draft.py`（行为）+ `AnswerDraftWiringTests`（接线，含 5 个变异）。
* **后端待做**（在 `datamind/providers.py` / `rag_engine.py` / `agent.py`，属另一位写入者的文件，
  这里只写清做法，不代改）：
  1. `providers.py`：该路线的上游调用现在是 `"stream": False`（写死），改成流式并逐块解析上游 SSE；
  2. `rag_engine.py`：把 token 回调透传给 `sink`，每块发一次 `answer.delta`；
  3. `agent.py`：`sink` 里**直接转发** `answer.delta`，不要把它写进终态 `output_summary`。
* **验收**：有 delta 时聊天页出现 `chat-draft`（标注未校验），终态一到草稿消失、正文出现。
* **今天的验证**：单元 + 接线判据全绿；真实提问回归（RAG，3440ms）确认**没有 delta 时行为一点没变**
  （`chat-draft` 不出现、答案照常到达）。**delta 路径本身还没有端到端证据**（服务端不发这个事件，
  而场景接口不能伪造 SSE），这一点如实记下。

**答案的「执行事实」：跑过了 ≠ 语义验证过了**

* 服务端一直发这几个字段，而前端此前**一个都没读**：`sql_result.executed` /
  `semantically_verified` / `verification_contract` / `verification_reasons`
  （`sql_engine.semantic_verification` 的 docstring 写明「把『已执行』与『语义已验证』分开暴露，
  弱校验不产出强结论」，零售销售额问题要完整指标 AST 契约，其余问题只校验时间参数
  （`time_scope_only`）**不能**声称已验证），以及 `turns_used`
  （`agent.py`：「Honest, per-request count … never a default that pretends the model saw a
  transcript」）。
* 对一个问数应用来说，最坏的情况不是查不出来，而是**数字对了、指标口径错了**却显示成一切正常。
  所以回答下多了一行「执行事实」（`chat/answerFacts.ts`）：
  * `semantically_verified: true` → 「语义已校验（零售指标 AST 契约）」绿色；
  * `false` → 「语义未验证（…契约）」**警示色**，`title` 写清「执行成功但语义没验证」并给出原因
    （弱校验时是「只校验了时间范围，指标口径未验证」）；
  * 只说了 `executed` 而没有语义结论 → 「语义未校验」（**不**说成已验证）；
  * 字段缺失 → **什么都不显示**（不猜、不默认成通过）；不认识的契约名原样带出。
* 上文用量：`turns_used > 0` 就显示「使用上文 N 轮」（这本身就是证明，回放里也一样能看到）；
  `turns_used == 0` 只在**客户端确实带了上文**时才说「这次没有使用上文」并给出可能原因
  （工业核验/澄清这类不走向量生成的路径）——第一次提问没有上文，显示它是噪音。
* 实测两枝都对：强契约且验证通过的回答显示绿色「语义已校验」（回放里 603ms 即验）；弱契约
  （`time_scope_only`）的回答显示警示色「语义未验证（只校验了时间范围（弱校验））」。
* 同一行还带**数据来源与耗时**（同样是服务端在发、此前没读的字段）：SQL 回答显示
  「数据快照 …5c660cd1」（`source_snapshot_id`，完整 id 与「同一问题可能因快照不同而不同」写进
  `title`）；耗时**按路线给不同说法**——`sql_result.elapsed_ms` 是库执行时间（「查询耗时 8ms」），
  `rag_result.elapsed_ms` 是检索+生成时间（「回答耗时 3.4s」），工业走「核验耗时」；`0`/缺失/非法
  一律不显示（0ms 不是「很快」，是没记录）。
* **两个面用同一批措辞**：运行记录详情也显示同一批执行事实，且调用**同一个** `answerFacts.ts`
  （审计面不该比聊天面少说，措辞分叉就会两处说法不一致）。注意事实的**真来源是终态事件**：
  `GET /v1/runs/{id}` 只返回 `run_id/status/answer/confidence_level/conversation_id/时间/plan/versions`
  ——**没有** `sql_result`/`turns_used`（实测），所以详情要读 `GET /v1/runs/{id}/events`（聊天页
  「刷新后取回思考过程」用的同一个接口）；读事件失败**不等于**这条运行不存在，因此单独存错误并
  如实显示「读取失败（原因）」，不污染 `detailError`、也不显示成「没有这些事实」。
* **这些事实必须经得起刷新**：R41/R42 都一度只在**实时**路径记录它们，于是刷新后「使用上文 N 轮」
  「回答耗时」凭空消失（语义校验那几项因为随 `sql_result` 一起回来，反倒没受影响）。现在
  `rebuildMessages` 也把 `turns_used` 与 `rag_result.elapsed_ms` 带上——这两项回放接口里本来就有
  （与「澄清契约回放里没有」形成对比）。

**「需要澄清」：把服务端的槽位契约接上（一次补充直接完成）**

* 服务端在 `status == NEEDS_CLARIFICATION` 时新增四个键
  （`clarification_contract_version` / `clarification_missing_slots` / `clarification_candidates` /
  `clarification_slot_questions`，见 `api.py::_with_clarification_contract`），docstring 写明的意图
  就是「让前端能做『一次补充后直接完成』」；槽位契约的唯一实现在 `datamind/clarification.py`
  （五个槽位各带一句追问）。**在此之前前端一条都没接**：用户只看到「需要澄清」四个字与一段
  规则式话术，没有候选、没有补充入口——一个文档里写明要做、而界面从没做过的能力。
* 现在：回答下面渲染澄清块（缺项追问 + 候选值胶囊），点选后按「补充并重新提问」把
  **原问题 + 所选项**合成一条**新提问**发出，并**沿用那次运行的范围**
  （`chat/clarification.ts` 负责解析契约与拼句；`MainPage::clarify` 负责发送）。
  实测请求体：`{"question":"退款情况怎么样？（补充：退款金额）","mode":"sql",
  "scope":{"database_sources":["demo_retail"]},"history":[{"role":"user",…},{"role":"assistant",
  "content":"请确认要查询退款金额，还是退款笔数？"}],"conversation_id":…}`——原始范围、原问题、
  澄清问句（作为上文）三样都在。
* **只有真拿到契约才显示入口**：会话回放（`/v1/sessions/{id}/results`）里**没有**这四个键
  （实测：状态是 `NEEDS_CLARIFICATION` 但键为空），所以历史里的澄清轮次只保留原文——
  界面不许凭答案文本猜「缺哪个槽位」，那是编造。服务端没给候选值时也只说明「请自己写」，不造候选。
* 拼句按**服务端给的槽位顺序**（与用户点选先后、对象键顺序无关）；没有选中项时不加括号。

**问数范围的两层：界面六个选项 ≠ 服务端四个 mode**

* 服务端契约（`GET /openapi.json`，`ChatRequest.mode`）只有 `auto` / `sql` / `rag` / `industrial`
  四个；界面给用户**六个**选项，多出的「零售问数 / Chinook 音乐库 / 工业问数（模型）」区别在
  **scope**：前两者都发 `mode: 'sql'`，只是 `database_sources` 不同（`MainPage::buildPayload`）。
  实测抓到的请求体：深链 `?mode=retail` → `{"mode":"sql","scope":{"database_sources":["demo_retail"]}}`；
  `?mode=rag` → `{"mode":"rag","scope":{"document_collections":["demo_kb"]}}`。
* **取值与标签的唯一来源是 `chat/modes.ts`**，并且判据要求**每个界面取值都在 `buildPayload` 里有映射**
  ——漏一个的后果不是报错，而是用户选了它、服务端却收到 `auto`，界面与实际悄悄不一致。
* **深链带来的范围必须落到控件上**：`?q=…&mode=retail` 会自动提问，若不同步 `mode`，输入框旁
  仍显示「自动判断」——界面写一套、实际发另一套。现在外壳把 `?mode=` 传给 `ChatPanel`
  （`requestedMode`），只认界面取值；未知取值不写控件（`buildPayload` 的 `default` 反正退回 `auto`）。
  验证方式很直接：深链进来后再问一句，**第二问的请求体仍是 `demo_retail`**（修复前会变成 `auto`）。

**限定文件（document_refs）：契约与筛选**

* **选中即锁定问数范围**：选了文件就把模式选择框禁用（`title` 说明「本次按文档问答提交」），
  提交时**强制 `mode: 'rag'`** 并带上 `scope.document_refs`。真实抓到的请求体（浏览器网络证据）：
  `{"question":…,"mode":"rag","scope":{"document_refs":[{"document_id":"doc-136d04d4a8da",
  "document_version":1,"source_sha256":"f6bd0fa7…","parser_version":"pdf-ocr-0.6"}]},"conversation_id":…}`
  ——**三件版本钉住信息一个都不能少**（问到旧版本比问不到更糟），这条契约由
  `chat/documentSelection.ts` 与判据守着。
* **不可选的文件要说清原因**：不可入库的文档渲染成禁用行并写出为什么（实测「解析未产出可入库的块」），
  而不是从列表里消失。
* **筛选是诚实的**：`GET /v1/documents` **一次返回全部**（实测 29 份），所以选择器里的本地筛选
  「筛完没有结果」＝真的没有匹配（不像**分页**的运行记录页——那里至今没加本地筛选，因为本地筛选
  必须额外声明「只在已加载里筛」）。筛选框在菜单头部（`data-testid="chat-doc-filter"`），
  匹配标题 / `document_id` / origin，大小写不敏感；筛不到时给出明确说明
  （`chat-doc-no-match`）；**被筛掉但已选中的文件会单独说明**（`chat-doc-hidden-selected`：
  「选择没有取消，本次仍会带上」）——筛选只影响显示，绝不碰选择。
* 建议问题（chips）会先 `clearDocs()`：点了「销售额前三」却仍只查文件是错的。

**运行记录详情：深链指向的运行不在当前页时也要能看**

* 详情面板是渲染在**列表行内部**的（`v-if="selectedId === r.run_id"`，为了「展开在那一行下方」）。
  于是当选中的运行**不在已加载的那一页**时——或者根本不存在时——页面上**什么都不显示**：
  没有详情、没有错误、没有任何说明（一个 3 小时前的旧运行正好在第一页之外，点过去就是空白）。
* 修法：`runs/offPageSelection.ts` 判断「选中项是否不在已加载行里」，是则**追加一条合成行**
  （`__offPage`），详情照旧渲染在它下面；合成行标注「不在当前页」并给一句说明。两种情形因此都
  可见：运行存在 → 正常显示详情；运行不存在 → 显示那句已经写好的「该运行记录不存在」
  （且 `RUN_NOT_FOUND` **不给重试**，见第 18 轮的决策表）。
* 合成行在拿不到详情时**不编问题文本**，用一句说明顶上（`OFF_PAGE_QUESTION`）。

**地址栏 = 当前会话（状态 vs 一次性命令）**

* 当前对话**就是**地址的一部分：`#/app?session=<sess-id>`。大众 AI 应用都这样（ChatGPT
  `/c/<id>`），因为「复制地址栏就能把这段对话发给别人」是最常用的一次分享动作。
* 会话一变就同步进地址（`chat/sessionUrl.ts` 的 `sessionRoute` / `needsSessionNavigation`），
  于是 URL **永不过期**：刷新回到同一段对话，而不是丢掉它。此前是「深链消费一次就把整个 query
  清成 `/app`」，理由是「不想让深链在刷新后劫持用户手动切走的会话」——让 URL 一直等于当前会话
  才是那个担心的正确解法。
* 由此 query 分两类，处理方式不同：**状态**（`session`）跟着会话走、必须保留；
  **命令**（`q` / `mode` / `panel`）执行一次就清掉，否则刷新会重放那次提问。
* 只在**确实不一致**时导航：`router.replace` 是写操作（进历史栈、触发守卫），地址已经正确
  还写一次既浪费，又可能把正在处理的 `?q=` 命令参数提前抹掉。
* 运行记录里的「会话 xxxxxxxx」入口用的就是这条深链（`/#/app?session=…`），
  而 `/#/runs?run=<run_id>` 是它的反向入口。

**多轮上文（`history`）**

* 追问必须带上文：`POST /v1/chat/stream` 早就接受 `history`（`api.py::_chat_kwargs` →
  `sql_engine.normalize_history`），但前端此前**从不发送**它——「那 2024 年呢？」这种追问等于在真空里问。
* 组装规则的唯一来源是 `components/chat/history.ts`，与 `sql_engine.py` 的常量**逐条对齐**
  （20 条 / 单条 2000 字符 / 合计 8000 字符），并且**只带完整且正常的问答对**：失败、用户停止、
  空正文的回答，以及没有对应问题的孤立回答都不进上文（它们的内容是错误提示或半截话，
  当上下文只会污染模型）。这是**语义**取舍，不是契约要求。
* 超限时**由客户端裁剪**（契约如此规定：服务端对超限直接拒绝，不截断也不静默降级），策略是
  **保最新**、**整对地收**（宁可少带一对，也不带出「有回答没提问」的残缺上下文）。
  裁剪结果要**如实说明**（`historyNotice` → 输入框上方的 `data-testid="chat-history-notice"`）：
  「本次只带了最近 N 条上文；更早的 M 条因长度上限没有带上（这部分内容本次回答看不到）」。
  没有裁剪时**不显示**（不制造噪音）。
* 本次这一轮必须排除（问题作为 `question` 单独发送），否则同一个问题会既在 `question` 里、
  又出现在上文里。
* 判据是**跨语言**的：前端真实组装出的每一份 `history` 都交给服务端的 `history_error()`，
  必须条条通过——只比对常量不够，形状 / 角色 / 空白内容都会被服务端拒。

**消息时间：两个时钟必须说清来源**

* 每条回答下面给一个时间（今天只显示 `HH:MM`，今年 `MM-DD HH:MM`，更早带年份）。
  此前这里什么都没有：回答下面只有「置信度 + run id」。
* **来源不同，必须标出来**（`chat/messageTime.ts`）：回放出来的历史消息带服务端的
  `started_at`——权威，用它的（`title` 写「服务端记录的这次运行开始时间」）；**实时**跑出来的
  消息服务端**没有**返回时间（`FinalResult` 里没有时间字段），只能用浏览器本机时钟，
  这时 `title` 必须写「本机记录的提问时间（服务端未返回时间，可能与服务端略有差异）」。
  两个时钟混在一起而不标注，等于伪造时间。
* 每次**真正发起**一次运行（新提问 / 重新生成 / 编辑重跑）都重新盖时间，并**清掉旧的
  `startedAt`**——那是上一次运行的时间，留着就是错的。没有可用时间时**什么都不显示**。

**场景驱动纪律（给下一位用浏览器验证的人）**

* **重复元素的选择器必须收窄**：`[data-testid='xxx']` 命中多行时 Playwright 的严格模式会直接
  拒绝（本会话连着几轮踩到：会话行、运行行、角标、消息时间）。行级前缀（`.sess-row.is-active …`）
  或 `:first-child` 之类要写在选择器里，别指望取第一个。
* **异步动作之后要等它落定再下结论**：请求还在飞时抓下来的快照会让人误判成「功能没生效」
  （本会话因此错过两次结论，见下方流水里「更正」两处）。
* **同一个方法名可能存在于多个判据类里**：用文本替换往判据文件里插方法时，`def test_the_…` 这种
  锚点在文件里往往**不止一处**，`replace(..., 1)` 会插到**第一个**匹配处（本轮就把两条运行记录判据
  插进了 `EvidenceLinkWiringTests`，报错信息里的类名才是线索）。插方法请按**类边界**定位
  （先找 `class X`，再在它的范围里找锚点），插完立刻跑一次该类。
* **别用「页面导航」验会话内状态**：同一个 tab 里 `goto` 到同源 URL，Chrome 会**自己把表单值恢复**回来
  ——本轮我用「填字 → `goto` 同 URL → 输入框里还有字」去验草稿，两次都是**通过**的，但那条证据
  **不能证明我自己的草稿模块在工作**：把 URL 换成**另一个会话**（B）时，输入框里仍然是 A 里打的那句话，
  说明那是浏览器的表单恢复。要验「按会话隔离的草稿」，必须走**会话内切换**（点侧栏行，不发生导航），
  那才是只有我们自己的代码能产生的结果。
  ✅ **已按这个方式验完（第 49 轮，10 步全过，3794ms）**：发一问建出会话 A（URL `?session=sess-e1c9c468…`）
  → 在 A 里写草稿并等 800ms 落盘 → 点 `.sess-row:not(.is-active) >> nth=0` 切到 B
  （URL `?session=sess-5ca21618…`）→ **B 的输入框是空的**（`:placeholder-shown` 可见，2ms，说明 A 的草稿
  没有串到 B）→ 点 `[data-testid='session-row'][title*='甲测试一问']` 回 A → **A 的草稿回来了**
  （`:not(:placeholder-shown)` 可见，1ms）。全程**没有页面导航**，所以浏览器的表单恢复解释不了这个结果：
  只有我们自己的草稿模块能既把 A 的话放回 A、又不让它出现在 B。
* **`textarea:placeholder-shown` 是「输入框空不空」的可断言信号**：场景接口没有 JS 求值，取不到
  `textarea.value`；但 `:placeholder-shown`（空 → 占位符可见）与 `:not(:placeholder-shown)`（有内容）
  都是标准 CSS 状态，Playwright 直接支持。要验「草稿被恢复/输入框被清空」，用它们而不是去读值。
* **会话行有 `data-testid="session-row"`，且行是可重复的**：Playwright 的 `>> nth=N`
  （例如 `[data-testid='session-row'] >> nth=1`）可以精确定位第 N 行；
  `:has-text(...)` 在会话行上经常命中多行（问题文本会重复出现）而触发严格模式失败。
* **图标按钮必须有可读名字**：☰、⋯、■/↑ 这类只靠符号表达的按钮，读屏只能念出「按钮」。
  `tests/test_frontend_a11y_labels.py` 机械盯着：`<button>` 去掉子元素标签后**可见文本里没有
  字母/数字/汉字**（或纯图标）时，必须有 `aria-label`（含 `:aria-label`）或 `title`（含 `:title`）；
  有文字的按钮**不**要求额外 label（否则判据会变成噪音）。**本轮实测**：全仓库 **135 个按钮、
  其中 9 个是图标按钮，全部有 label**（含第 46 轮我自己加的 ☰）。
  ⚠️ 判据自带**反空转**（按钮数 > 80、图标按钮数 > 4）——第一版扫描只认「单行、内容 ≤4 字符」的
  按钮，会漏掉 `<span>`/`<svg>` 里包着图标的写法，那种「0 问题」是**假的**；现在用深度感知取出
  `<button>` 内部再剥标签，才敢说这句话。
* **纯规则模块必须被接上，导出也不许「写完忘了用」**：`components/{chat,runs}/*.ts` 这一层是
  「能力写好了、入口忘了接」的高发区（第 19/29/40/41 轮各一次）。现在有 `tests/test_frontend_module_wiring.py`
  机械盯着：①没有**孤儿模块**（没人 import）；②没有**死导出**（全仓库都没引用过，含本文件内部）。
  两条都带反空转断言（模块数 > 10、导出数 > 40）与变异证明。
  ⚠️ **两条假警报教训写进了判据注释**：按「文件里出现过这个名字」扫会漏掉
  `import ... from '../components/chat/x'` 这类路径（本轮一次报出 4 个假孤儿）；按「排除自己文件」
  扫会把**同文件内部在用**的导出全报成死代码（本轮一次报出 **57 个**假死导出）。判定必须
  ①只看真正的 import 语句、②把模块自己也算进引用范围、③剥离声明行时**把名字也去掉**
  （否则声明行自己贡献一次引用，死导出永远抓不到——这一条是被本判据的变异测试抓出来的）。
* **「被赋值」不算「被使用」**：`export const X = f()` 但没人读 `X`，就是死代码。写判据的 fixture 时
  我连着两版把这种情况当成「内部在用」，报错的是 fixture 不是判据。
* **`data-testid` 放在 `v-for` 里就不是唯一的**：`run-fact`（每条事实一个 span）、`run-row`
  （每行一个）这类 testid 在严格模式下会「命中 N 个」而**直接失败**。要么断言时用类名 +
  `:has-text(...)`（如 `.d-fact.is-ok:has-text('语义已校验')`），要么只在单例元素上用 testid。
  这一点在三轮里栽了三次，写在这里以免再来一次。
* **重复行用深链，不要点行**：`[data-testid='run-row']:first-of-type` 这类选择器在
  「每行一个按钮」的结构下会命中**全部 30 行**（严格模式直接报错）。运行记录要打开某一条，
  直接用 `#/runs?run=<id>`（第 4/27/37 轮的深链契约本来就是为这个存在的）。
* **场景接口只能填字面量**：超过 ~2000 字的输入无法可靠地逐字输入，这类路径的端到端验证
  需要别的办法（目前靠纯函数判据 + 接线判据覆盖）。
* **抓包预算偏向「先发生的事件」**：调试某个**后发生**的请求时不要把预算调得很小（本轮想省输出，
  把预算压到 8KB，结果保留下来的是首屏那几个请求，真正要看的 `offset=30` 被丢掉了，
  等于白跑一次）。需要**晚事件**时就用宽预算（或只抓 DOM 再数元素），
  想省输出应当靠「只选需要的字段」而不是压小预算。

**提问长度预算：别让用户撞服务端的 422**

* 服务端契约：`datamind/api.py` 的 `ChatRequest.question = Field(min_length=1, max_length=2000)`，
  超过直接 422。而「贴一段工序记录再问」是这类应用最常见的用法——用户不该看到一次模糊的
  「运行失败」，而该看到「你贴的内容太长了」。
* 上限常量 `chat/inputBudget.ts::QUESTION_MAX_CHARS` 与**服务端逐字一致**（判据跨语言比对
  `ChatRequest` 的 `max_length`）：漂移的后果正是「前端以为能发、服务端拒收」。
* **不做静默截断**：给输入框加 `maxlength` 会让浏览器**悄悄吃掉**粘贴内容的后半段，用户以为
  问题完整发出去了。这里宁可**拒发并说清**（`没有发出这次请求：…上限 2000 字，当前 N 字
  （超出 M 字）。请删减后再发送。`），原文留在输入框里让用户自己删。
* **四处一起管**（凡是要发出一条提问的路径都要判）：
  * 输入框**实时**显示预算（`data-testid="chat-budget"`，接近上限才出现，正常时一个字都不显示）、
    `submit()` **拒发**（不只靠按钮状态）、发送键超限时禁用并给出原因的 `title`；
  * 推荐问题与深链 `#/app?q=…` 不经过输入框，由 `MainPage.send()` 用**同一份判据**兜住；
  * **编辑已发问题也是一次提问**：编辑框同样实时显示预算（`data-testid="chat-edit-budget"`）、
    `commitEdit()` 超限时**保持编辑器打开**并显示原因（与「被拒时不许静默丢掉用户写的内容」
    同一条纪律），`MainPage.editQuestion()` 再兜一次——第 31 轮只补了 `send` 那条，
    编辑框当时能**绕过**长度预算。
* **限定文件同样有服务端上限**（`Scope.document_refs` 是 `min_length=1, max_length=8`）：
  选择器里的 `MAX_SELECTED_DOCUMENTS` 必须与它一致，判据**跨语言比对**（此前它只是硬编码在
  `.vue` 里、注释提到服务端；服务器一改就会变成「选到上限+1 直接 422」）。

**新建会话失败：不许留下「假的新对话」**

* 「新对话」（Ctrl/⌘+K 或侧边栏按钮）会**真的在服务端建一个会话**再切过去。建会话失败时
  （接口未就绪/网络）**不能只把本地消息清空**：那样屏幕是空的、`activeId` 还是旧会话，
  用户的下一个问题会**悄悄落进旧会话**——而且从多轮上文接通之后，那个问题还会带着旧对话的
  上文去问（用户以为在开新话题，实际接着旧话题）。现在的做法是**回到原来的会话**
  （`sessionId` 复原 + `showTranscript` 重放）并如实说明失败原因。
* 成功时清掉上一次「参数是兜底的」说明（那条说明只对上一次重跑有效）。
**输入草稿：按会话隔离**

* 输入框里的内容按**会话**存放（`components/chat/draft.ts` 是唯一来源），切走再回来时还在。
  此前它是纯组件内状态：点一下侧边栏的另一个会话，正在写的那段问题就没了——写了一半的长问题
  很常见（尤其要贴一段工序/批次描述时）。大众 AI 应用的常规行为是每个会话各存各的草稿。
* 没有活动会话时用 `new` 这一格（多个「新对话」共享同一份草稿）。键名会**净化**（只留字母
  数字与 `-_.`）并截断到 64 字符，会话标识再离谱也不会撑坏键。
* **只有空白等于没有草稿**：此时**删除**键，而不是存一个空串（否则存储被一堆空键占着，
  「有没有草稿」这件事也变得不可读）。发送成功后立刻清掉该会话的草稿，否则下次回到这个会话
  输入框里会又冒出已发送的问题。
* 落盘时机：输入时**防抖 400ms**（逐键写太浪费，只在切换时写又会丢掉直接关标签页的情况），
  切换会话时**先按旧键存、再读新键**（顺序反了就会丢掉刚写的那段），卸载前再 flush 一次。
* 存储不可用（隐私模式/沙箱）时读/写/清都不抛：读不出来当没有草稿，写不进去不影响本次输入——
  与 `useSessions`/`useModelAccess` 对 localStorage 的口径一致。

**整理为知识词条**：回答没有 `run_id` 时不提供该动作并写清原因；整理只生成候选版本，
不自动发布、也不改动原来的问答。

---

## 9. 如何验证

### 8.1 类型检查与构建（在 `frontend/` 下执行）

```bash
cd frontend
npx tsc --noEmit          # 类型检查，不产出文件
npm run deploy            # vite build --outDir ../web/vue --emptyOutDir，产出后端使用的页面
```

`tsc` 必须零错误；`npm run deploy` 成功后由后端从根路径提供页面（产物在 `web/vue/`）。

### 8.2 后端契约测试（在仓库根目录执行）

`scripts/test_isolated.py` 用 `--pattern`（`unittest discover` 的 glob）选择用例，例如：

```bash
# 前端服务/卫生相关
.venv/bin/python scripts/test_isolated.py --pattern 'test_*frontend*.py'

# 六视图对应的后端契约（按需各跑一条）
.venv/bin/python scripts/test_isolated.py --pattern 'test_model_config_api.py'
.venv/bin/python scripts/test_isolated.py --pattern 'test_document_fields.py'
.venv/bin/python scripts/test_isolated.py --pattern 'test_source_authority.py'
.venv/bin/python scripts/test_isolated.py --pattern 'test_cad_reviews.py'
.venv/bin/python scripts/test_isolated.py --pattern 'test_cad_dimensions.py'
.venv/bin/python scripts/test_isolated.py --pattern 'test_upload_pipeline.py'
```

注意：`scripts/test_isolated.py` 每次运行都会覆写 `reports/latest_regression.json`，
带 `--pattern` 的**专项**运行不能当作全量回归结果；发布成绩必须用最后一次无参数全量运行
的记录。

### 8.3 打开六个路由

启动服务后（`bash scripts/start_local.sh --background`），在浏览器中逐页核对：

```
http://127.0.0.1:8000/#/model
http://127.0.0.1:8000/#/fields
http://127.0.0.1:8000/#/authority
http://127.0.0.1:8000/#/cad
http://127.0.0.1:8000/#/dimensions
http://127.0.0.1:8000/#/files
```

验收时至少确认两件事：**每个页面在 403 / 401 / 422（含无 `error_code` 的框架 422）下都给出
可读解释**，以及**每页 §「本页拒绝夸大的地方」的每一条都能在界面上找到对应的限定语**。
