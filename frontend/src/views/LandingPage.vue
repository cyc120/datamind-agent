<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import AppIcon from '../components/ui/AppIcon.vue'
import BrandMark from '../components/ui/BrandMark.vue'
import type { AppIconName } from '../components/ui/appIcons'
/* 「知识图谱 / 推理卡片」那两张展示图：从本机跑着的应用里截的真图，
   放在 assets/landing/ 下，由 Vite 按 import 生成带 hash 的 URL。 */
import wikiGraphShot from '../assets/landing/wiki-graph.webp'
import reasoningCardShot from '../assets/landing/reasoning-card.webp'

const router = useRouter()

/**
 * 区块滚动。
 * 本应用路由是 hash 模式（地址栏的 # 就是路由本身），所以不能用 <a href="#xxx">
 * 做页内锚点——那会被路由当成路径解析、跳到不存在的路由后白屏。改为直接滚动，不碰地址栏。
 */
function scrollTo(id: string) {
  document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

/**
 * 去会话历史：跳工作台并带 `?panel=history`，由 MainPage 打开侧栏的历史视图并把焦点放进搜索框
 * （见 docs/CONVERSATION_HISTORY_DESIGN.md P0-1）。
 *
 * WHY 只是一个跳转参数：落地页拿不到、也不应该拿会话列表 —— 它是对外页面，
 * 在这里渲染会话标题等于把私有的对话记录搬到公开入口上。
 */
function openHistory() {
  void router.push({ path: '/app', query: { panel: 'history' } })
}

/** Hero 副标题里轮换的能力词：无空窗交叉切换，绝不出现空白蓝块。 */
const rotating = ['精准问数', '文档问答', '跨源核验'] as const
const rotatingIndex = ref(0)

/** 五项核心特性指示带：清晰可读、自动或悬停切换高亮，零模糊污渍。 */
const keywords = [
  { no: '01', label: '可解释' },
  { no: '02', label: '可溯源' },
  { no: '03', label: '跨源核验' },
  { no: '04', label: '图文对照' },
  { no: '05', label: '冲突并陈' },
] as const
const activeKeyword = ref(0)
const keywordPaused = ref(false)

let rotateTimer: number | null = null
let keywordTimer: number | null = null

onMounted(() => {
  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches
  if (reduced) return
  rotateTimer = window.setInterval(() => {
    rotatingIndex.value = (rotatingIndex.value + 1) % rotating.length
  }, 2400)
  keywordTimer = window.setInterval(() => {
    if (!keywordPaused.value) {
      activeKeyword.value = (activeKeyword.value + 1) % keywords.length
    }
  }, 1900)
})

onBeforeUnmount(() => {
  if (rotateTimer !== null) window.clearInterval(rotateTimer)
  if (keywordTimer !== null) window.clearInterval(keywordTimer)
})

/** Hero 右侧「三源核验微型互动演示台」：展示三条真实产品能力路径，点「进入工作台实跑」直接携带深链提问。 */
interface ProofDemo {
  key: 'sql' | 'rag' | 'conflict'
  label: string
  icon: AppIconName
  badge: string
  tone: 'ok' | 'info' | 'conflict'
  question: string
  mode: string
  meta: string
  sqlSnippet?: string
  rows?: Array<[string, string]>
  docTitle?: string
  docLocator?: string
  docExcerpt?: string
  conflictLeft?: { label: string; value: string; unit: string }
  conflictRight?: { label: string; value: string; unit: string }
  footnote: string
}

const PROOF_DEMOS: ProofDemo[] = [
  {
    key: 'sql',
    label: 'SQL 问数',
    icon: 'sql',
    badge: '只读 AST 门禁通过',
    tone: 'ok',
    question: '2025年销售额最高的前三个产品是什么？',
    mode: 'retail',
    meta: 'demo_retail · 指标口径已登记',
    sqlSnippet: 'SELECT p.product_name, SUM(o.net_amount) AS sales\nFROM orders o JOIN products p ON o.product_id = p.id\nWHERE o.order_date >= :d1 GROUP BY 1 ORDER BY 2 DESC LIMIT 3',
    rows: [
      ['对开门冰箱 450L', '仅工作台实时计算'],
      ['65英寸 4K 电视', '带列级血缘追踪'],
      ['平板电脑 T11', '保留只读执行轨迹'],
    ],
    footnote: '问数只发只读 SQL，参数化执行并保留完整血缘与回放记录。',
  },
  {
    key: 'rag',
    label: '文档溯源',
    icon: 'doc',
    badge: '带原文定位 · 缺证拒答',
    tone: 'info',
    question: '七天无理由退款的条件是什么？',
    mode: 'rag',
    meta: 'demo_kb · 混合检索 + 定位契约',
    docTitle: '04_售后服务与退款管理制度.pdf',
    docLocator: 'v1 · 定位块可直达原页',
    docExcerpt: '引用只附存储中确有的页码与区域定位；若材料缺失，系统显式返回「证据不足」而非凭空补全条款。',
    footnote: '点击正文角标可直达来源卡片，并在分屏星链中同步高亮对应节点。',
  },
  {
    key: 'conflict',
    label: '跨源冲突',
    icon: 'shield',
    badge: '双值并陈 · 待权威裁决',
    tone: 'conflict',
    question: '2026年9月A102工序30哪些批次温度超限？生产记录和质检报告是否一致？',
    mode: 'industrial',
    meta: 'demo_industrial × 工艺规范 PDF',
    conflictLeft: { label: '生产记录（SQL 实测）', value: '原始读数', unit: '保留原单位' },
    conflictRight: { label: '质检报告（PDF 事实）', value: '原始读数', unit: '保留原版本' },
    footnote: '两源不一致时不靠模型置信度瞎站队：冲突原值并陈，由人工登记权威规则裁决。',
  },
]

const activeProofKey = ref<ProofDemo['key']>('sql')
const activeProof = computed(() => PROOF_DEMOS.find((d) => d.key === activeProofKey.value) ?? PROOF_DEMOS[0])

function tryProofDemo(demo: ProofDemo): void {
  void router.push({ path: '/app', query: { q: demo.question, mode: demo.mode } })
}

const claims: Array<{ no: string; icon: AppIconName; label: string; desc: string }> = [
  {
    no: '01',
    icon: 'sql',
    label: 'SQL 全文可见',
    desc: '只读 AST 校验与参数化执行，生成的查询语句、快照版本与耗时透明展示。',
  },
  {
    no: '02',
    icon: 'doc',
    label: '检索片段可点回原文',
    desc: '引用直连文档版本、页码与定位坐标；证据缺失时诚实提示，绝不臆造出处。',
  },
  {
    no: '03',
    icon: 'shield',
    label: '冲突来源并陈',
    desc: '数据库实测值与报告原文冲突时保留双方原值与单位，由显式权威规则裁决。',
  },
  {
    no: '04',
    icon: 'history',
    label: '推理链路可回放',
    desc: '每次提问自动沉淀运行记录与可点击证据星链，支持随时回放与复核审计。',
  },
]

const features: Array<{ no: string; icon: AppIconName; tag: string; title: string; desc: string }> = [
  {
    no: '01',
    icon: 'graph',
    tag: 'SQL · 检索 · 验证',
    title: '可解释',
    desc: '答案不是终点。从自然语言到 SQL、检索、验证的完整推理链路，全程可回放。',
  },
  {
    no: '02',
    icon: 'doc',
    tag: '页码 · 行级 · 字段',
    title: '可溯源',
    desc: '每条证据都定位到原文页码、数据库行、字段。点开星点，回到它诞生的地方。',
  },
  {
    no: '03',
    icon: 'shield',
    tag: '双值并陈 · 权威裁决',
    title: '跨源多跳',
    desc: '结构化数据库与非结构化文档自动路由、联合核验，冲突来源并陈、保留双方原值。',
  },
]

const steps: Array<{ n: string; icon: AppIconName; t: string; d: string[] }> = [
  { n: '01', icon: 'chat', t: '理解问题', d: ['解析意图', '判断该查库', '查文档', '还是两者联合'] },
  { n: '02', icon: 'graph', t: '路由与规划', d: ['选择数据源', '生成带预算的执行计划'] },
  { n: '03', icon: 'sql', t: '执行与验证', d: ['生成 SQL', '检索片段', '逐条校验数字与引用'] },
  { n: '04', icon: 'shield', t: '答案 + 证据', d: ['输出可点击的证据图', '冲突如实呈现'] },
]
</script>

<template>
  <div class="landing">
    <!-- 顶部导航 -->
    <header class="nav">
      <div class="brand">
        <BrandMark :size="28" />
        <strong>DataMind Agent</strong>
      </div>
      <nav class="links" aria-label="页面导航">
        <a href="#principle" @click.prevent="scrollTo('principle')">原理</a>
        <a href="#features" @click.prevent="scrollTo('features')">能力</a>
        <a href="#starmap" @click.prevent="scrollTo('starmap')">星图</a>
        <a href="#how" @click.prevent="scrollTo('how')">流程</a>
      </nav>
      <div class="nav-actions">
        <!-- 会话历史：首页到历史的入口（只做跳转，绝不渲染私有会话标题/摘要）。 -->
        <button class="ghost-cta" type="button" data-testid="landing-history" @click="openHistory">
          <AppIcon name="history" :size="15" />
          <span>会话历史</span>
        </button>
        <button class="cta" type="button" @click="router.push('/app')">进入工作台</button>
      </div>
    </header>

    <!-- Hero 首屏 -->
    <section id="top" class="hero">
      <div class="hero-stack">
        <div class="hero-cols">
          <div class="hero-inner">
            <div class="hero-kicker tabular-mono">
              <AppIcon name="shield" :size="14" />
              <span>VERIFIABLE MULTIMODAL EVIDENCE ENGINE</span>
            </div>

            <h1 class="hero-title">
              <span class="title-line">多模态数据驱动</span>
              <span class="title-line"><span class="title-accent">可解释</span>精准问数</span>
            </h1>

            <p class="sub">
              DataMind Agent —— 面向数据库与知识库的
              <span class="rotator" aria-live="polite">
                <span
                  v-for="(word, idx) in rotating"
                  :key="word"
                  class="rotator-word"
                  :class="{ 'is-active': idx === rotatingIndex }"
                  :aria-hidden="idx !== rotatingIndex"
                >
                  {{ word }}
                </span>
              </span>
              智能体。每一句答案，都能回溯到它的 SQL、检索片段与原始数据。
            </p>

            <div class="hero-cta">
              <button class="primary" type="button" @click="router.push('/app')">进入工作台 →</button>
              <a class="ghost" href="#principle" @click.prevent="scrollTo('principle')">了解原理</a>
            </div>
          </div>

          <!-- 右栏：三源核验微型互动演示台（明确标明示意，一键直达工作台实跑） -->
          <aside class="proof-stage" aria-label="三源核验路径示意">
            <div class="proof-card">
              <div class="proof-top">
                <div class="proof-tabs" role="tablist" aria-label="核验场景切换">
                  <button
                    v-for="d in PROOF_DEMOS"
                    :key="d.key"
                    type="button"
                    role="tab"
                    class="proof-tab"
                    :class="{ 'is-active': activeProofKey === d.key }"
                    :aria-selected="activeProofKey === d.key"
                    @click="activeProofKey = d.key"
                  >
                    <AppIcon :name="d.icon" :size="14" />
                    <span>{{ d.label }}</span>
                  </button>
                </div>
                <span class="proof-sample-tag tabular-mono">交互示意</span>
              </div>

              <div class="proof-body blueprint-grid">
                <div class="proof-q-row">
                  <span class="proof-q-label tabular-mono">Q</span>
                  <p class="proof-q">{{ activeProof.question }}</p>
                </div>

                <div class="proof-status-row">
                  <span class="proof-badge" :class="`tone-${activeProof.tone}`">
                    <AppIcon :name="activeProof.tone === 'ok' ? 'check' : activeProof.tone === 'conflict' ? 'alert' : 'doc'" :size="14" />
                    <span>{{ activeProof.badge }}</span>
                  </span>
                  <span class="proof-meta tabular-mono">{{ activeProof.meta }}</span>
                </div>

                <!-- 场景 1：SQL -->
                <template v-if="activeProof.key === 'sql'">
                  <pre class="proof-sql tabular-mono">{{ activeProof.sqlSnippet }}</pre>
                  <div class="proof-rows">
                    <div v-for="(r, idx) in activeProof.rows" :key="idx" class="proof-row">
                      <span class="pr-idx tabular-mono">0{{ idx + 1 }}</span>
                      <span class="pr-name">{{ r[0] }}</span>
                      <span class="pr-val tabular-mono">{{ r[1] }}</span>
                    </div>
                  </div>
                </template>

                <!-- 场景 2：文档溯源 -->
                <template v-else-if="activeProof.key === 'rag'">
                  <div class="proof-doc">
                    <div class="pd-head">
                      <AppIcon name="doc" :size="15" />
                      <strong>{{ activeProof.docTitle }}</strong>
                      <span class="pd-loc tabular-mono">{{ activeProof.docLocator }}</span>
                    </div>
                    <p class="pd-quote">{{ activeProof.docExcerpt }}</p>
                  </div>
                </template>

                <!-- 场景 3：跨源冲突 -->
                <template v-else>
                  <div class="proof-versus">
                    <div class="pv-side">
                      <span class="pv-title">{{ activeProof.conflictLeft?.label }}</span>
                      <strong class="pv-val tabular-mono">{{ activeProof.conflictLeft?.value }}</strong>
                      <span class="pv-unit">{{ activeProof.conflictLeft?.unit }}</span>
                    </div>
                    <span class="pv-mid" aria-hidden="true">对</span>
                    <div class="pv-side">
                      <span class="pv-title">{{ activeProof.conflictRight?.label }}</span>
                      <strong class="pv-val tabular-mono">{{ activeProof.conflictRight?.value }}</strong>
                      <span class="pv-unit">{{ activeProof.conflictRight?.unit }}</span>
                    </div>
                  </div>
                </template>

                <p class="proof-foot">{{ activeProof.footnote }}</p>
              </div>

              <div class="proof-bar">
                <button type="button" class="proof-run" @click="tryProofDemo(activeProof)">
                  <span>用此问题进入工作台实跑</span>
                  <AppIcon name="chevron-right" :size="15" />
                </button>
              </div>
            </div>
          </aside>
        </div>

        <!-- 五项精密能力指示带（全清晰可读、零模糊） -->
        <div
          class="keyword-strip"
          aria-label="核心特性"
          @mouseenter="keywordPaused = true"
          @mouseleave="keywordPaused = false"
        >
          <button
            v-for="(kw, idx) in keywords"
            :key="kw.no"
            type="button"
            class="kw-item"
            :class="{ 'is-active': idx === activeKeyword }"
            @mouseenter="activeKeyword = idx"
            @focus="activeKeyword = idx"
            @click="activeKeyword = idx"
          >
            <span class="kw-no tabular-mono">{{ kw.no }}</span>
            <span class="kw-label">{{ kw.label }}</span>
          </button>
        </div>
      </div>
    </section>

    <!-- 原理：2×2 精密原则矩阵 -->
    <section id="principle" class="section">
      <div class="sec-head">
        <div class="eyebrow tabular-mono">WHY DATAMIND</div>
        <h2 class="sec-heading">
          答案要经得起追问——<span class="heading-accent">看看我们</span>
        </h2>
        <p class="sec-note">
          AI 黑箱？一句话进去，一个答案出来——中间发生了什么，没人知道。我们把每一条推导都落到可核验的证据上。
        </p>
      </div>

      <div class="claims-grid">
        <article v-for="c in claims" :key="c.no" class="claim-card">
          <div class="claim-top">
            <span class="claim-no tabular-mono">{{ c.no }}</span>
            <span class="claim-icon"><AppIcon :name="c.icon" :size="16" /></span>
          </div>
          <h3 class="claim-title">{{ c.label }}</h3>
          <p class="claim-desc">{{ c.desc }}</p>
        </article>
      </div>
    </section>

    <!-- 能力：三个关键词（紧凑三列瑞士精密卡片） -->
    <section id="features" class="section-band">
      <div class="section">
        <div class="sec-head">
          <div class="eyebrow tabular-mono">CAPABILITIES</div>
          <h2 class="sec-heading">三个关键词</h2>
          <p class="sec-note">从问题拆解到跨源核验，每一步都有据可查、有迹可循。</p>
        </div>

        <div class="cap-grid">
          <article v-for="f in features" :key="f.title" class="cap-card">
            <div class="cap-head">
              <span class="cap-icon"><AppIcon :name="f.icon" :size="18" /></span>
              <span class="cap-tag tabular-mono">{{ f.tag }}</span>
              <span class="cap-no tabular-mono">{{ f.no }}</span>
            </div>
            <h3 class="cap-title">{{ f.title }}</h3>
            <p class="cap-desc">{{ f.desc }}</p>
          </article>
        </div>
      </div>
    </section>

    <!-- 知识图谱与推理卡片：两张新版真实产品截图并排 -->
    <section id="starmap" class="section">
      <div class="sec-head">
        <div class="eyebrow tabular-mono">WIKI &amp; REASONING</div>
        <h2 class="sec-heading">图谱看结构，卡片看依据</h2>
        <p class="sec-note">
          一张是当前授权范围图：节点是词条，连线是词条之间已保存的关系。另一张是一次问答的证据轨迹：一条答案主张、它的来源文档与检索片段，连线表示推导关系。
        </p>
      </div>

      <div class="showcase">
        <figure class="showcase-item">
          <div class="showcase-frame">
            <img
              class="showcase-img"
              :src="wikiGraphShot"
              alt="知识图谱：当前授权范围内的词条与它们之间的关系"
              decoding="async"
            />
          </div>
          <figcaption class="showcase-cap">知识图谱 · 当前授权范围图</figcaption>
        </figure>

        <figure class="showcase-item">
          <div class="showcase-frame">
            <img
              class="showcase-img"
              :src="reasoningCardShot"
              alt="证据轨迹：答案主张、来源文档与检索片段连成的推理链"
              decoding="async"
            />
          </div>
          <figcaption class="showcase-cap">证据轨迹 · 推理链与检索片段</figcaption>
        </figure>
      </div>
    </section>

    <!-- 流程：浅雾精密四步流水线（内容直出，无需翻转猜内容） -->
    <section id="how" class="section-band">
      <div class="section">
        <div class="sec-head">
          <div class="eyebrow tabular-mono">HOW IT WORKS</div>
          <h2 class="sec-heading">一条问题，四步落地</h2>
          <p class="sec-note">所有问答都经过受控路由、只读执行与显式证据校验，拒绝跳过步骤的拍脑袋回答。</p>
        </div>

        <ol class="steps-grid">
          <li
            v-for="s in steps"
            :key="s.n"
            class="step-card"
            :data-testid="`how-card-${s.n}`"
          >
            <div class="step-top">
              <span class="step-no tabular-mono">{{ s.n }}</span>
              <span class="step-icon"><AppIcon :name="s.icon" :size="16" /></span>
            </div>
            <h3 class="step-title">{{ s.t }}</h3>
            <ul class="step-points">
              <li v-for="line in s.d" :key="line">{{ line }}</li>
            </ul>
          </li>
        </ol>
      </div>
    </section>

    <!-- 底部精装收口 CTA -->
    <section id="try" class="final">
      <div class="final-card blueprint-grid">
        <BrandMark :size="36" />
        <h2 class="final-title">现在就问一句，看证据如何点亮</h2>
        <p class="final-note">
          直接进入工作台体验自然语言问数、文档溯源定位与跨源冲突核验，全部链路可点击回放。
        </p>
        <div class="final-actions">
          <button class="primary" type="button" @click="router.push('/app')">开始体验 →</button>
          <button
            class="ghost"
            type="button"
            @click="router.push({ path: '/app', query: { panel: 'wiki' } })"
          >
            浏览知识图谱
          </button>
        </div>
      </div>
    </section>

    <footer class="foot">
      <span>DataMind Agent · 多模态数据驱动的可解释精准问数/问答智能体</span>
      <span>演示数据，不代表真实生产环境</span>
    </footer>
  </div>
</template>

<style scoped>
.landing {
  background: var(--color-void);
  color: var(--color-text);
  overflow-x: hidden;
}

/* ── 顶栏导航 ── */
.nav {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  z-index: 50;
  display: flex;
  align-items: center;
  gap: 28px;
  padding: 13px 40px;
  background: rgba(255, 255, 255, 0.92);
  backdrop-filter: blur(14px);
  border-bottom: 1px solid var(--color-line);
}
.brand {
  display: flex;
  align-items: center;
  gap: 10px;
}
.brand strong {
  font-size: 16px;
  font-weight: 600;
  letter-spacing: -0.015em;
  color: var(--color-text);
}
.links {
  display: flex;
  gap: 24px;
  margin-left: auto;
}
.links a {
  color: var(--color-body);
  text-decoration: none;
  font-size: 14.5px;
  font-weight: 500;
  transition: color 0.15s;
}
.links a:hover {
  color: var(--color-accent);
}
.nav-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}
.ghost-cta {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 7px 14px;
  border-radius: 9px;
  border: 1px solid var(--color-line-strong);
  background: var(--color-panel);
  color: var(--color-body);
  box-shadow: var(--shadow-xs);
  font-family: inherit;
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s, background 0.15s;
}
.ghost-cta:hover {
  border-color: var(--color-accent);
  color: var(--color-accent);
  background: var(--color-accent-soft);
}
.cta {
  padding: 8px 16px;
  border-radius: 9px;
  border: 1px solid transparent;
  background: var(--color-accent);
  color: #ffffff;
  box-shadow: var(--shadow-xs);
  font-family: inherit;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.15s;
}
.cta:hover {
  background: var(--color-accent-hover);
}

