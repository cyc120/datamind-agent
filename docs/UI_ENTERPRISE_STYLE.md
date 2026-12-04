# 功能页面展示规范（企业级信息层级）

本文是「功能页面展示」这一条工作线的规范来源：**什么样的信息放哪里、用什么色、
什么该收起**。它不是设计稿，而是一组可核对的判据——每一条都能在源码里指到具体类名，
也都能在浏览器里用 DOM 断言验证（如「同一句话在全页只出现一次」）。

适用范围：站内功能页（问数与问答 `/app`、运行记录 `/runs`、模型接入 `/model`、
数据治理 `/governance`、我的文件 `/files`、知识图谱 `/wiki`）。落地页 `/` 与词条深链
另有其排版语汇，不在本文范围内。

---

## 0. 问题定义

「杂乱」不是颜色不好看，而是**层级缺失 + 同一信息重复出现**。以整理前的「我的文件」页为实测样本：

| 症状 | 整理前的实测 |
| --- | --- |
| 同一句话逐行复制 | 页级「未复核前不会出现在可检索文档中」在 5 条记录上各渲染一次 = **全页 6 次** |
| 标题与正文同权 | 页标题、区块标题、字段标签、警示文字，几乎都在 13–15px 同一档 |
| 规则当状态反复出现 | 上传后缀/体积/批量上限等**规则**，以 5 条bullet 常驻在正文顶部 |
| 免责说明占正文位 | 3 行「重试/取消」说明常驻在列表末尾 |
| 饱和色块过多 | 状态徽标、扩展名标签、筛选按钮全部是饱和蓝底白字，一屏十几个高饱和块 |
| 控件无结构 | 筛选区是一条 `label + 控件` 水平流，宽窄参差、无分组 |

**判据**：整理后，页级闸门说明在渲染后的 DOM 里出现 **1** 次；
KPI 数字比正文大 **≥ 6px**；区块标题带左侧色条；规则与免责说明默认收起。

---

## 1. 信息层级（一屏四层）

```
① 页面头   页面标题(深色 16/600) + 一句话定位(12.5 muted) + 主操作(蓝底 8px 圆角)
② 概览     KPI 卡（数字 24/600 tabular）—— 一眼回答「多少、等我做什么、能不能问、处理器在不在」
③ 操作     上传/筛选等功能区（浅底卡片 + 标签在上、控件在下）
④ 明细     记录列表（主行只放身份与状态；证据字段压成带标签的元信息条；警示单独成行）
```

每条记录展开后才出现**深度证据**（契约字段、解析分析、复核记录）。

**为什么把「诚实说明」收起来不算隐瞒**：收起的只是**规则**（能传什么、限制是多少）
和**流程说明**（重试/取消不存在）。任何**关于当前这条记录的事实**——状态、能否检索、
索引三态、被拒原因、处理器未运行——仍然常驻、逐条渲染，一个都没有少。
规则会展开、被拒文件会逐条给出理由，所以收起不等于隐藏。

---

## 1b. 字号下限：减少小字（用户明确要求后的硬约束）

整理第一轮把大量辅助信息压到 11.5–12.5px，结果**屏幕上到处都是小灰字**——这本身就是
另一种「杂乱」。用户明确指出「减少小字的存在」后，定下这条硬约束：

**页面里不允许出现 < 13px 的文字。**（`<details>` 的展开箭头也一并抬到 13px。）

### 字号阶（只剩 5 档，且相邻档至少差 0.5px）

| 用途 | 字号 | 字重 |
| --- | --- | --- |
| 页面级 h1（`/governance`） | 18px | 600 |
| 板块 / 页面标题（顶栏 `tb-title`） | 16px | 600 |
| 分节与卡标题（`*-h2`、`*-title`、`*-bt`、`*-sec-title`） | 15px | 600 |
| 子标题（分组标题、事实卡标题） | 14px | 600 |
| 正文、说明、字段标签、徽标、元信息、代码片段 | 13.5px | 400 / 500 |

**没有 12px、12.5px、13px。** 原来分散在 11.5/12/12.5/13/13.5 五个档位的文本被统一到
13.5px 一档，标题从 15px 收到 15px（保持）、子标题 14px。

### 减少小字不是只放大字号

同时**删掉了重复的小字**：

- 「我的文件」的 KPI 概览条原来每张卡下面挂一行 11.5px 小字（4 行）；
  现在只在整条下方留**一条**口径说明（13.5px），并保留动态补充（索引仍在建立 / 心跳读不到）。
  渲染后 DOM 实测：`fss-foot` 出现 1 次、`fss-sub` 残留 0、口径句出现 1 次。
- 列表头下面原来还有一行小字重复 KPI 已经说过的「本页条数」口径，已删除
  （渲染后 DOM 中 `files-count-note` 为 0）。
- 凡是被收进 `<details>` 的规则，其常驻小字随之消失（见第 1 节）。

对比图：`docs/assets/ui-files-typography-before-after.png`（左：小字版；右：13.5px 下限版）。

### 判据（可复核）

```bash
# 允许出现的字号只有 13.5 / 14 / 15 / 16 / 18 / 24（KPI 数字）
grep -rho 'font-size: [0-9.]*px' frontend/src/views/{FilesPage,GovernancePage,DimensionsPage,CadPage}.vue \
  frontend/src/components/{files,dimensions,cad}/*.vue | sort | uniq -c
# 实测：13.5px×215、14px×17、15px×16、16px×4、18px×1、24px×1
# 期望：不存在 11px / 11.5px / 12px / 12.5px / 13px / 14.5px
```

