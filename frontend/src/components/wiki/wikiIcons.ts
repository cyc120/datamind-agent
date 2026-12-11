/**
 * Wiki 图标集：**唯一来源**。
 *
 * WHY 单独一个纯模块（而不是散在模板里用 Unicode 字符）：
 *   1. 图谱、词条目录、选中详情、图例四处都要显示同一批状态；用字符时它们会各自复制一份
 *      `⚠` / `✎` / `⊘`，迟早漂移。这里一处定义，四处引用。
 *   2. 单字符在 10px 上读不出来，而且同一个字符曾被用来表示两种状态（`✎` 同时表示「草稿」
 *      与「待复核」）—— 那是**含义**问题，不是字号问题。
 *   3. 纯模块可以被测试直接读：`tests/test_frontend_wiki_ui.py` 断言「每个状态枚举值都有图标」
 *      「没有两个图标共用同一条路径」——这些判据只需要读这个文件。
 *
 * 契约约束（`docs/WIKI_API.md` §9.2，冻结）：
 *   - 状态**不能只靠颜色辨认**：形状（对勾 / 虚线圆 / 问号 / 三角 / 铅笔 / 眼睛 / 上传 / 归档箱 /
 *     链条 / 回转箭头 / 斜线圆）承载语义，颜色只做强化。
 *   - **不引入新色板**：图标用 `currentColor`，颜色由使用处的语义令牌决定。
 *   - 三套状态维度**不得合并**：本文件按 `assertion` / `publication` / `source` 三组给出图标，
 *     没有、也不允许有「总状态」图标。
 *
 * 绘制约定：24×24 viewBox、`fill: none`、描边绘制、线帽圆角。
 * 需要实心点的地方用 `v.01` 这种零长度线段 + `stroke-linecap: round` 实现，
 * 这样整份图标集都是**纯描边**，在深浅底色上都不会出现"填充色与底同色"的问题。
 */

export type WikiIconGroup = 'assertion' | 'publication' | 'source' | 'kind' | 'pane' | 'view' | 'ui'

export type WikiIconName =
  // 三套状态维度（契约 §5；顺序即图例顺序）
  | 'assertion-verified'
  | 'assertion-unverified'
  | 'assertion-insufficient'
  | 'assertion-conflicted'
  | 'publication-draft'
  | 'publication-in-review'
  | 'publication-published'
  | 'publication-archived'
  | 'source-current'
  | 'source-stale'
  | 'source-unavailable'
  // 节点种类与词条类型
  | 'type-entity'
  | 'type-metric'
  | 'type-norm'
  | 'type-conclusion'
  | 'kind-entry'
  | 'kind-evidence'
  | 'kind-run'
  | 'kind-unknown'
  // 工作台入口
  | 'pane-directory'
  | 'pane-graph'
  | 'pane-preview'
  // 视图控件
  | 'zoom-in'
  | 'zoom-out'
  | 'fit'
  | 'reload'
  | 'focus'
  // 通用
  | 'chevron-right'
  | 'chevron-down'
  | 'search'
  | 'close'
  | 'ext-link'
  | 'diff'
  | 'ask'
  | 'edit-doc'

export interface WikiIconDef {
  group: WikiIconGroup
  /** 中文标签：**必须**与图标一起出现（图例、目录、详情、tooltip） */
  label: string
  /** 24×24 坐标系里的描边路径 */
  path: string
}