/* ── Hero 首屏 ── */
.hero {
  position: relative;
  padding: 112px 0 0;
}
.hero-stack {
  width: 100%;
  max-width: 1320px;
  margin: 0 auto;
  padding: 0 40px 48px;
}
.hero-cols {
  display: grid;
  grid-template-columns: minmax(0, 1.1fr) minmax(380px, 0.9fr);
  gap: 44px;
  align-items: center;
}
.hero-inner {
  min-width: 0;
  text-align: left;
}
.hero-kicker {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 5px 12px;
  border-radius: 999px;
  border: 1px solid var(--color-line);
  background: var(--color-panel);
  color: var(--color-accent);
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.08em;
  box-shadow: var(--shadow-xs);
}
.hero-title {
  margin: 18px 0 20px;
  font-size: clamp(2.6rem, 5.2vw, 4.4rem);
  font-weight: 800;
  line-height: 1.1;
  letter-spacing: -0.03em;
  color: var(--color-text);
}
.title-line {
  display: block;
}
.title-accent {
  color: var(--color-accent);
}
.sub {
  margin: 0;
  max-width: 580px;
  color: var(--color-body);
  font-size: clamp(1rem, 1.15vw, 1.14rem);
  line-height: 1.85;
}
/* 无空窗交叉切换词槽：所有词共占同一 grid cell，绝不出现空白蓝块 */
.rotator {
  display: inline-grid;
  align-items: center;
  justify-items: center;
  vertical-align: baseline;
  margin: 0 4px;
  padding: 1px 11px;
  border-radius: 8px;
  border: 1px solid rgba(29, 78, 216, 0.2);
  background: var(--color-accent-soft);
  color: var(--color-accent);
  font-weight: 600;
  overflow: hidden;
}
.rotator-word {
  grid-area: 1 / 1;
  white-space: nowrap;
  opacity: 0;
  transform: translateY(38%);
  transition: opacity 0.28s ease, transform 0.28s cubic-bezier(0.22, 1, 0.36, 1);
}
.rotator-word.is-active {
  opacity: 1;
  transform: translateY(0);
}
.hero-cta {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-top: 28px;
}
.primary {
  padding: 12px 26px;
  border: 1px solid transparent;
  border-radius: 10px;
  background: var(--color-accent);
  color: #ffffff;
  box-shadow: var(--shadow-card);
  font-family: inherit;
  font-size: 16px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.15s, transform 0.15s;
}
.primary:hover {
  background: var(--color-accent-hover);
  transform: translateY(-1px);
}
.ghost {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 12px 24px;
  border-radius: 10px;
  border: 1px solid var(--color-line-strong);
  color: var(--color-text);
  text-decoration: none;
  font-family: inherit;
  font-size: 16px;
  font-weight: 500;
  background: var(--color-panel);
  box-shadow: var(--shadow-xs);
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s, background 0.15s;
}
.ghost:hover {
  border-color: var(--color-accent);
  color: var(--color-accent);
  background: var(--color-accent-soft);
}