---

## 2. 设计令牌（`frontend/src/style.css`）

在既有 `@theme` 上**新增**，不改动任何既有变量取值，因此其它页面不受影响：

| 令牌 | 用途 |
| --- | --- |
| `--color-ok` / `--color-ok-soft` | 成功、已复核、可检索、处理器运行中 |
| `--color-warn` / `--color-warn-soft` | 部分失败、等待、探测失败、可复核但暂不可问答 |
| `--color-danger` / `--color-danger-soft` | 失败、错误码、权限不足 |
| `--color-info` / `--color-info-soft` | 中性提示（闸门说明、本地阶段） |
| `--color-surface-subtle` / `--color-surface-sunken` | 折叠区底色 / 中性徽标底色 |
| `--color-ring` | `:focus-visible` 外圈 |

**语义色成对使用**：浅底 + 同色深字（chip / alert），不再用饱和纯色块铺满页面。
蓝底白字只保留给**主动作按钮**（刷新、选择文件、复核通过、应用筛选）。

---

## 3. 组件语汇

### 3.1 状态徽标 `<span class="...-badge tone-*">`

- 中性（`tone-muted`）：排队中 / 解析中 / 已取消。
- `tone-ok` 绿、`tone-warn` 橙、`tone-bad` 红、`tone-info` 蓝。
- 12–12.5px、`border-radius: 999px`、浅底 + 同色深字。
- **一个徽标只说一件事**：解析状态与复核状态各占一枚，不允许合并成一句「已完成」。

### 3.2 警示行 `.<prefix>-alert / -notice`

- 左侧 2px 语义色条 + 同色浅底 + 6px 圆角。
- 每条警示**单独成行**，不与正文挤在一段里。
- 顺序固定：用户刚做过的动作 → 事实缺口（索引失败）→ 环境（处理器）→ 进度（本地阶段）。

### 3.3 元信息条 `.<prefix>-fields`

- `label(12px muted) + value(12px body)` 成对，`flex-wrap`，行间距 3px。
- 一行排不下就换行，**不横向滚动**。
- 用于「可检索 / 索引 / 说明 / 规模」这类**必须常驻但不需要强调**的证据字段。

### 3.4 折叠说明 `.<prefix>-help`（原生 `<details>`）

- 用于**规则**与**流程免责**，默认收起；`summary` 上把关键枚举（如可用后缀）摆出来。
- 不引入 JS、不引入新依赖；键盘可达、`aria` 语义由 `<details>/<summary>` 自带。
- **状态与事实禁止放进折叠区**。

### 3.5 概览条 `FilesSummaryStrip.vue`

- `grid-template-columns: repeat(auto-fit, minmax(168px, 1fr))`，4 张卡。
- 每张卡：`label(12 muted)` + `num(24/600 tabular)` + `sub(11.5 muted)`。
- **口径必须写在卡上**：本页记录卡固定标注「仅当前这一页」——接口不翻页、不返回总数，
  「共 N 份」是编的。

---

### 3.1 变更记录：去掉「方框周围的蓝色竖线」（第 8 轮，用户要求）

用户要求「去掉方框周围的蓝色竖线」。据此**全局移除**所有**蓝色**竖线装饰：

| 类别 | 处理 | 数量 |
| --- | --- | --- |
| 分节/卡片/面板标题前的 `::before` 3px 蓝条 | **删除整个 `::before` 规则** | 31 处 / 21 个文件 |
| 卡片/提示块的 `border-left` 蓝色竖线（`--color-accent` / `--color-accent-2` / `--color-info`） | **删除该行**，保留原有浅底与圆角；非对称圆角 `0 8px 8px 0` 改成四角 `8px` | 9 处 / 8 个文件 |

**保留的竖线**（不是蓝色且承载语义，删掉会丢信息）：

| 保留项 | 含义 | 产物 CSS 里的数量 |
| --- | --- | --- |
| `border-left: 2px solid var(--color-warn)` | 警示 / 未支持 / 待处理 | 11 |
| `border-left: 2px solid var(--color-danger)` | 失败 / 冲突 / 危险 | 9 |
| `border-left: 2px solid var(--color-ok)` | 成功 / 已核验 | 4 |
| `border-left: 2px solid var(--color-muted)` | 中性说明 | 2 |
| `border-left: 1–2px solid var(--color-line)` | 结构性分隔（列表、引用块） | 9 |

**替代方案**（不靠竖线也能看出层级与状态）：

- **层级**：深色 15px/600 的标题 + 字号落差（18/16/15/14/13.5）本身已足够；标题仍在
  `display: flex; gap: 8px` 里，紧跟其后的计数标签、副标题照旧对齐。
- **「当前 / 激活」项**：由「左侧蓝竖线」改为**整框高亮**（`border-color: var(--color-accent)`
  + 极浅蓝底），见 `ProfileList.vue` 的 `.mpl-card.is-active`。
- **并列两栏**：由「左右两条蓝竖线」改为**靠标题区分**，见权威候选的
  「生产数据（SQL 实测原值）」/「报告字段（PDF 事实原值）」。
- **提示块**：由「蓝竖线 + 浅底」改为**只用浅底 + 圆角**。

**判据**：产物 CSS（`web/vue/assets/*.css`）里
`border-left: *px solid var(--color-accent|-accent-2|-info)` 与
`::before { width: 3px; … var(--color-accent) }` 的出现次数均为 **0**。

---

## 4. 聚焦：`/#/files`（我的文件）本次落地

文件：