export const WIKI_ICONS: Record<WikiIconName, WikiIconDef> = {
  // ── 主张核验状态 ─────────────────────────────────────────────────────────
  'assertion-verified': {
    group: 'assertion',
    label: '已核验',
    path: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M8.2 12.4l2.6 2.6 5-5.2',
  },
  'assertion-unverified': {
    group: 'assertion',
    label: '未核验',
    // 四段弧组成的**虚线圆**：虚线本身是形状特征，不依赖颜色
    path: 'M12 3a9 9 0 0 1 6.36 2.64M21 12a9 9 0 0 1-2.64 6.36M12 21a9 9 0 0 1-6.36-2.64M3 12a9 9 0 0 1 2.64-6.36',
  },
  'assertion-insufficient': {
    group: 'assertion',
    label: '证据不足',
    path: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M9.6 9.3a2.5 2.5 0 1 1 3.4 2.4c-.7.3-1 .8-1 1.5v.5M12 16.8v.01',
  },
  'assertion-conflicted': {
    group: 'assertion',
    label: '存在未裁决冲突',
    path: 'M12 3.8l9.2 15.8H2.8zM12 9.6v4.4M12 16.8v.01',
  },

  // ── 发布流程状态 ─────────────────────────────────────────────────────────
  'publication-draft': {
    group: 'publication',
    label: '草稿',
    path: 'M4 20.2h3.6L19.8 8a2.1 2.1 0 0 0-3-3L4.6 17.2zM15.4 6.4l2.6 2.6',
  },
  'publication-in-review': {
    group: 'publication',
    label: '待复核',
    path: 'M2.6 12S6.2 6.2 12 6.2 21.4 12 21.4 12 17.8 17.8 12 17.8 2.6 12 2.6 12zM14.6 12a2.6 2.6 0 1 1-5.2 0 2.6 2.6 0 0 1 5.2 0',
  },
  'publication-published': {
    group: 'publication',
    label: '已发布',
    path: 'M12 16.4V5.2M8.2 8.6L12 4.8l3.8 3.8M4.6 16.6v2.6h14.8v-2.6',
  },
  'publication-archived': {
    group: 'publication',
    label: '已归档',
    path: 'M3.6 4.8h16.8v3.6H3.6zM5.2 8.4v10.8h13.6V8.4M9.6 12.2h4.8',
  },

  // ── 来源有效性状态 ───────────────────────────────────────────────────────
  'source-current': {
    group: 'source',
    label: '来源适用',
    path: 'M10.4 13.6a3.6 3.6 0 0 0 5.1 0l2.6-2.6a3.6 3.6 0 0 0-5.1-5.1l-1.3 1.3M13.6 10.4a3.6 3.6 0 0 0-5.1 0l-2.6 2.6a3.6 3.6 0 0 0 5.1 5.1l1.3-1.3',
  },
  'source-stale': {
    group: 'source',
    label: '来源已换版，待重新核验',
    path: 'M4.6 12a7.4 7.4 0 1 0 2.2-5.2M4.2 4.6v4.8h4.8',
  },
  'source-unavailable': {
    group: 'source',
    label: '来源定位不可用',
    path: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M6.2 6.2l11.6 11.6',
  },

  // ── 节点种类与词条类型 ────────────────────────────────────────────────────
  'type-entity': {
    group: 'kind',
    label: '业务实体',
    path: 'M12 3 21 8v8l-9 5-9-5V8zM3 8l9 5 9-5M12 13v8',
  },
  'type-metric': {
    group: 'kind',
    label: '指标',
    path: 'M3 17a9 9 0 0 1 18 0v2H3zM12 17l4-6M6.2 12.5l1.6 1M12 8v2',
  },
  'type-norm': {
    group: 'kind',
    label: '规范',
    path: 'M3 5h18v14H3zM7 5v6M12 5v4M17 5v6',
  },
  'type-conclusion': {
    group: 'kind',
    label: '分析结论',
    path: 'M20 4H4a1 1 0 0 0-1 1v11a1 1 0 0 0 1 1h3v4l5-4h8a1 1 0 0 0 1-1V5a1 1 0 0 0-1-1ZM7 9h10M7 13h6',
  },
  'kind-entry': {
    group: 'kind',
    label: '词条',
    path: 'M6 3h8l4 4v14H6zM14 3v5h4M9 12h6M9 16h6',
  },
  'kind-evidence': {
    group: 'kind',
    label: '来源证据',
    path: 'M8.5 5A6 6 0 0 0 4 11v5h6v-6H6.7M18.5 5a6 6 0 0 0-4.5 6v5h6v-6h-3.3',
  },
  'kind-run': {
    group: 'kind',
    label: '运行',
    path: 'M6.5 18h4l3-12h4M6.5 18a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0ZM22.5 6a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0Z',
  },
  'kind-unknown': {
    group: 'kind',
    label: '未知节点种类',
    path: 'm12 3 9 9-9 9-9-9zM8 12v.01m4 0v.01m4 0v.01',
  },

  // ── 工作台入口 ────────────────────────────────────────────────────────────
  'pane-directory': {
    group: 'pane',
    label: '目录',
    path: 'M4 5h16M4 5v13h4M4 11h4M11 11h9M11 18h9',
  },
  'pane-graph': {
    group: 'pane',
    label: '关系图',
    path: 'm8 10 8-4m-8 8 8 4M8.5 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0ZM22 5a3 3 0 1 1-6 0 3 3 0 1 1 6 0Zm0 14a3 3 0 1 1-6 0 3 3 0 1 1 6 0Z',
  },
  'pane-preview': {
    group: 'pane',
    label: '预览',
    path: 'M3 4h18v16H3zM11 4v16M14 9h4m-4 4h4m-4 4h3',
  },

  // ── 视图控件 ─────────────────────────────────────────────────────────────
  'zoom-in': {
    group: 'view',
    label: '放大',
    path: 'M10.8 18.2a7.4 7.4 0 1 1 0-14.8 7.4 7.4 0 0 1 0 14.8zM16.2 16.2L21 21M10.8 7.8v6M7.8 10.8h6',
  },
  'zoom-out': {
    group: 'view',
    label: '缩小',
    path: 'M10.8 18.2a7.4 7.4 0 1 1 0-14.8 7.4 7.4 0 0 1 0 14.8zM16.2 16.2L21 21M7.8 10.8h6',
  },
  fit: {
    group: 'view',
    label: '恢复视图',
    path: 'M4.4 9.2V4.4h4.8M14.8 4.4h4.8v4.8M19.6 14.8v4.8h-4.8M9.2 19.6H4.4v-4.8',
  },
  reload: {
    group: 'view',
    label: '重新加载',
    path: 'M19.4 12a7.4 7.4 0 1 1-2.2-5.2M19.8 4.6v4.8h-4.8',
  },
  focus: {
    group: 'view',
    label: '聚焦邻域',
    path: 'M12 3.6v3.2M12 17.2v3.2M3.6 12h3.2M17.2 12h3.2M18.6 12a6.6 6.6 0 1 1-13.2 0 6.6 6.6 0 0 1 13.2 0',
  },

  // ── 通用 ─────────────────────────────────────────────────────────────────
  'chevron-right': {
    group: 'ui',
    label: '展开',
    path: 'M9.6 5.6l6.4 6.4-6.4 6.4',
  },
  'chevron-down': {
    group: 'ui',
    label: '收起',
    path: 'M5.6 9.6l6.4 6.4 6.4-6.4',
  },
  search: {
    group: 'ui',
    label: '搜索',
    path: 'M10.8 18.2a7.4 7.4 0 1 1 0-14.8 7.4 7.4 0 0 1 0 14.8zM16.2 16.2L21 21',
  },
  close: {
    group: 'ui',
    label: '清除',
    path: 'M6.2 6.2l11.6 11.6M17.8 6.2L6.2 17.8',
  },
  'ext-link': {
    group: 'ui',
    label: '在新标签打开',
    path: 'M14 4.6h5.4V10M19.4 4.6l-7.2 7.2M17 13.4v5a1.2 1.2 0 0 1-1.2 1.2H5.8a1.2 1.2 0 0 1-1.2-1.2V8.4a1.2 1.2 0 0 1 1.2-1.2h5',
  },
  diff: {
    group: 'ui',
    label: '版本对比',
    path: 'M8 5v14M4.8 8.2L8 5l3.2 3.2M16 19V5M12.8 15.8L16 19l3.2-3.2',
  },
  ask: {
    group: 'ui',
    label: '去对话追问',
    path: 'M4.5 12h13.5M13 6.5l5.5 5.5-5.5 5.5M5.5 6.5h4M5.5 17.5h4',
  },
  'edit-doc': {
    group: 'ui',
    label: '修订正文',
    path: 'M14 4H6a1.5 1.5 0 0 0-1.5 1.5v13A1.5 1.5 0 0 0 6 20h12a1.5 1.5 0 0 0 1.5-1.5V11M11 13l7.5-7.5 2 2L13 15h-2v-2z',
  },
}

/** 全部图标名（顺序即分组顺序，供图例与测试遍历）。 */
export const WIKI_ICON_NAMES = Object.keys(WIKI_ICONS) as WikiIconName[]

/** 取路径；未知名字返回空串（调用方不会崩，但测试会因此变红）。 */
export function iconPath(name: string | null | undefined): string {
  if (!name) return ''
  return WIKI_ICONS[name as WikiIconName]?.path ?? ''
}

/** 取中文标签；未知名字原样带回，**绝不**编一个标签。 */
export function iconLabel(name: string | null | undefined): string {
  if (!name) return ''
  return WIKI_ICONS[name as WikiIconName]?.label ?? name
}