/* ── Hero 右栏：三源核验微型互动演示台 ── */
.proof-stage {
  min-width: 0;
}
.proof-card {
  border: 1px solid var(--color-line-strong);
  border-radius: 18px;
  background: var(--color-panel);
  box-shadow: var(--shadow-float);
  overflow: hidden;
}
.proof-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 10px 14px;
  background: var(--color-surface-subtle);
  border-bottom: 1px solid var(--color-line);
}
.proof-tabs {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
}
.proof-tab {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 11px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  color: var(--color-body);
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 500;
  cursor: pointer;
  transition: background 0.15s, color 0.15s, border-color 0.15s;
}
.proof-tab:hover {
  color: var(--color-text);
  background: rgba(15, 23, 42, 0.04);
}
.proof-tab.is-active {
  background: var(--color-panel);
  border-color: var(--color-line);
  color: var(--color-accent);
  font-weight: 600;
  box-shadow: var(--shadow-xs);
}
.proof-sample-tag {
  font-size: 12px;
  color: var(--color-muted);
  padding: 2px 7px;
  border-radius: 6px;
  background: var(--color-panel);
  border: 1px solid var(--color-line);
  white-space: nowrap;
}
.proof-body {
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.proof-q-row {
  display: flex;
  align-items: flex-start;
  gap: 9px;
}
.proof-q-label {
  flex-shrink: 0;
  width: 24px;
  height: 24px;
  border-radius: 7px;
  display: grid;
  place-items: center;
  font-size: 12.5px;
  font-weight: 700;
  background: var(--color-ink);
  border: 1px solid var(--color-line);
  color: var(--color-text);
}
.proof-q {
  margin: 0;
  font-size: 14.5px;
  font-weight: 600;
  line-height: 1.55;
  color: var(--color-text);
}
.proof-status-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.proof-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 10px;
  border-radius: 999px;
  font-size: 13.5px;
  font-weight: 600;
}
.proof-badge.tone-ok {
  background: var(--color-ok-soft);
  color: var(--color-ok);
}
.proof-badge.tone-info {
  background: var(--color-accent-soft);
  color: var(--color-accent);
}
.proof-badge.tone-conflict {
  background: var(--color-conflict-soft);
  color: var(--color-conflict);
}
.proof-meta {
  font-size: 13px;
  color: var(--color-muted);
}
.proof-sql {
  margin: 0;
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid var(--color-line);
  background: var(--color-surface-subtle);
  color: var(--color-text);
  font-size: 12.5px;
  line-height: 1.6;
  overflow-x: auto;
}
.proof-rows {
  display: flex;
  flex-direction: column;
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-panel);
  overflow: hidden;
}
.proof-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 12px;
  font-size: 13.5px;
  border-bottom: 1px solid var(--color-line);
}
.proof-row:last-child {
  border-bottom: none;
}
.pr-idx {
  color: var(--color-accent);
  font-weight: 600;
}
.pr-name {
  flex: 1;
  color: var(--color-text);
  font-weight: 500;
}
.pr-val {
  color: var(--color-muted);
  font-size: 13px;
}
.proof-doc {
  padding: 12px 14px;
  border-radius: 12px;
  border: 1px solid var(--color-line);
  background: var(--color-panel);
}
.pd-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
  font-size: 13.5px;
  color: var(--color-text);
  margin-bottom: 8px;
}
.pd-head :deep(svg) {
  color: var(--color-accent);
}
.pd-loc {
  margin-left: auto;
  font-size: 12.5px;
  color: var(--color-muted);
  padding: 1px 7px;
  border-radius: 6px;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-line);
}
.pd-quote {
  margin: 0;
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--color-surface-subtle);
  font-size: 13.5px;
  line-height: 1.65;
  color: var(--color-body);
}
.proof-versus {
  display: flex;
  align-items: stretch;
  gap: 8px;
}
.pv-side {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid var(--color-line);
  background: var(--color-panel);
}
.pv-title {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--color-text);
}
.pv-val {
  font-size: 16px;
  color: var(--color-conflict);
}
.pv-unit {
  font-size: 13.5px;
  color: var(--color-muted);
}
.pv-mid {
  align-self: center;
  flex-shrink: 0;
  width: 28px;
  height: 28px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  font-size: 13.5px;
  font-weight: 700;
  background: var(--color-conflict-soft);
  color: var(--color-conflict);
  border: 1px solid rgba(194, 65, 12, 0.28);
}
.proof-foot {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--color-muted);
}
.proof-bar {
  padding: 10px 14px;
  background: var(--color-surface-subtle);
  border-top: 1px solid var(--color-line);
  display: flex;
  justify-content: flex-end;
}
.proof-run {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 7px 14px;
  border-radius: 9px;
  border: 1px solid transparent;
  background: var(--color-accent);
  color: #ffffff;
  box-shadow: var(--shadow-xs);
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.15s;
}
.proof-run:hover {
  background: var(--color-accent-hover);
}