- `frontend/src/views/FilesPage.vue` —— 页头、概览条、提示区、筛选卡、列表、折叠说明。
- `frontend/src/components/files/FilesSummaryStrip.vue`（新）—— 四张 KPI 卡。
- `frontend/src/components/files/FilesUploadPanel.vue` —— 折叠「上传方式与限制」。
- `frontend/src/components/files/FilesUploadRow.vue` —— 主行 + 元信息条 + 警示行。
- `frontend/src/components/files/FilesUploadDetail.vue` —— 概览徽标 + 分节标题 + 定义网格。

具体变化：

1. **页级闸门说明只留一处**（列表上方提示区），行内不再复制 → DOM 实测由 6 次降为 1 次。
2. **新增概览条**：本页记录 / 待复核 / 可检索 / 后台处理器四个数字，全部来自同一份
   `FilesRowVM`，页面不再自己算第二套口径。
3. **筛选区成为一张卡**：四组「标签在上、控件在下」，应用按钮右对齐。
4. **记录行分层**：主行 = 文件名(600) + 类型 · 时间 + 状态徽标 + 复核徽标 + 展开箭头
   + 复核按钮；证据字段压缩成元信息条；警示单独成行。
5. **规则与免责收起**：上传限制进「上传方式与限制」；重试说明进「数据说明」。
6. **色彩收敛**：徽标/胶囊全部改浅底同色深字；蓝底白字只留按钮。
7. **排版细节**：字段标签去掉等宽字体（中文用等宽字形很怪）、宽度统一 116px；
   分节标题只用「深色 15px + 600」建立层级，**不加任何左侧竖线**（见 §3.1 变更记录）；
   `focus-visible` 外圈；`tabular-nums` 对齐数字。

### 4.1 未被削弱的东西（诚实契约）

整理只动排版，**没有删掉任何一条诚实措辞或判据**：

- `APPROVE_GATE_NOTE`、`APPROVE_BLOCKED_INDEX_PENDING_TEXT`、
  `APPROVE_BLOCKED_STATUS_TEXT`、`WORKER_NOT_RUNNING_TEXT`、`RETRY_HONESTY_TEXT`
  全部保留，且各自仍只有一个来源（`uploadHonesty.ts`）。
- 行内仍渲染 `row.approveBlockedText`（视图模型的唯一措辞），模板不自己拼原因。
- `status / searchable / index_state / index_note` 四个字段仍**同时**出现在每一行。
- 处理器未运行、索引建立中、轮询耗尽、索引失败、`data-approve-block` 两种原因
  的判据与 data-testid 全部保留。
- 解析完成 ≠ 已复核 ≠ 可检索的三段式，在概览条、行徽标、详情概览徽标三处一致。

### 4.2 验证证据

- `frontend`: `tsc --noEmit` 退出 0；`npm run build` 通过；`npm run deploy` 后由
  `127.0.0.1:8000` 实际服务。
- `tests/test_frontend_*.py` **95/95** 通过（含 `test_frontend_approve_gate` 的
  esbuild + node 行为判据、`test_frontend_recognition` 的详情识别断言）。
- 浏览器实测（Chromium，`/#/files`）：
  - 概览条渲染 4 张卡：本页记录 5 / 待复核 1 / 可检索 2 / 后台处理器 运行中（tone-ok）。
  - 页级闸门说明 `files-approve-gate` 在渲染 DOM 中出现 **1** 次。
  - 展开首行后 `files-detail-summary` 渲染三枚徽标（部分失败 / 已复核 / 可检索）。
- 对比图：`docs/assets/ui-files-before-after.png`（左：整理前；右：整理后）。工作副本另存
  `tmp/ui-review/`（含未整理的 before、整理后首屏与展开详情三张原图）。

---

## 4b. 第 2 屏：`/governance`（数据治理外壳）+ `?tab=dimensions`（尺寸核验）

这一屏的问题是**页头套页头**：`/governance` 自己有一层标题 + 3 条常驻说明，
分栏下面又渲染子页面自己的顶栏 + 说明，然后是身份块与 5 段评估口径，正文要滚很久才出现。

### 4b.1 治理外壳（`GovernancePage.vue`）

1. **标题升级为页面级 h1**（18px/600 深色），与子页面的板块标题（16px）形成层级落差。
2. **3 条说明压成 1 条主信息**（四个环节一行，常驻）+ 一个「治理入口说明」折叠区
   （外壳如何实现、旧深链仍在，属**规则**而非当前状态）。`data-testid="gov-note"` 保留在折叠区内。
3. 说明行的圆点由蓝色改为中性灰：蓝点+蓝色加粗词会让「说明」和「操作」抢同一个强调色。
4. 分栏标签 14.5px → 13.5px，选中加粗 600，焦点环统一用 `--color-ring`。

### 4b.2 尺寸核验（`DimensionsPage.vue`）

1. **评估口径 5 段常驻说明 → 一个折叠区**（`data-testid="dim-contract-note"` 保留）。
   `summary` 上常驻一句结论性声明：「结论只说明与图纸标注区间的关系，不是制造授权，
   也不是产品质量判定。」展开区内**一段不少**：记录链、三个恒为 `false` 的字段
   （`authentication_verified` / `formal_drawing_approval` / `product_quality_conclusion`）、
   外层 `authentication.verified = true` 与内层的分工、区间关系不构成公差判定。
