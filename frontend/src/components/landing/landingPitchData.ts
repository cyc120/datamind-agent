import type { AppIconName } from '../ui/appIcons'

/* ============================================================================
 * 首页发布会级展示与交互数据：
 * 面向业务决策者与技术评审，强调真实能力边界、交互可感知与一键直达工作台。
 * ========================================================================== */

export type CinemaActKey = 'sql' | 'rag' | 'conflict'

export interface CinemaAct {
  key: CinemaActKey
  stepNo: string
  tabTitle: string
  tabSubtitle: string
  icon: AppIconName
  mode: string
  question: string
  headline: string
  badge: string
  accent: 'blue' | 'cyan' | 'amber'
  sourceLeft: string
  sourceRight: string
  ctaLabel: string
}

export const CINEMA_ACTS: CinemaAct[] = [
  {
    key: 'sql',
    stepNo: '01',
    tabTitle: '智能问数',
    tabSubtitle: '说人话，直出精准报表',
    icon: 'sql',
    mode: 'retail',
    question: '2025 年销售额最高的前三个产品是什么？',
    headline: '直连企业业务库，只读安全核验，秒出可追溯榜单',
    badge: '只读安全 · 口径锁定',
    accent: 'blue',
    sourceLeft: '企业业务库',
    sourceRight: '指标口径库',
    ctaLabel: '用此问题进入工作台体验',
  },
  {
    key: 'rag',
    stepNo: '02',
    tabTitle: '文档溯源',
    tabSubtitle: '百页制度，一键锁原页',
    icon: 'doc',
    mode: 'rag',
    question: '七天无理由退款的条件是什么？',
    headline: '精准锁定制度原文所在页与条款区域，缺据绝不瞎编',
    badge: '原页定位 · 零幻觉拒答',
    accent: 'cyan',
    sourceLeft: '企业制度库',
    sourceRight: '原页定位雷达',
    ctaLabel: '去工作台试试文档溯源',
  },
  {
    key: 'conflict',
    stepNo: '03',
    tabTitle: '跨源核验',
    tabSubtitle: '数据打架，坦诚护航',
    icon: 'shield',
    mode: 'industrial',
    question: '2026年9月A102工序30哪些批次温度超限？生产记录和质检报告是否一致？',
    headline: '系统与报告数值冲突时绝不盲目站队，保留原值交由专家拍板',
    badge: '双值并陈 · 专家裁决',
    accent: 'amber',
    sourceLeft: '生产实测数据',
    sourceRight: '质检报告原件',
    ctaLabel: '体验工业跨源核验场景',
  },
]

export interface SqlVisualBar {
  rank: string
  name: string
  width: number
  tag: string
  category: string
  verifyNote: string
  sourceFocus: 'left' | 'right'
}

export const SQL_VISUAL_BARS: SqlVisualBar[] = [
  {
    rank: 'TOP 1',
    name: '对开门冰箱 450L',
    width: 92,
    tag: '核心爆款',
    category: '大家电 · 销售主表 orders',
    verifyNote: '只读查询直出 · 口径排除已取消订单 · 已通过数值一致性校验',
    sourceFocus: 'left',
  },
  {
    rank: 'TOP 2',
    name: '65 英寸 4K 电视',
    width: 76,
    tag: '高增长品类',
    category: '影音数码 · 销售主表 orders',
    verifyNote: '自动对齐 2025 统计时间窗 · 关联商品维表确认品类归属',
    sourceFocus: 'right',
  },
  {
    rank: 'TOP 3',
    name: '平板电脑 T11',
    width: 61,
    tag: '稳定主力',
    category: '智能终端 · 销售主表 orders',
    verifyNote: '支持在工作台展开完整 SQL 语句、执行快照与证据星链',
    sourceFocus: 'left',
  },
]

export const SQL_VERIFY_STEPS = [
  { step: '01', title: '只读安全守卫', detail: '拦截任何写入/变更语句，严格在授权只读库上执行' },
  { step: '02', title: '指标口径绑定', detail: '自动匹配销售额定义与有效订单过滤条件，避免口径漂移' },
  { step: '03', title: '数值落盘核验', detail: '最终自然语言回答中的每个数字均核对原始查询结果行' },
] as const

export interface RagClauseItem {
  id: 'condition' | 'refund'
  marker: string
  label: string
  chapter: string
  page: string
  quote: string
  answerLine: string
}