/* ── 五项清晰精密特性带（取代模糊 TrueFocus） ── */
.keyword-strip {
  margin-top: 44px;
  padding: 10px;
  border: 1px solid var(--color-line);
  border-radius: 14px;
  background: var(--color-surface-subtle);
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 8px;
}
.kw-item {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--color-muted);
  font-family: inherit;
  font-size: 15px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.18s, border-color 0.18s, color 0.18s, box-shadow 0.18s;
}
.kw-item:hover {
  color: var(--color-text);
  background: rgba(255, 255, 255, 0.7);
}
.kw-item.is-active {
  background: var(--color-panel);
  border-color: rgba(29, 78, 216, 0.34);
  color: var(--color-text);
  box-shadow: var(--shadow-xs);
}
.kw-no {
  font-size: 12px;
  font-weight: 600;
  color: var(--color-muted);
}
.kw-item.is-active .kw-no {
  color: var(--color-accent);
}

/* ── 通用区块 ── */
.section-band {
  background: var(--color-surface-subtle);
  border-top: 1px solid var(--color-line);
  border-bottom: 1px solid var(--color-line);
}
.section {
  padding: 72px 40px;
  max-width: 1320px;
  margin: 0 auto;
}
.sec-head {
  text-align: left;
  max-width: 720px;
  margin-bottom: 36px;
}
.eyebrow {
  font-size: 12.5px;
  font-weight: 600;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--color-accent);
  margin-bottom: 10px;
}
.sec-heading {
  margin: 0;
  font-size: clamp(1.75rem, 3vw, 2.5rem);
  font-weight: 800;
  line-height: 1.2;
  letter-spacing: -0.025em;
  color: var(--color-text);
}
.heading-accent {
  color: var(--color-accent);
}
.sec-note {
  margin: 12px 0 0;
  max-width: 660px;
  color: var(--color-body);
  font-size: 15.5px;
  line-height: 1.75;
}