2. **身份块 → 一行身份条**：姓名 + 用户 id + 角色徽标 + 权限提示；原来是一个框加两条 bullet。
3. **面板标题**：蓝色 15px → 深色 13.5px（无竖线）；面板说明 13px 正文色 → 12px muted。
4. **列表行**：id 用等宽字体、版本号变成中性胶囊；hover/选中态改用 `--color-info-soft`。
5. **字段网格**：标签去掉等宽字体（中文等宽字形很怪）、固定 140px，值 13px。
6. **提醒块**（`.dim-caveat`）与错误/警告统一为「左侧 2px 语义色条 + 同色浅底」。
7. **审批结论徽标**：绿/红/灰三态改为浅底同色深字。
8. **管理员登记**：3 条规则压成标题行一句（「登记与绑定均为 admin 操作；绑定必须引用一条
   已确认的关联复核」），其余移入展开区；「展开/收起」由饱和蓝胶囊改为中性描边按钮
   （它是**次级**操作，不该和主操作抢同一个蓝）。

### 4b.3 子组件视觉统一（`components/dimensions/`，4 个文件）

`DimensionResultCard` / `DimensionApprovalForm` / `DimensionComparisonSection` /
`DimensionAdminForms` 四份 scoped 样式里，同一批旧约定被逐条替换：

| 旧约定 | 新约定 |
| --- | --- |
| 卡片/子标题 `font-size: 15px; color: var(--color-accent)` | 深色 13.5/12.5px（曾加左侧蓝条，已于第 8 轮去掉） |
| 主按钮 `border-radius: 999px` | `border-radius: 8px`（胶囊只留给状态徽标与计数） |
| 行内次级操作也是饱和蓝胶囊 | 中性描边按钮（如「重放这一条」「加载更多」） |
| `background: var(--color-ink)` 内嵌块 | `--color-surface-subtle` / `--color-surface-sunken` |
| 语义色硬编码 `#e11d48` / `#16a34a` / `#d97706` / `#b45309` | `--color-danger` / `--color-ok` / `--color-warn` |
| 字段名蓝色加粗（`dimg-label`） | 中性灰 12px/500（字段名不是强调对象） |
| 说明列表蓝色圆点 | 中性灰圆点 |

**保留不变**：全部 `data-testid`（`dim-measurement-form`、`dim-binding-*`、`dim-result-*`、
`dim-approval-*`、`dim-comparison-*` 等）、全部服务端错误码与诚实措辞、两处
`authentication` 事实的分别渲染、`required`/`disabled` 等交互语义。

### 4b.4 验证证据

- `tsc --noEmit` 退出 0；`npm run build` 通过；`npm run deploy` 后由 `127.0.0.1:8000` 实际服务。
- `tests/test_frontend_*.py` **99/99** 通过。
- 浏览器实测（Chromium，`/#/governance?tab=dimensions`）：`dim-contract-note` 为 `<details>`，
  `summary` 含结论声明；展开区内三个字段名与外层 `authentication.verified` 全部在位；
  身份条渲染为 `dim-id-name` + `dim-id-uid` + `dim-id-role` + `dim-id-hint` 一行；
  点击「展开表单」后 `dimg-card` / `dimg-title` / `dimg-note-list` / `dimg-group-title` /
  `dimg-btn` 与全部 `dim-measurement-*`、`dim-binding-*` 定位点正常渲染。
- 对比图：`docs/assets/ui-governance-dimensions-before-after.png`。

---

## 4c. 第 3 屏：`?tab=cad`（图纸与实体）+ `components/cad/`

### 4c.1 页面（`CadPage.vue`）

1. **诚实声明 4 段 → 一个折叠区**（`data-testid="cad-honesty"` 保留）。summary 上常驻
   「登记不代表审批或生产质量结论；复核只确认标注对应哪个候选圆，原文、单位和几何保持不变。」
   展开区内四条声明**一条不少**（登记边界 / 复核边界 / provenance 是自述 / 门槛冲突来自原文本身）。
2. **身份区 → 一行身份条**：姓名 + 角色徽标 + 权限提示；匿名态改为一个红色「匿名访问」徽标
   + 一行说明（原来各是一个框加两条 bullet）。
3. **版本信息块重构**：原来 5 段 `cad-hint`（标题 / 来源快照 / 单位口径 / 业务身份 / 版本指纹 / CAS）
   合并成 **1 行标题 + 3 条带标签的事实（来源快照 / 业务身份 / 版本指纹）+ 1 条虚线分隔的说明**
   （单位只认 INSUNITS、图纸版次≠工艺版次、CAS 过期即拒收）。事实一条未删。
4. **页尾「数据边界」3 条** → 折叠区。
5. 分节标题深色 15px（曾加左侧蓝条，已于第 8 轮去掉）；节标题旁的计数标签由「蓝底白字胶囊」改为**中性胶囊**；
   `.cad-note` 圆点改中性灰、字号并入统一阶；资产行主文本 14px/600、元信息 13.5px muted；
   资产/版本按钮圆角 8px、选中态用 `--color-info-soft`。
6. `AnimatedList` 解除了在本页的使用（折叠区不需要逐条淡入），移除对应 import。

### 4c.2 子组件（`components/cad/`，7 个文件）

沿用 4b.3 的令牌迁移，并按选择器逐条裁定：

| 选择器 | 处理 |
| --- | --- |
| `.cad-sec-title`（5 个文件） | 蓝色 15px → 深色 13.5/15px（曾加左侧蓝条，已于第 8 轮去掉） |
| `.cad-sec-tag`、`.cad-pill`、`.cad-mini`、`.cad-gate-status` | 徽标：保留胶囊形状，改浅底同色深字/中性底 |
| `.cad-more`、`.cad-pick`、`.cad-submit` | 按钮：`border-radius: 999px` → 8px |
| `background: var(--color-ink)`（14 处） | → `--color-surface-subtle` |
| `#e11d48` / `#9f1239` / `#16a34a` / `#15803d` / `#b45309` / `#d97706` | → `--color-danger` / `--color-ok` / `--color-warn` |
| `rgba(225,29,72,.12)` / `rgba(37,99,235,.04/.08)` / `rgba(22,163,74,.07)` / `rgba(15,23,42,.06)` | → 对应的 `--color-*-soft` / `--color-surface-sunken` |