export const RAG_CLAUSES: RagClauseItem[] = [
  {
    id: 'condition',
    marker: '[1]',
    label: '适用条件',
    chapter: '第 4 章 · 4.1 退换货门槛',
    page: '第 3 页 · 坐标锚点已锁定',
    quote: '商品完好、配件及包装齐全，且自签收次日起七日内支持无理由退换货。',
    answerLine: '签收七日内且商品完好支持无理由退换',
  },
  {
    id: 'refund',
    marker: '[2]',
    label: '退款路径',
    chapter: '第 4 章 · 4.3 退款时效',
    page: '第 4 页 · 坐标锚点已锁定',
    quote: '仓检验收通过后，凭订单记录于 1–3 个工作日内按原支付路径全额退回。',
    answerLine: '验收后按原支付渠道原路退回',
  },
]

export interface ConflictSourceItem {
  id: 'mes' | 'report'
  title: string
  state: string
  chip: string
  detail: string
  meta: string
}

export const CONFLICT_SOURCES: ConflictSourceItem[] = [
  {
    id: 'mes',
    title: '生产实测记录',
    state: '保留实测原值',
    chip: '原始单位与采集时间',
    detail: '来自工业只读数据库实时测量表，完整保留传感器单位、采集时间与所属工序版本。',
    meta: '数据源：demo_industrial · 只读快照',
  },
  {
    id: 'report',
    title: '质检报告原件',
    state: '保留报告原值',
    chip: '原文版本与页码定位',
    detail: '来自已复核 PDF 质检报告结构化抽取，附带原文坐标页框与修订版本号，绝不篡改。',
    meta: '数据源：质检报告原件 · 坐标可追溯',
  },
]

/* ── Chapter 2 · 交互对照场景 ── */
export type ContrastScenarioKey = 'metric' | 'policy' | 'conflict'

export interface ContrastScenario {
  key: ContrastScenarioKey
  tabLabel: string
  icon: AppIconName
  question: string
  oldBubble: string
  oldPoints: string[]
  newSummary: string
  newHint: string
  citationTitle: string
  citationSource: string
  citationExcerpt: string
  newPoints: string[]
}

export const CONTRAST_SCENARIOS: ContrastScenario[] = [
  {
    key: 'metric',
    tabLabel: '问经营数字',
    icon: 'sql',
    question: '2025 年销售额最高的前三个产品是什么？',
    oldBubble: '“根据行业趋势推测，销售额最高的应该是主力旗舰机型，大约占比……”',
    oldPoints: [
      '数字怎么算的、含不含退单，完全无从核对',
      '没有绑定实时业务库，极易编造过时或虚构数值',
      '无法复现查询口径，财务与业务对不上账',
    ],
    newSummary: '已直连只读业务库核验，按有效订单口径输出 TOP 3 榜单',
    newHint: '点击角标预览完整来源快照',
    citationTitle: '只读 SQL 核验快照 · orders',
    citationSource: '数据口径：已排除取消单 · 零写入守卫',
    citationExcerpt: '查询结果行与自然语言回答逐项比对一致，支持一键展开推理星链查看每条明细。',
    newPoints: [
      '直连只读业务库，口径透明、查询语句与结果可复现',
      '回答中每个数字强制对齐真实查询行，杜绝幻觉估算',
      '一键展开推理星链，三秒复核表血缘与执行快照',
    ],
  },
  {
    key: 'policy',
    tabLabel: '查制度条款',
    icon: 'doc',
    question: '七天无理由退款的条件是什么？',
    oldBubble: '“一般电商都支持 7 天退货，拆封了大概率也可以退，具体看客服……”',
    oldPoints: [
      '把通用互联网经验当成企业内部制度，误导一线执行',
      '回答不标页码不标版本，审核人员还得手动翻几十页 PDF',
      '文档里明明没写，模型却照样自信满满地编一段条款',
    ],
    newSummary: '已锁定《售后服务与退款管理制度》第 4 章原文条款',
    newHint: '点击角标预览原页定位信息',
    citationTitle: '《售后服务与退款管理制度》· 第 3–4 页',
    citationSource: '原文定位：PDF 坐标框已锚定 · 含版本核验',
    citationExcerpt: '“商品完好、配件及包装齐全，且签收七日内支持无理由退换，验收后原路退回。”',
    newPoints: [
      '引用精准锚定原文档页码、章节路径与原文摘录',
      '未核验扫描 OCR 自动给出诚实提示，绝不冒充已校对',
      '文档中找不到确凿依据时坦诚拒答，底线清晰',
    ],
  },
  {
    key: 'conflict',
    tabLabel: '遇数据冲突',
    icon: 'shield',
    question: 'A102 工序 30 生产记录与质检报告温度是否一致？',
    oldBubble: '“综合来看温度基本达标，两者差异不大，建议以系统记录为准。”',
    oldPoints: [
      '两边数值打架时，大模型悄悄替你盲选一边掩盖风险',
      '直接吞掉原始单位与版本差异，质检追溯时死无对证',
      '没有专家裁决留痕，无法满足工业合规与审计要求',
    ],
    newSummary: '检测到跨源数值分歧，已启动安全护盾并完整并陈原值',
    newHint: '点击角标查看双值并陈依据',
    citationTitle: '跨源冲突核验表 · 生产台账 ↔ 质检报告',
    citationSource: '状态：双方原值完整保留 · 支持专家权威规则裁决',
    citationExcerpt: '同时呈现数据库实测原值、报告抽取原值与适用工艺版本，交由审批规则显式裁决。',
    newPoints: [
      '生产台账与质检报告冲突时绝不瞎猜，双方原值并陈呈现',
      '单位换算与工艺生效版本严格按确定性规则校验',
      '支持在「数据治理」中登记专家权威规则并全程留痕',
    ],
  },
]