/* ── 原理 2×2 精密卡片矩阵 ── */
.claims-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 18px;
}
.claim-card {
  padding: 22px 24px;
  border: 1px solid var(--color-line);
  border-radius: 16px;
  background: var(--color-panel);
  box-shadow: var(--shadow-card);
  transition: border-color 0.15s, box-shadow 0.15s, transform 0.15s;
}
.claim-card:hover {
  border-color: var(--color-line-strong);
  box-shadow: var(--shadow-float);
  transform: translateY(-1px);
}
.claim-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 14px;
}
.claim-no {
  font-size: 13px;
  font-weight: 700;
  color: var(--color-accent);
  padding: 2px 8px;
  border-radius: 6px;
  background: var(--color-accent-soft);
}
.claim-icon {
  width: 34px;
  height: 34px;
  border-radius: 9px;
  display: grid;
  place-items: center;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-line);
  color: var(--color-body);
}
.claim-title {
  margin: 0 0 8px;
  font-size: 18px;
  font-weight: 700;
  color: var(--color-text);
  letter-spacing: -0.015em;
}
.claim-desc {
  margin: 0;
  font-size: 14.5px;
  line-height: 1.7;
  color: var(--color-body);
}

/* ── 能力：三列并排能力卡片 ── */
.cap-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 20px;
}
.cap-card {
  display: flex;
  flex-direction: column;
  padding: 24px 24px 26px;
  border: 1px solid var(--color-line);
  border-radius: 16px;
  background: var(--color-panel);
  box-shadow: var(--shadow-card);
  transition: border-color 0.15s, box-shadow 0.15s, transform 0.15s;
}
.cap-card:hover {
  border-color: rgba(29, 78, 216, 0.3);
  box-shadow: var(--shadow-float);
  transform: translateY(-2px);
}
.cap-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 18px;
}
.cap-icon {
  width: 38px;
  height: 38px;
  border-radius: 10px;
  display: grid;
  place-items: center;
  background: var(--color-accent-soft);
  color: var(--color-accent);
  border: 1px solid rgba(29, 78, 216, 0.16);
  flex-shrink: 0;
}
.cap-tag {
  font-size: 12px;
  color: var(--color-muted);
  padding: 2px 8px;
  border-radius: 6px;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-line);
}
.cap-no {
  margin-left: auto;
  font-size: 13px;
  font-weight: 700;
  color: var(--color-muted);
}
.cap-title {
  margin: 0 0 10px;
  font-size: 22px;
  font-weight: 750;
  letter-spacing: -0.02em;
  color: var(--color-text);
}
.cap-desc {
  margin: 0;
  font-size: 15px;
  line-height: 1.75;
  color: var(--color-body);
}