`CadRegisterForm` 额外把**幂等规则 4 条 + 读取器要求 3 条**收进一个
「登记规则（幂等与读取器要求）」折叠区（两个 `data-testid` 定位点保留），
表单不再被 7 条常驻规则推到屏幕外。

**保留不变**：全部 `data-testid`（`cad-refresh`/`cad-identity`/`cad-honesty`/`cad-asset-*`/
`cad-version-*`/`cad-register-*`/`cad-source-select`/`cad-register-submit` 等）、
全部服务端错误码与诚实措辞、注册表单的 `disabled` 与前置校验提示。

### 4c.3 验证证据

- `tsc --noEmit` 退出 0；`npm run build` / `npm run deploy` 通过；`127.0.0.1:8000` 实际服务
  （服务端 chunk 已含 `cad-declare-summary`、`cad-id-role`、`cad-foot-wrap`、`cad-rules`）。
- `tests/test_frontend_*.py` **99/99** 通过。
- 浏览器实测（Chromium，`/#/governance?tab=cad`）：身份条一行、`cad-honesty` 为 `<details>`
  且四条声明在展开区内、`cad-register` 区块渲染出新表单与折叠规则区。
- 对比图：`docs/assets/ui-governance-cad-before-after.png`。

---

## 4d. 第 4 屏：`/#/model`（模型接入）+ `components/model/`

这一屏的契约要求三件事**分开说**：配置存在（`GET /v1/model/config`）、连通性
（`POST /config/test`）、上游模型名（`POST /config/models`）。整理只动排版，不合并这三件事。

### 4d.1 页面（`ModelPage.vue`）

1. **「当前启用配置」由圆点句列表改为「标签 + 值」定义列表**（`dl.mp-kv`，6 行：
   接入 / 模型 / 地址 / 密钥 / 配置来源 / 更新于）。原来 10 条 `li.mp-facts` 把事实、
   提示（`is-hint`）与警告（`is-warn`）混在同一列里。
2. **三条最容易被误读的边界合并成一条脚注**（`.mp-footnote`）：
   「已填写」≠ 密钥有效 ≠ 模型可用；唯一证据是「测试连接」成功。
   环境变量兜底提示改为同一样式的 warn 变体（`data-testid="model-env-fallback"` 保留）。
3. **「清空密钥」的边界 3 条 → 折叠区**（`data-testid="model-clear-note"` 移到 `<details>` 上保留）。
   其中 `__clear__` 与 `api_key` 仍**分处两行**（`test_clear_sentinel_never_shares_a_code_line_with_api_key` 的判据）。
4. **权限面板 6 条 → 3 条 + 一个折叠区**，并把「读不到 ≠ 没配置」并进正文（原来是一条独立小字）。
5. 页面按钮 `border-radius: 999px` → 8px；卡标题深色 15px（曾加左侧蓝条，已于第 8 轮去掉）；
   徽标由饱和蓝底白字改为浅底同色深字；提示条统一「左侧 2px 语义色条 + 同色浅底」。

### 4d.2 子组件（`components/model/`，3 个文件）

| 选择器 | 处理 |
| --- | --- |
| `.mpe-title` / `.mpe-h3` / `.mpp-title` / `.mpp-h3` | 蓝色 15px → 深色 15px（曾加左侧蓝条，已于第 8 轮去掉） |
| `.mpe-label` | 蓝色 13.5px → 中性灰（字段名不是强调对象） |
| `.mpe-btn` / `.mpl-btn` | `border-radius: 999px` → 8px |
| `.mpe-preset`（10 个预设按钮） | 饱和蓝底白字胶囊 → **中性描边次级按钮**：预设是辅助入口，主动作是「保存并启用」 |
| `.mpp-chip` / `.mpl-pill` | 徽标 → 中性底 / 浅底同色深字 |
| `.mpl-pill.tone-ok` / `.tone-on` / `.tone-muted` | 三种都渲染成蓝底白字（等于没区分）→ 绿 / 蓝 / 灰三态浅底 |
| `var(--color-ink)`、`#e11d48`、`#d97706` | → `--color-surface-subtle`、`--color-danger`、`--color-warn` |
| 12.5 / 13 / 14px | → 13.5px（§1b 的字号下限） |

### 4d.3 验证证据

- `tsc --noEmit` 退出 0；`npm run build` / `npm run deploy` 通过；`127.0.0.1:8000` 实际服务。
- `tests/test_frontend_*.py` **108/108** 通过（含 `ModelSecretBindingTests` 的密钥掩码纪律：
  掩码只进 placeholder、`__clear__` 不与 `api_key` 同行）。
- 浏览器实测（Chromium，`/#/model`）：`mp-kv-row` 6 行、`model-key-boundary` 脚注 1 条、
  `model-clear-note` 为 `<details>`、旧的 `mp-facts is-subtle` 圆点墙为 0、
  预设按钮渲染为中性描边、配置行的三个状态徽标为浅底（`mpl-pill` 3 个）。
- 对比图：`docs/assets/ui-model-before-after.png`。

---

## 4e. 第 5 屏：`?tab=authority`（来源权威规则）+ `components/authority/`

