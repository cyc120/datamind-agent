import type { AppIconName } from '../ui/appIcons'

/* ============================================================================
 * 面向甲方与业务决策者的发布会级展示数据：
 * 零代码、零术语、零小字注释，只保留直观商业价值、场景画面与真实可体验入口。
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

export const SQL_VISUAL_BARS = [
  { rank: 'TOP 1', name: '对开门冰箱 450L', width: 92, tag: '核心爆款' },
  { rank: 'TOP 2', name: '65 英寸 4K 电视', width: 76, tag: '高增长品类' },
  { rank: 'TOP 3', name: '平板电脑 T11', width: 61, tag: '稳定主力' },
] as const

export const VALUE_PILLARS: Array<{ icon: AppIconName; title: string; desc: string }> = [
  {
    icon: 'shield',
    title: '绝不编造，底线清晰',
    desc: '有证据才下结论，缺材料就坦诚拒答，让管理层敢用 AI 辅助真实决策。',
  },
  {
    icon: 'locate',
    title: '一键追根，眼见为实',
    desc: '点一下答案角标，立刻亮起数据来源与文档原页位置，审查只需三秒。',
  },
  {
    icon: 'wiki',
    title: '知识沉淀，越用越强',
    desc: '每次问答自动编织成企业专属知识图谱，文件更新自动提醒复核。',
  },
]

export type EngineSceneKey = 'parallel' | 'heal' | 'shield'

export interface EngineScene {
  key: EngineSceneKey
  label: string
  tagline: string
  badge: string
  tone: 'emerald' | 'amber' | 'orange'
  summary: string
}

export const ENGINE_SCENES: EngineScene[] = [
  {
    key: 'parallel',
    label: '双源并行加速',
    tagline: '数据库与文档同时出发，毫秒级汇合',
    badge: '并行协同中',
    tone: 'emerald',
    summary: '面对跨部门复杂提问，系统自动拆分路线，让业务数据库与制度文档库同步运算、瞬间合流。',
  },
  {
    key: 'heal',
    label: '局部精准自愈',
    tagline: '单路波动自动修复，健康分支稳如磐石',
    badge: '零误改自愈',
    tone: 'amber',
    summary: '某一环节遇到识别波动时，只针对异常节点精准复查，绝不推翻已验证正确的业务数据。',
  },
  {
    key: 'shield',
    label: '冲突主动护航',
    tagline: '遇到数据矛盾即刻拦截，绝不替您瞎猜',
    badge: '风险已拦截',
    tone: 'orange',
    summary: '当生产台账与质检报告口径冲突时，引擎自动亮起安全护盾，原样呈现双方证据等待人工确认。',
  },
]

export const KEYNOTE_STATS = [
  { target: 3097, suffix: '+', label: '全链路质量验证', sub: '核心能力均经严格回归验收' },
  { target: 10, suffix: ' 万行', label: '毫秒级联表问数', sub: '大规模业务库只读秒级响应' },
  { target: 100, suffix: '%', label: '并发稳定通过', sub: '多团队同时提问依然从容顺畅' },
  { target: 0, suffix: ' 盲目瞎猜', label: '缺证拒答 · 冲突并陈', sub: '知情权与决定权完整交还业务' },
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