/* ── 知识图谱 / 推理卡片真实截图 ── */
.showcase {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 24px;
  align-items: start;
}
.showcase-item {
  margin: 0;
  min-width: 0;
}
.showcase-frame {
  border: 1px solid var(--color-line);
  border-radius: 16px;
  background: var(--color-panel);
  box-shadow: var(--shadow-float);
  overflow: hidden;
  aspect-ratio: 16 / 10;
}
.showcase-img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
  object-position: top left;
}
.showcase-cap {
  margin: 12px 2px 0;
  color: var(--color-muted);
  font-size: 14px;
}

/* ── 流程：四步精密流水线卡（内容直出） ── */
.steps-grid {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 18px;
}
.step-card {
  display: flex;
  flex-direction: column;
  padding: 22px 20px 24px;
  border: 1px solid var(--color-line);
  border-radius: 16px;
  background: var(--color-panel);
  box-shadow: var(--shadow-card);
  transition: border-color 0.15s, box-shadow 0.15s, transform 0.15s;
}
.step-card:hover {
  border-color: rgba(29, 78, 216, 0.34);
  box-shadow: var(--shadow-float);
  transform: translateY(-2px);
}
.step-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16px;
}
.step-no {
  font-size: 13px;
  font-weight: 700;
  color: var(--color-accent);
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--color-accent-soft);
  border: 1px solid rgba(29, 78, 216, 0.18);
}
.step-icon {
  width: 32px;
  height: 32px;
  border-radius: 8px;
  display: grid;
  place-items: center;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-line);
  color: var(--color-body);
}
.step-title {
  margin: 0 0 12px;
  font-size: 18px;
  font-weight: 700;
  letter-spacing: -0.015em;
  color: var(--color-text);
}
.step-points {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.step-points li {
  position: relative;
  padding-left: 13px;
  font-size: 14px;
  line-height: 1.6;
  color: var(--color-body);
}
.step-points li::before {
  content: '';
  position: absolute;
  left: 0;
  top: 0.62em;
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--color-accent);
  opacity: 0.55;
}