### 4e.1 页面（`AuthorityPage.vue`）

1. **首屏两块说明共 7 条 → 一个折叠区**（`data-testid="authority-scope"`）。summary 上常驻结论
   「『已批准』不等于运行时一定生效，更不是合格结论；注册表里只要有一条规则校验不通过，
   运行时裁决会整体失败。」展开区内两块**一条不少**、两个定位点都保留：
   `authority-honesty`（4 条：登记状态不保证适用 / 运行时再核验 / 裁决保留双方原值 / 仅支持工业温度）
   与 `authority-failclosed`（3 条：失败即关闭 / 重叠即整体失败且无优先级 / 已批准≠生效）。
   这是本轮收益最大的一处：原来 7 条把「1 查询候选 / 2 登记 / 3 已登记规则」三个板块全部推到首屏之外。
2. **身份块（框 + 3 条 bullet）× 2 种状态 → 一行身份条**：姓名 + 角色徽标 + 权限提示；
   匿名态是红色「未登录」徽标 + 一行说明（401 不是「没有规则」、admin/approver 分工仍写明）。
3. **分节标题 1/2/3 编号不变**，样式改为深色 15px（曾加左侧蓝条，已于第 8 轮去掉；编号是这一屏的契约，不删）。
4. `.auth-note` 圆点由蓝改中性灰、字号并入 13.5px；`.auth-anon` 卡片取消（并入身份条）。
5. 提示条（warn/ok/error）统一「左侧 2px 语义色条 + 同色浅底」；按钮半径 999px → 8px；
   输入框与按钮同为 13.5px；板块间距由 56px 收到 32px（说明收进折叠区后不再需要那么大）。
6. 解除本页对 `AnimatedList` 的使用（折叠区不需要逐条淡入），移除对应 import。

### 4e.2 子组件（`components/authority/`，3 个文件）

| 选择器 | 处理 |
| --- | --- |
| `.acp-side-title` | 蓝色 15px → 深色 15px（曾加左侧蓝条，已于第 8 轮去掉） |
| `.acp-pick` / `.arf-submit` / `.art-btn` | `border-radius: 999px` → 8px |
| `.acp-badge` / `.acp-badge.is-eligible` / `.acp-badge.is-blocked` | 饱和纯色 → 中性底 / 绿 / 橙三态浅底 |
| `.art-payload` / `.art-state.is-pending` / `.is-approved` / `.is-unknown` | 同上（**修掉一处对比度缺陷**：迁移过程中 `.is-pending`/`.is-unknown` 一度出现「橙底橙字 / 红底红字」，已改为浅底 + 同色深字） |
| `.acp-card.is-selected` | 选中态文字色 → `--color-info` |
| `var(--color-ink)`、`#e11d48`、`#d97706`、`#16a34a`、`#b45309` | → `--color-surface-subtle`、`--color-danger`、`--color-warn`、`--color-ok` |
| 12.5 / 13 / 14 / 14.5px | → 13.5px（§1b 的字号下限） |

### 4e.3 验证证据

- `tsc --noEmit` 退出 0；`npm run build` / `npm run deploy` 通过；`127.0.0.1:8000` 实际服务。
- `tests/test_frontend_*.py` **108/108** 通过。
- 浏览器实测（Chromium，`/#/governance?tab=authority`）：`authority-scope` 为 `<details>`；
  `authority-honesty` 与 `authority-failclosed` 各出现 1 次（都在展开区内）；
  身份条渲染为 `auth-id-name` + `auth-id-role` + `auth-id-hint` 一行，旧的 3 条身份 bullet 为 0；
  三个板块标题为深色（蓝条已于第 8 轮去掉）。
- 对比图：`docs/assets/ui-authority-before-after.png`。

---

## 4f. 第 6 屏：`/#/wiki/:entryId`（词条正文）+ 图谱组件 + `/#/wiki`

> 图谱的**界面层规范**独立成文：[`WIKI_UI_SPEC.md`](WIKI_UI_SPEC.md)（图标集、状态单一来源、
> 交互表、图例要求、无障碍、性能边界）。本节讲排版与规格整理，那份讲图谱的编码与交互纪律。

这一屏是站内最大的单页（`WikiEntryPage.vue` 2137 行、10 张卡片、43 个定位点），此前已有
两个 `<details>`（`wk-folds` 业务键、`wk-ev-tech` 引用技术信息）可作语汇样板。

### 4f.1 牌面与排版（`WikiEntryPage.vue` / `WikiPage.vue` / `components/wiki/*`）

1. **卡片与分节标题**：`wk-card-title` / `wk-col-title` / `wg-card-title` / `wg-overlay-title` /
   `wg-sub-title` / `wg-sel-title` / `wg-panel-head` 由蓝色 15px → **深色 15px**；
   `wk-sub-title` / `wg-catalog-title` / `wg-summary-title` → 14px。
2. **词条标题** `wk-title` → 18px 深色（页面级 h1，与 `/governance` 同一档）。
3. **`<details>` 统一语汇**：`wk-folds` / `wk-ev-tech` 由「蓝色 summary、无边框」改为
   **浅底 + 中性灰 summary + ▸/▾ 指示 + 展开后分隔线**，与其它页的折叠区完全一致。
4. **Markdown 正文标题** `.wk-md :deep(h3/h4/h5)` 由蓝色改深色（避免与卡片标题抢强调色），
   h3 17px → 16px。
5. **徽标/胶囊**：`wk-tag`、`wk-chip` 由饱和蓝底白字 → **浅底 + 同色深字**；可点的证据胶囊
   hover 改为描边高亮。