export const VALUE_PILLARS: Array<{
  icon: AppIconName
  title: string
  desc: string
  actionLabel: string
  to: string
}> = [
  {
    icon: 'shield',
    title: '绝不编造，底线清晰',
    desc: '有证据才下结论，缺材料就坦诚拒答，让管理层真正敢用 AI 辅助真实业务决策。',
    actionLabel: '进入问数工作台',
    to: '/app',
  },
  {
    icon: 'locate',
    title: '一键追根，眼见为实',
    desc: '点一下答案角标，立刻亮起数据来源与文档原页位置，并排对照审查只需三秒。',
    actionLabel: '查看运行与轨迹',
    to: '/runs',
  },
  {
    icon: 'wiki',
    title: '知识沉淀，越用越强',
    desc: '每次高价值问答沉淀为可溯源、可编审的企业知识库，源文档换版时自动提醒复核。',
    actionLabel: '浏览知识库',
    to: '/app?panel=wiki',
  },
]

/* ── Chapter 3 · 智能调度引擎交互场景 ── */
export type EngineSceneKey = 'parallel' | 'heal' | 'shield'
export type EngineNodeId = 'query' | 'sql' | 'doc' | 'verify'

export interface EngineScene {
  key: EngineSceneKey
  label: string
  tagline: string
  badge: string
  tone: 'emerald' | 'amber' | 'orange'
  summary: string
  nodeDetails: Record<EngineNodeId, { title: string; status: string; detail: string }>
}