/* ── 底部精装收口 CTA ── */
.final {
  padding: 72px 40px 80px;
  max-width: 1320px;
  margin: 0 auto;
}
.final-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  padding: 52px 32px;
  border: 1px solid var(--color-line);
  border-radius: 22px;
  background-color: var(--color-panel);
  box-shadow: var(--shadow-float);
}
.final-title {
  margin: 18px 0 10px;
  font-size: clamp(1.6rem, 2.8vw, 2.3rem);
  font-weight: 800;
  letter-spacing: -0.025em;
  color: var(--color-text);
}
.final-note {
  margin: 0 0 26px;
  max-width: 540px;
  color: var(--color-body);
  font-size: 15px;
  line-height: 1.75;
}
.final-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 12px;
}

/* ── 页脚 ── */
.foot {
  border-top: 1px solid var(--color-line);
  padding: 24px 40px;
  display: flex;
  flex-wrap: wrap;
  gap: 8px 24px;
  justify-content: space-between;
  color: var(--color-muted);
  font-size: 13.5px;
}

@media (max-width: 1080px) {
  .hero-cols {
    grid-template-columns: minmax(0, 1fr);
    gap: 28px;
  }
  .steps-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 900px) {
  .nav {
    padding: 13px 20px;
  }
  .links {
    display: none;
  }
  .hero {
    padding: 96px 0 0;
  }
  .hero-stack,
  .section,
  .final {
    padding-left: 20px;
    padding-right: 20px;
  }
  .keyword-strip {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .claims-grid,
  .cap-grid,
  .showcase,
  .steps-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .foot {
    padding: 22px 20px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .rotator-word {
    transition: none;
  }
}
</style>