6. **次级操作**：`wk-btn-ghost`（「← 关系图」）由与主按钮同款的饱和蓝 → **中性描边按钮**。
7. **列表圆点**：`wk-note-list` / `wk-note` / `wg-note-list` 的圆点由强调色 → 中性灰。
8. 令牌替换：`var(--color-ink)`、`#e11d48`、`#b91c1c`、`#16a34a`、`#d97706`、`#b45309`、
   `#92400e`、`#1e293b`、`#64748b` 全部换成 `--color-*` / `--color-surface-*`。
9. 字号下限：12.5 / 13 / 14px → 13.5px（含两处 `summary::before` 箭头）。实测该屏字号只剩
   **13.5 / 15 / 16 / 18**，`<13.5px` 为 0。
10. **图表配色不动**：`WikiForceGraph` 只改标题与文字排版，节点深浅蓝阶保持原样
    （那是先前确认过的设计）。

### 4f.2 本轮顺带修掉的一处真实缺陷

迁移脚本对「最后一个 class 名 + `{`」做选择器匹配，把复合选择器
`.wg-overlay-error .wg-overlay-title` 也当成了独立标题规则，于是 `::before` 被追加了两次
（覆盖层出错态会渲染两条蓝色竖条）。已删除重复规则，并新增**重复 `::before` 检查**纳入
每次迁移的复核步骤。

### 4f.3 已验证 / 未完成

- **已验证**：`tsc --noEmit` 退出 0；`npm run build` / `npm run deploy` 通过；
  `tests/test_frontend_*.py` **117/117** 通过；浏览器实测（Chromium，
  `/#/wiki/wiki-d78a419e416b19ed9aed5357`）确认 `wk-folds` 2 处、`wk-ev-tech` 3 处折叠区、
  `wk-kv` 7 组定义列表、`wk-chip` 软徽标、以及本轮新增的「邻域与空间图的口径区别」折叠。
- **本轮未完成（下一轮继续）**：`WikiEntryPage` 各卡片内的**解释性段落仍常驻 21 处**
  （10 张卡片里只有「关系」卡做了 1 处折叠）。需要按卡片把**规则类**段落收进各自的
  `<details>`（summary 留结论句），**事实类**段落（如 `relations: []`、`citations: []`、
  缺项提示、`no-revision`、错误摘要）保持常驻。这是这一屏剩余的主要工作。

---

## 5. 其余功能页的现状与下一步

用「常驻说明段落数 / data-testid 数」做粗筛（源码静态计数，只用来排优先级）：

| 视图 | 常驻说明段落 | 主要症状 | 状态 |
| --- | --- | --- | --- |
| `FilesPage.vue` | 3 | 逐行重复闸门说明、饱和色块、规则常驻 | **已整理（第 1 轮）** |
| `GovernancePage.vue` | 0 | 页头说明常驻 3 条 | **已整理（第 2 轮）** |
| `DimensionsPage.vue` | 10 | 评估口径 5 段常驻、身份块、蓝色标题、胶囊按钮 | **已整理（第 2 轮）** |
| `components/dimensions/*`（4 个） | 12 | 蓝色 15px 标题、999px 胶囊、硬编码语义色 | **已整理（第 2 轮）** |
| `CadPage.vue` | 9 | 声明 4 段 + 版本信息 5 段常驻、身份 bullet、蓝色标题 | **已整理（第 3 轮）** |
| `components/cad/*`（7 个） | 12 | 蓝色 15px 标题、999px 胶囊、硬编码语义色、规则常驻 | **已整理（第 3 轮）** |
| 上述全部页面 | — | 11.5–12.5px 小字共 137 处 | **已消除（第 3 轮，见 §1b）** |
| `ModelPage.vue` | 8 | 当前配置 10 条圆点句混事实与提示、权限面板 6 条、清空说明 3 条常驻 | **已整理（第 4 轮）** |
| `components/model/*`（3 个） | 8 | 蓝色标题、999px 胶囊、预设按钮用饱和蓝、`mpl-pill` 三态同色 | **已整理（第 4 轮）** |
| `AuthorityPage.vue` | 4 | 首屏两块说明共 7 条常驻、身份框 + 3 bullet ×2 | **已整理（第 5 轮）** |
| `components/authority/*`（3 个） | 6 | 蓝色标题、999px 胶囊、徽标饱和色（含一处橙底橙字） | **已整理（第 5 轮）** |
| `WikiEntryPage.vue`（2137 行） | 77 | 蓝色标题、折叠区是蓝字无边框、硬编码色、12.5–14px 小字 | **牌面已整理；卡片内解释段落仍常驻 21 处（第 6 轮，见 §4f.3）** |
| `components/wiki/*`（2 个）+ `WikiPage.vue` | 61 | 同上（`WikiForceGraph` 配色按设计保留） | **已整理（第 6 轮）** |
| `FieldsPage.vue` | 57 | 页级 `fields-honesty` 墙 + 多行小字元信息 | 待整理（文件正被并发写入者改） |
| `components/fields/*`（2 个） | 65 | 蓝色标题、999px 胶囊、硬编码色 | 待整理 |
| `MainPage.vue` | 28 | 消息区/空态/错误态未统一 | 待整理（子组件 `ChatPanel` 正被改） |
| `RunsPage.vue` | 30 | 顶栏与列表行未统一 | 待整理（文件正被改） |