export const ENGINE_SCENES: EngineScene[] = [
  {
    key: 'parallel',
    label: '双源并行加速',
    tagline: '数据库与文档同时出发，毫秒级汇合',
    badge: '并行协同中',
    tone: 'emerald',
    summary: '面对跨部门复杂提问，系统自动拆分路线，让业务数据库与制度文档库同步运算、瞬间合流。',
    nodeDetails: {
      query: {
        title: '企业自然提问 · 意图路由器',
        status: '自动拆分多路任务',
        detail: '先理解提问意图与授权范围，区分闲聊、纯问数、纯文档检索还是跨源联合核验。',
      },
      sql: {
        title: '业务数据库通道 · 只读并行',
        status: '只读安全执行中',
        detail: '生成受控只读 SQL 并校验语法与表权限，与文档检索并行推进，互不阻塞等待。',
      },
      doc: {
        title: '企业文档与图纸 · 原页定位',
        status: '多模态召回定位',
        detail: '同步检索 PDF、Office 与工程图纸切片，保留页码、章节与坐标锚点信息。',
      },
      verify: {
        title: '跨源交叉核验 · 可信合成',
        status: '输出带证答案',
        detail: '将数据库行与文档摘录汇入证据图谱，逐项校验数字与引用角标后呈现答案。',
      },
    },
  },
  {
    key: 'heal',
    label: '局部精准自愈',
    tagline: '单路波动自动修复，健康分支稳如磐石',
    badge: '零误改自愈',
    tone: 'amber',
    summary: '某一环节遇到识别波动时，只针对异常节点精准复查，绝不推翻已验证正确的业务数据。',
    nodeDetails: {
      query: {
        title: '企业自然提问 · 预算与状态守护',
        status: '有界修复调度',
        detail: '记录各支路检查点与修复预算，确保异常定位在可控步骤内完成，杜绝死循环。',
      },
      sql: {
        title: '业务数据库通道 · 健康锁定',
        status: '已验证结果直接复用',
        detail: '健康支路的已核验查询结果被完整锁定，局部修复绝不重跑、绝不误改正确数字。',
      },
      doc: {
        title: '企业文档与图纸 · 定点自愈',
        status: '仅对该分支复检',
        detail: '检测到检索片段缺口或条件偏差时，只重调异常支路补齐证据，其余结果纹丝不动。',
      },
      verify: {
        title: '结果复核通过 · 全程留痕',
        status: '零误改 · 轨迹可审',
        detail: '合并锁定结果与自愈后的新证据，每一步修复动作均写入执行轨迹供事后审计。',
      },
    },
  },
  {
    key: 'shield',
    label: '冲突主动护航',
    tagline: '遇到数据矛盾即刻拦截，绝不替您瞎猜',
    badge: '风险已拦截',
    tone: 'orange',
    summary: '当生产台账与质检报告口径冲突时，引擎自动亮起安全护盾，原样呈现双方证据等待人工确认。',
    nodeDetails: {
      query: {
        title: '企业自然提问 · 冲突敏感识别',
        status: '双源一致性任务',
        detail: '自动识别批次、工序与适用版本时间窗，确保两边证据处于同一可比上下文。',
      },
      sql: {
        title: '业务数据库通道 · 实测原值保全',
        status: '保留数据库原值',
        detail: '完整拉取生产测量记录与原始单位，拒绝做未经注册的近似换算或悄悄四舍五入。',
      },
      doc: {
        title: '企业文档与图纸 · 报告原值保全',
        status: '保留质检报告原值',
        detail: '保留报告原件中的原始记录值与页码出处，同时记录版本生效区间供交叉比对。',
      },
      verify: {
        title: '冲突安全护盾 · 禁止盲猜',
        status: '已拦截 · 双值并陈',
        detail: '在缺乏人工批准的权威裁决规则前，坚决拒绝替模型选边站，把决定权完整交还业务专家。',
      },
    },
  },
]

/* ── Chapter 4 · 多模态展厅交互数据 ── */
export interface FormatPipelineItem {
  id: 'pdf' | 'ocr' | 'formula' | 'office' | 'cad'
  label: string
  color: string
  y: number
  badge: string
  cardTitle: string
  bullet1: string
  bullet2: string
}

export const FORMAT_PIPELINE_ITEMS: FormatPipelineItem[] = [
  {
    id: 'pdf',
    label: '原生 PDF 报告',
    color: '#2563eb',
    y: 32,
    badge: '坐标锚点已保留',
    cardTitle: 'PDF 原页精准定位',
    bullet1: '保留点坐标与章节层级',
    bullet2: '旋转页护栏绝不画错框',
  },
  {
    id: 'ocr',
    label: '扫描件 OCR',
    color: '#0891b2',
    y: 76,
    badge: '未核验明确标示',
    cardTitle: '扫描件诚实识别底座',
    bullet1: '区分原生与 OCR 文本',
    bullet2: '未复核显式提示核对原图',
  },
  {
    id: 'formula',
    label: '复杂数学公式',
    color: '#7c3aed',
    y: 120,
    badge: '公式结构保真',
    cardTitle: '公式与指标口径还原',
    bullet1: '识别公式并还原结构表达',
    bullet2: '缺失模型如实记录解析缺口',
  },
  {
    id: 'office',
    label: 'Office 表格/PPT',
    color: '#16a34a',
    y: 164,
    badge: '跨页结构完整',
    cardTitle: '文档与表格保真解析',
    bullet1: '保留表格行列与页序结构',
    bullet2: '合并格与隐藏表如实披露',
  },
  {
    id: 'cad',
    label: 'CAD 工程图纸',
    color: '#ea580c',
    y: 208,
    badge: '几何公差可绑定',
    cardTitle: 'DXF 图层与尺寸核验',
    bullet1: '提取图层实体与声明尺寸',
    bullet2: '人工复核关联后参与比对',
  },
]

export interface CadFeaturePoint {
  id: 'length' | 'leftHole' | 'rightHole'
  label: string
  value: string
  statusText: string
  tone: 'ok' | 'info' | 'warn'
  detail: string
  cx: number
  cy: number
}

export const CAD_FEATURE_POINTS: CadFeaturePoint[] = [
  {
    id: 'length',
    label: '总长基准尺寸',
    value: '120.0 mm · 合格',
    statusText: '已在公差带内',
    tone: 'ok',
    detail: '图面声明尺寸 120.0 ± 0.2 mm，实测值 120.08 mm，满足公差要求。',
    cx: 210,
    cy: 42,
  },
  {
    id: 'leftHole',
    label: '左侧定位孔',
    value: 'Ø16.0 H7 · 已关联',
    statusText: '实体句柄已确认',
    tone: 'info',
    detail: '标注文本与目标圆几何实体复核确认一致，可直接参与批次尺寸比对。',
    cx: 108,
    cy: 104,
  },
  {
    id: 'rightHole',
    label: '右侧核验目标孔',
    value: 'Ø16.0 · 雷达锁定',
    statusText: '支持人工复核闸门',
    tone: 'warn',
    detail: '几何测量值绝不冒充图面公差，候选关联需经人工确认后方生效。',
    cx: 312,
    cy: 104,
  },
]

export interface StarNode {
  id: string
  label: string
  x: number
  y: number
  color: string
  role: string
  summary: string
}

export const STAR_NODES: StarNode[] = [
  {
    id: 'center',
    label: '问答结论',
    x: 220,
    y: 112,
    color: '#2563eb',
    role: '核心词条',
    summary: '由真实运行沉淀出的候选知识词条，所有主张均绑定来源引用与版本。',
  },
  {
    id: 'sales',
    label: '经营指标',
    x: 96,
    y: 54,
    color: '#0ea5e9',
    role: '数据口径',
    summary: '记录关键指标计算口径、只读快照与关联报表，确保跨部门口径一致。',
  },
  {
    id: 'policy',
    label: '制度规范',
    x: 348,
    y: 52,
    color: '#7c3aed',
    role: '条款依据',
    summary: '锚定企业规章制度的精确章节与页码，源文档修订后自动标示待复核。',
  },
  {
    id: 'cad',
    label: '工程图纸',
    x: 84,
    y: 174,
    color: '#0d9488',
    role: '图纸资产',
    summary: '连接 DXF 图纸版本、几何特征与公差标准，支撑制造与质检协同。',
  },
  {
    id: 'rule',
    label: '专家裁决',
    x: 356,
    y: 174,
    color: '#ea580c',
    role: '权威规则',
    summary: '当多源数据存在分歧时，记录经审批生效的权威优先规则与裁决理由。',
  },
  {
    id: 'version',
    label: '版本追溯',
    x: 220,
    y: 204,
    color: '#16a34a',
    role: '变更护航',
    summary: '追踪文档与图纸的每次换版，避免历史结论在旧依据失效后继续误导团队。',
  },
]

export const STAR_EDGES: Array<[string, string]> = [
  ['center', 'sales'],
  ['center', 'policy'],
  ['center', 'cad'],
  ['center', 'rule'],
  ['center', 'version'],
  ['sales', 'policy'],
  ['cad', 'version'],
  ['policy', 'rule'],
]

/* ── Chapter 5 · 实力数据与收口 ── */
export const KEYNOTE_STATS = [
  { icon: 'check' as AppIconName, target: 3097, suffix: '+', label: '全链路质量验证', sub: '核心能力均经严格回归验收' },
  { icon: 'sql' as AppIconName, target: 10, suffix: ' 万行', label: '毫秒级联表问数', sub: '大规模业务库只读秒级响应' },
  { icon: 'sparkles' as AppIconName, target: 100, suffix: '%', label: '并发稳定通过', sub: '多团队同时提问依然从容顺畅' },
  { icon: 'shield' as AppIconName, target: 0, suffix: ' 盲目瞎猜', label: '缺证拒答 · 冲突并陈', sub: '知情权与决定权完整交还业务' },
] as const

export const CLOSING_PROMPTS = [
  {
    icon: 'sql' as AppIconName,
    tag: '经营问数',
    title: '2025 年销售额 TOP3 产品',
    question: '2025年销售额最高的前三个产品是什么？',
    mode: 'retail',
  },
  {
    icon: 'doc' as AppIconName,
    tag: '制度快查',
    title: '七天无理由退款适用条件',
    question: '七天无理由退款的条件是什么？',
    mode: 'rag',
  },
  {
    icon: 'shield' as AppIconName,
    tag: '质量核验',
    title: '生产记录与质检报告一致性',
    question: '2026年9月A102工序30哪些批次温度超限？生产记录和质检报告是否一致？',
    mode: 'industrial',
  },
] as const