下一轮顺序：① 继续 `WikiEntryPage` 卡片内解释段落的折叠（21 处）；
② `FieldsPage` + `components/fields/*`（开工前先确认并发写入者已停）；③ `MainPage`；④ `RunsPage`。
每屏一次整理、一次验证，沿用本文第 1–3 节的层级与语汇，并遵守 §1b 的字号下限。
**不要一次性改多屏**：这些页面同时受后端契约测试约束，逐屏改才能保证「诚实措辞一条不少」。

> 并发提示：本工作区在整理期间一直存在**另一个写入者**（改 `FilesPage.vue`、
> `uploadHonesty.ts`、`components/chat/`、`PROGRESS.md`）。本轮同样只做定点 `edit`，
> 不做整文件覆盖，并在收尾时复核改动仍在树上。若目标文件正处于对方的两轮写入之间，
> 先 `stat` 确认 mtime 稳定再改。

---

## 6. 视觉升级补充：纯白精密仪器体系（2026-12）

在完全保留 §1–§3 既有红线（字号下限 13.5px、零蓝色装饰竖线、状态不靠纯色、事实常驻/规则可收起）的前提下，全站设计令牌（`frontend/src/style.css`）升级为「纯白画布 × 精密仪器」体系：

- **纯白底面与冷雾中性层级**：纯白主画布 `--color-void: #ffffff`、纯白卡片 `--color-panel: #ffffff`、极浅冷灰侧栏轨道 `--color-ink: #f7f8fa`、浅雾次表层 `--color-surface-subtle: #f8fafc` 与下沉区 `--color-surface-sunken: #f1f5f9`，配合冷板岩发丝描边 `--color-line: rgba(15, 23, 42, 0.09)` 与分层冷灰投影 `--shadow-card` / `--shadow-float` / `--shadow-popover`，让白卡片在纯白画布上通过微影与发丝线自然浮起。
- **等宽仪器字体**：新增 `--font-mono` 与 `.tabular-mono`，用于 SQL、Run ID、内容哈希、版本号、耗时、表格数值与快捷键键帽，与中文正文无衬线形成清晰层次。
- **克制钴蓝与冲突赤陶**：主强调色收敛为 `--color-accent: #1d4ed8`（悬停 `--color-accent-hover: #1e40af`），仅用于主 CTA、激活状态与关键链接；各页顶栏刷新操作统一收敛为纯白细描边次级按钮；新增 `--color-conflict: #c2410c` / `--color-conflict-soft` 用于跨源冲突对峙强化。
- **全站线描图标与品牌印记**：新增 `components/ui/AppIcon.vue`（与 `WikiIcon.vue` 相同的 `24×24 / stroke-width: 1.6 / currentColor` 语法，但不污染受冻结检验的 `wikiIcons.ts`）与原创几何品牌印记 `components/ui/BrandMark.vue`，替代侧栏与工作台散落的 Unicode 符号。
- **全站核心界面落地（第 1–4 轮）**：
  - `MainPage.vue` + `ChatPanel.vue` + `ConstellationGraph.vue` + `NodeDetail.vue`：宽屏（`≥ 1180px`）支持「对话 ↔ 证据检视台」动态并排分屏与引用悬停/定位联动；助手回答升级为带验签眉条、管线步进轨与档案引文签的证据档案卡。
  - `LandingPage.vue` + `NotMigrated.vue`：统一 `BrandMark` 与纯白钴蓝语汇，Hero 右侧引入免登录可切换的三源核验微型互动演示台（明确标注交互示意，一键携带深链进入工作台实跑）；404 入口页升级为纯白浮层卡片与目录项。
  - `WikiPage.vue` + `WikiEntryPage.vue` + `WikiGraphSettings.vue` + `WikiPreview.vue` + `WikiSourceCard.vue`：在遵守 `WIKI_API.md` §9 白底画布冻结约定的前提下，建立冷灰目录 / 纯白画布 / 抬升预览三栏景深，词条详情卡片与图谱抽屉完成阴影层级、次级按钮降噪与等宽字体统一。
  - `GovernancePage.vue` + `AuthorityPage.vue` + `components/authority/*` + `FieldsPage.vue` + `FactReviewPanel.vue` + `LocatorOverlay.vue` + `CadPage.vue` + `components/cad/*` + `DimensionsPage.vue` + `components/dimensions/*`：四步编号管线分栏导航（`01–04` + `AppIcon`）、带赤陶「对」印章的冲突天平对峙卡、全量治理视图与 16 个子组件统一纯白抬升卡片、软底细描边语义徽标、主次按钮层级与 `--font-mono` 标识排版，消除 `FieldsPage` / `FactReviewPanel` / `CadMachineExtraction` / `CadGateSummary` 实心高饱和药丸及 `DimensionAdminForms.vue` 残留的 3px 装饰蓝竖条。
  - `FilesPage.vue` + `FilesUploadPanel.vue` + `FilesUploadRow.vue` + `FilesUploadDetail.vue` + `FilesSummaryStrip.vue` + `RunsPage.vue`：每条上传记录接入 5 态流水线微轨（上传 → 解析 → 索引 → 复核 → 可检索）且移除 `.files-notice.tone-info` / `.fur-alert.tone-info` 遗留蓝竖线；详情抽屉与运行记录页全面升级为浅底双通道语义状态胶囊与等宽审计账本。
  - `ModelPage.vue` + `ProfileList.vue` + `ProfileEditor.vue` + `ProbePanel.vue` + `VerificationTable.vue`：统一纯白抬升卡片、主/次/危险三级按钮层级、等宽模型/测量值排版，移除 `.mp-notice.tone-info` 蓝竖线并将工业核验表升级为深色标题 + 软语义标签。


