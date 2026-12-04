<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import AppIcon from '../ui/AppIcon.vue'
import wikiGraphShot from '../../assets/landing/wiki-graph.webp'
import reasoningCardShot from '../../assets/landing/reasoning-card.webp'

const router = useRouter()

/** 发光知识星图交互节点（悬停/点击点亮邻域连线） */
interface StarNode {
  id: string
  label: string
  x: number
  y: number
  color: string
}

const STAR_NODES: StarNode[] = [
  { id: 'center', label: '问答结论', x: 220, y: 112, color: '#2563eb' },
  { id: 'sales', label: '经营指标', x: 96, y: 54, color: '#0ea5e9' },
  { id: 'policy', label: '制度规范', x: 348, y: 52, color: '#7c3aed' },
  { id: 'cad', label: '工程图纸', x: 84, y: 174, color: '#0d9488' },
  { id: 'rule', label: '专家裁决', x: 356, y: 174, color: '#ea580c' },
  { id: 'version', label: '版本追溯', x: 220, y: 204, color: '#16a34a' },
]

const STAR_EDGES: Array<[string, string]> = [
  ['center', 'sales'],
  ['center', 'policy'],
  ['center', 'cad'],
  ['center', 'rule'],
  ['center', 'version'],
  ['sales', 'policy'],
  ['cad', 'version'],
  ['policy', 'rule'],
]

const activeStar = ref<string>('center')

function starById(id: string): StarNode {
  return STAR_NODES.find((n) => n.id === id) ?? STAR_NODES[0]
}

function isStarEdgeActive(a: string, b: string): boolean {
  return a === activeStar.value || b === activeStar.value
}

function isStarNeighbor(id: string): boolean {
  if (id === activeStar.value) return true
  return STAR_EDGES.some(
    ([a, b]) => (a === activeStar.value && b === id) || (b === activeStar.value && a === id),
  )
}

/** 实机产品截图按需灯箱（保持画廊简洁，点击可放大细看真实界面） */
const previewOpen = ref(false)
const previewTab = ref<'wiki' | 'reasoning'>('wiki')

function openPreview(tab: 'wiki' | 'reasoning'): void {
  previewTab.value = tab
  previewOpen.value = true
}

function closePreview(): void {
  previewOpen.value = false
}

function onKeydown(e: KeyboardEvent): void {
  if (e.key === 'Escape' && previewOpen.value) closePreview()
}

onMounted(() => {
  window.addEventListener('keydown', onKeydown)
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
})
</script>

<template>
  <section id="scenarios" class="gallery-sec">
    <div class="g-wrap">
      <div class="g-head">
        <span class="g-kicker">全场景多模态覆盖</span>
        <h2 class="g-title">
          文档、表格、图纸，统统变成<span class="g-hl">会思考的企业资产</span>
        </h2>
      </div>

      <div class="g-grid">
        <!-- 展厅 1（通栏大画幅）：全格式汇聚流动画 -->
        <article class="g-card span-full">
          <div class="gc-copy">
            <span class="gc-tag">全格式统一理解</span>
            <h3 class="gc-title">全格式企业资料，一站式智能打通</h3>
            <p class="gc-desc">
              无需人工反复整理搬运，多格式资料进入统一智能解析与复核闸门，自动转化为可追溯、可问答的高可信知识资产。
            </p>
            <div class="gc-actions">
              <button type="button" class="gc-btn" @click="router.push('/files')">
                <span>体验文件解析中心</span>
                <AppIcon name="chevron-right" :size="15" />
              </button>
              <button type="button" class="gc-btn-ghost" @click="router.push('/governance')">
                <span>查看数据治理闭环</span>
              </button>
            </div>
          </div>

          <!-- 原创矢量流动动画：五类文件流向发光核心，产出可信知识卡 -->
          <div class="gc-visual flow-visual" aria-hidden="true">
            <svg class="flow-svg" viewBox="0 0 560 240" fill="none">
              <defs>
                <linearGradient id="convGrad" x1="0%" y1="0%" x2="100%" y2="0%">
                  <stop offset="0%" stop-color="#60a5fa" stop-opacity="0.3" />
                  <stop offset="50%" stop-color="#2563eb" stop-opacity="0.95" />
                  <stop offset="100%" stop-color="#06b6d4" stop-opacity="0.95" />
                </linearGradient>
              </defs>

              <!-- 左侧 5 条汇聚光路 -->
              <g stroke="rgba(29, 78, 216, 0.14)" stroke-width="1.8">
                <path d="M 146 32 C 212 32, 228 120, 272 120" />
                <path d="M 146 76 C 212 76, 228 120, 272 120" />
                <path d="M 146 120 L 272 120" />
                <path d="M 146 164 C 212 164, 228 120, 272 120" />
                <path d="M 146 208 C 212 208, 228 120, 272 120" />
                <path d="M 326 120 L 392 120" />
              </g>

              <!-- 流动光粒子 -->
              <g stroke="url(#convGrad)" stroke-width="2.6" stroke-linecap="round">
                <path d="M 146 32 C 212 32, 228 120, 272 120" stroke-dasharray="22 130" class="g-stream s1" />
                <path d="M 146 76 C 212 76, 228 120, 272 120" stroke-dasharray="22 130" class="g-stream s2" />
                <path d="M 146 120 L 272 120" stroke-dasharray="22 130" class="g-stream s3" />
                <path d="M 146 164 C 212 164, 228 120, 272 120" stroke-dasharray="22 130" class="g-stream s4" />
                <path d="M 146 208 C 212 208, 228 120, 272 120" stroke-dasharray="22 130" class="g-stream s5" />
                <path d="M 326 120 L 392 120" stroke-dasharray="16 42" class="g-stream s2" />
              </g>

              <!-- 左侧 5 类资料胶囊 -->
              <g>
                <rect x="8" y="16" width="138" height="32" rx="10" fill="#ffffff" stroke="rgba(15,23,42,0.12)" />
                <circle cx="24" cy="32" r="4" fill="#2563eb" />
                <text x="36" y="37" class="fv-chip">原生 PDF 报告</text>

                <rect x="8" y="60" width="138" height="32" rx="10" fill="#ffffff" stroke="rgba(15,23,42,0.12)" />
                <circle cx="24" cy="76" r="4" fill="#0891b2" />
                <text x="36" y="81" class="fv-chip">扫描件 OCR</text>

                <rect x="8" y="104" width="138" height="32" rx="10" fill="#ffffff" stroke="rgba(15,23,42,0.12)" />
                <circle cx="24" cy="120" r="4" fill="#7c3aed" />
                <text x="36" y="125" class="fv-chip">复杂数学公式</text>

                <rect x="8" y="148" width="138" height="32" rx="10" fill="#ffffff" stroke="rgba(15,23,42,0.12)" />
                <circle cx="24" cy="164" r="4" fill="#16a34a" />
                <text x="36" y="169" class="fv-chip">Office 表格/PPT</text>

                <rect x="8" y="192" width="138" height="32" rx="10" fill="#ffffff" stroke="rgba(15,23,42,0.12)" />
                <circle cx="24" cy="208" r="4" fill="#ea580c" />
                <text x="36" y="213" class="fv-chip">CAD 工程图纸</text>
              </g>

              <!-- 中央发光解析核 -->
              <g transform="translate(298, 120)">
                <circle r="38" stroke="#2563eb" stroke-width="1.2" class="core-wave" />
                <circle r="28" fill="#1d4ed8" />
                <path d="M 0 -11 L 11 8 H -11 Z" stroke="#ffffff" stroke-width="2" stroke-linejoin="round" />
                <circle cx="0" cy="2" r="2.8" fill="#38bdf8" />
              </g>

              <!-- 右侧产出的可信知识卡片 -->
              <g transform="translate(392, 54)" class="float-card">
                <rect width="154" height="132" rx="16" fill="#ffffff" stroke="rgba(29,78,216,0.28)" stroke-width="1.5" />
                <rect x="14" y="16" width="84" height="22" rx="99" fill="rgba(21,128,61,0.12)" />
                <text x="56" y="31" text-anchor="middle" class="fv-ok">已复核可检索</text>
                <text x="16" y="64" class="fv-title">高可信知识底座</text>
                <text x="16" y="88" class="fv-sub">● 保留原页定位坐标</text>
                <text x="16" y="109" class="fv-sub">● 人工审批通过入库</text>
              </g>
            </svg>
          </div>
        </article>

        <!-- 展厅 2（左半）：动态激光扫描 CAD 工程蓝图 -->
        <article class="g-card">
          <div class="gc-visual cad-visual" aria-hidden="true">
            <svg class="cad-svg" viewBox="0 0 420 200" fill="none">
              <!-- 精密网格背景线 -->
              <line x1="20" y1="30" x2="400" y2="30" stroke="rgba(56,189,248,0.18)" stroke-dasharray="4 4" />
              <line x1="68" y1="22" x2="68" y2="176" stroke="rgba(148,163,184,0.16)" />
              <line x1="352" y1="22" x2="352" y2="176" stroke="rgba(148,163,184,0.16)" />

              <!-- 发光工程零件轮廓 -->
              <path
                d="M 68 62 H 352 V 146 H 290 V 124 H 130 V 146 H 68 Z"
                fill="rgba(56, 189, 248, 0.08)"
                stroke="#38bdf8"
                stroke-width="2"
                stroke-linejoin="round"
              />
              <!-- 中心腰形槽 -->
              <rect x="162" y="86" width="96" height="24" rx="12" fill="rgba(15,23,42,0.8)" stroke="#60a5fa" stroke-width="1.6" />

              <!-- 左侧定位孔 -->
              <circle cx="108" cy="104" r="16" fill="rgba(15,23,42,0.9)" stroke="#93c5fd" stroke-width="1.8" />
              <line x1="86" y1="104" x2="130" y2="104" stroke="#38bdf8" stroke-dasharray="3 3" />
              <line x1="108" y1="82" x2="108" y2="126" stroke="#38bdf8" stroke-dasharray="3 3" />

              <!-- 右侧核验目标孔 + 动态雷达锁定环 -->
              <circle cx="312" cy="104" r="16" fill="rgba(15,23,42,0.9)" stroke="#fb923c" stroke-width="2" />
              <circle cx="312" cy="104" r="24" stroke="#fb923c" stroke-width="1.5" stroke-dasharray="5 4" class="cad-lock" />
              <line x1="290" y1="104" x2="334" y2="104" stroke="#fb923c" stroke-dasharray="3 3" />
              <line x1="312" y1="82" x2="312" y2="126" stroke="#fb923c" stroke-dasharray="3 3" />

              <!-- 顶部尺寸标尺 -->
              <line x1="68" y1="42" x2="352" y2="42" stroke="#38bdf8" stroke-width="1.5" />
              <polygon points="68,42 76,38 76,46" fill="#38bdf8" />
              <polygon points="352,42 344,38 344,46" fill="#38bdf8" />
              <rect x="152" y="28" width="116" height="26" rx="8" fill="#0f172a" stroke="#38bdf8" stroke-width="1.4" />
              <text x="210" y="45" text-anchor="middle" class="cad-dim">120.0 mm · 合格</text>

              <!-- 左右来回扫过的垂直激光束 -->
              <rect x="0" y="22" width="4" height="154" fill="url(#cadLaser)" class="cad-scanner" />
              <defs>
                <linearGradient id="cadLaser" x1="0%" y1="0%" x2="0%" y2="100%">
                  <stop offset="0%" stop-color="#22d3ee" stop-opacity="0" />
                  <stop offset="50%" stop-color="#22d3ee" stop-opacity="0.9" />
                  <stop offset="100%" stop-color="#22d3ee" stop-opacity="0" />
                </linearGradient>
              </defs>
            </svg>
          </div>

          <div class="gc-body">
            <span class="gc-tag">工业级工程能力</span>
            <h3 class="gc-title">连 CAD 工程图纸，都能自动识图核对尺寸</h3>
            <p class="gc-desc">
              自动提取二维工程图纸图层与几何特征，把实测数据与图纸公差精准绑定，让制造与质检告别肉眼逐条核对。
            </p>
            <button
              type="button"
              class="gc-link"
              @click="router.push({ path: '/governance', query: { tab: 'cad' } })"
            >
              <span>进入图纸与尺寸核验</span>
              <AppIcon name="chevron-right" :size="15" />
            </button>
          </div>
        </article>

        <!-- 展厅 3（右半）：交互发光企业知识星图 -->
        <article class="g-card">
          <div class="gc-visual star-visual">
            <svg
              class="star-svg"
              viewBox="0 0 440 236"
              role="img"
              aria-label="企业知识图谱交互示意"
            >
              <!-- 知识关联光线 -->
              <g>
                <line
                  v-for="([a, b], i) in STAR_EDGES"
                  :key="i"
                  :x1="starById(a).x"
                  :y1="starById(a).y"
                  :x2="starById(b).x"
                  :y2="starById(b).y"
                  :stroke="isStarEdgeActive(a, b) ? '#2563eb' : 'rgba(15, 23, 42, 0.14)'"
                  :stroke-width="isStarEdgeActive(a, b) ? 2 : 1.2"
                  class="star-edge"
                />
              </g>

              <!-- 可点击/悬停节点 -->
              <g
                v-for="node in STAR_NODES"
                :key="node.id"
                class="star-node"
                :class="{
                  'is-active': activeStar === node.id,
                  'is-dim': !isStarNeighbor(node.id),
                }"
                tabindex="0"
                role="button"
                :aria-label="`聚焦知识节点：${node.label}`"
                @mouseenter="activeStar = node.id"
                @focus="activeStar = node.id"
                @click="activeStar = node.id"
                @keydown.enter.prevent="activeStar = node.id"
                @keydown.space.prevent="activeStar = node.id"
              >
                <circle
                  v-if="activeStar === node.id"
                  :cx="node.x"
                  :cy="node.y"
                  r="30"
                  :fill="node.color"
                  fill-opacity="0.14"
                  class="star-halo"
                />
                <rect
                  :x="node.x - 46"
                  :y="node.y - 18"
                  width="92"
                  height="36"
                  rx="18"
                  fill="#ffffff"
                  :stroke="activeStar === node.id ? node.color : 'rgba(15,23,42,0.16)'"
                  :stroke-width="activeStar === node.id ? 2 : 1.2"
                />
                <circle :cx="node.x - 28" :cy="node.y" r="4.5" :fill="node.color" />
                <text :x="node.x - 18" :y="node.y + 5" class="star-label">{{ node.label }}</text>
              </g>
            </svg>
          </div>

          <div class="gc-body">
            <span class="gc-tag">越用越懂业务</span>
            <h3 class="gc-title">每次问答沉淀为企业知识星图，换版自动提醒</h3>
            <p class="gc-desc">
              回答不再聊完即焚——系统自动把业务实体、指标口径、制度结论编织成图谱，悬停节点即可纵览关联脉络。
            </p>
            <div class="gc-row-links">
              <button
                type="button"
                class="gc-link"
                @click="router.push({ path: '/app', query: { panel: 'wiki' } })"
              >
                <span>探索知识图谱</span>
                <AppIcon name="chevron-right" :size="15" />
              </button>
              <button
                type="button"
                class="gc-preview-link"
                @click="openPreview('wiki')"
              >
                <AppIcon name="external" :size="14" />
                <span>看实机界面</span>
              </button>
            </div>
          </div>
        </article>
      </div>
    </div>

    <!-- 按需打开的实机界面高清灯箱 -->
    <Teleport to="body">
      <div
        v-if="previewOpen"
        class="modal"
        role="dialog"
        aria-modal="true"
        aria-label="产品实机界面预览"
        @click.self="closePreview"
      >
        <div class="modal-card">
          <div class="modal-head">
            <div class="modal-tabs">
              <button
                type="button"
                class="mtab"
                :class="{ 'is-active': previewTab === 'wiki' }"
                @click="previewTab = 'wiki'"
              >
                知识图谱实景
              </button>
              <button
                type="button"
                class="mtab"
                :class="{ 'is-active': previewTab === 'reasoning' }"
                @click="previewTab = 'reasoning'"
              >
                证据推理星链实景
              </button>
            </div>
            <button
              type="button"
              class="modal-close"
              aria-label="关闭实机界面预览"
              title="关闭实机界面预览"
              @click="closePreview"
            >
              <AppIcon name="close" :size="16" />
            </button>
          </div>
          <div class="modal-body">
            <img
              class="modal-img"
              :src="previewTab === 'wiki' ? wikiGraphShot : reasoningCardShot"
              :alt="previewTab === 'wiki' ? '知识图谱实景截图' : '证据推理星链实景截图'"
            />
          </div>
        </div>
      </div>
    </Teleport>
  </section>
</template>

<style scoped>
.gallery-sec {
  padding: 112px 0;
  background: var(--color-surface-subtle);
  border-top: 1px solid var(--color-line);
  border-bottom: 1px solid var(--color-line);
}

.g-wrap {
  max-width: 1200px;
  margin: 0 auto;
  padding: 0 36px;
}

.g-head {
  text-align: center;
  max-width: 960px;
  margin: 0 auto 52px;
}

.g-kicker {
  display: inline-block;
  font-size: 14px;
  font-weight: 600;
  color: var(--color-accent);
  padding: 5px 14px;
  border-radius: 999px;
  background: var(--color-accent-soft);
  margin-bottom: 16px;
}

.g-title {
  margin: 0;
  font-size: clamp(2rem, 3.6vw, 3rem);
  font-weight: 800;
  line-height: 1.18;
  letter-spacing: -0.03em;
  color: var(--color-text);
}

.g-hl {
  white-space: nowrap;
  background: linear-gradient(120deg, #1d4ed8 0%, #0284c7 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}

.g-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 24px;
}

.g-card {
  border-radius: 24px;
  border: 1px solid var(--color-line);
  background: #ffffff;
  box-shadow: var(--shadow-card);
  overflow: hidden;
  display: flex;
  flex-direction: column;
  transition: transform 0.22s, box-shadow 0.22s, border-color 0.22s;
}

.g-card:hover {
  transform: translateY(-4px);
  border-color: rgba(29, 78, 216, 0.24);
  box-shadow: var(--shadow-float);
}

.span-full {
  grid-column: span 2;
  display: grid;
  grid-template-columns: minmax(0, 0.92fr) minmax(0, 1.08fr);
  align-items: center;
}

.gc-copy {
  padding: 36px 34px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.gc-body {
  padding: 26px 28px 30px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  flex: 1;
}

.gc-tag {
  align-self: flex-start;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--color-accent);
  padding: 4px 11px;
  border-radius: 999px;
  background: var(--color-accent-soft);
}

.gc-title {
  margin: 0;
  font-size: 22px;
  font-weight: 800;
  line-height: 1.3;
  letter-spacing: -0.02em;
  color: var(--color-text);
}

.gc-desc {
  margin: 0;
  font-size: 15px;
  line-height: 1.72;
  color: var(--color-body);
}

.gc-actions,
.gc-row-links {
  margin-top: auto;
  padding-top: 8px;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
}

.gc-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 10px 18px;
  border-radius: 10px;
  border: none;
  background: var(--color-accent);
  color: #ffffff;
  font-family: inherit;
  font-size: 14.5px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.16s, transform 0.16s;
}

.gc-btn:hover {
  background: var(--color-accent-hover);
  transform: translateY(-1px);
}

.gc-btn-ghost {
  padding: 10px 16px;
  border-radius: 10px;
  border: 1px solid var(--color-line-strong);
  background: #ffffff;
  color: var(--color-text);
  font-family: inherit;
  font-size: 14.5px;
  font-weight: 500;
  cursor: pointer;
  transition: border-color 0.16s, color 0.16s;
}

.gc-btn-ghost:hover {
  border-color: var(--color-accent);
  color: var(--color-accent);
}

.gc-link {
  margin-top: auto;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  align-self: flex-start;
  padding: 0;
  border: none;
  background: transparent;
  color: var(--color-accent);
  font-family: inherit;
  font-size: 15px;
  font-weight: 600;
  cursor: pointer;
}

.gc-link:hover {
  color: var(--color-accent-hover);
}

.gc-preview-link {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 6px 12px;
  border-radius: 8px;
  border: 1px solid var(--color-line);
  background: var(--color-surface-subtle);
  color: var(--color-body);
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 500;
  cursor: pointer;
  transition: border-color 0.16s, color 0.16s;
}

.gc-preview-link:hover {
  border-color: var(--color-accent);
  color: var(--color-accent);
}

/* ── 展厅 1 视觉区 ── */
.flow-visual {
  padding: 24px 26px 24px 10px;
  background: radial-gradient(circle at 60% 50%, rgba(29, 78, 216, 0.06), transparent 70%);
}

.flow-svg {
  width: 100%;
  height: auto;
  display: block;
}

.fv-chip {
  font-family: var(--font-sans);
  font-size: 12.5px;
  font-weight: 600;
  fill: #1e293b;
}

.fv-ok {
  font-family: var(--font-sans);
  font-size: 11.5px;
  font-weight: 700;
  fill: #15803d;
}

.fv-title {
  font-family: var(--font-sans);
  font-size: 14.5px;
  font-weight: 700;
  fill: #0f172a;
}

.fv-sub {
  font-family: var(--font-sans);
  font-size: 12px;
  fill: #475569;
}

.g-stream {
  animation: streamMove 2.2s linear infinite;
}

.s2 {
  animation-delay: -0.45s;
}
.s3 {
  animation-delay: -0.9s;
}
.s4 {
  animation-delay: -1.35s;
}
.s5 {
  animation-delay: -1.8s;
}

@keyframes streamMove {
  from {
    stroke-dashoffset: 152;
  }
  to {
    stroke-dashoffset: 0;
  }
}

.core-wave {
  transform-box: fill-box;
  transform-origin: center;
  animation: waveOut 2.4s ease-out infinite;
}

@keyframes waveOut {
  0% {
    transform: scale(0.78);
    opacity: 0.7;
  }
  100% {
    transform: scale(1.42);
    opacity: 0;
  }
}

.float-card {
  animation: floatGentle 4.2s ease-in-out infinite;
}

@keyframes floatGentle {
  0%,
  100% {
    transform: translate(392px, 54px);
  }
  50% {
    transform: translate(392px, 48px);
  }
}

/* ── 展厅 2：深蓝 CAD 激光扫描画布 ── */
.cad-visual {
  padding: 20px 22px;
  background: linear-gradient(155deg, #0b1428 0%, #101c36 100%);
  border-bottom: 1px solid var(--color-line);
}

.cad-svg {
  width: 100%;
  height: auto;
  display: block;
}

.cad-dim {
  font-family: var(--font-sans);
  font-size: 12.5px;
  font-weight: 700;
  fill: #7dd3fc;
}

.cad-lock {
  transform-box: fill-box;
  transform-origin: center;
  animation: spinSlow 9s linear infinite;
}

@keyframes spinSlow {
  from {
    transform: rotate(0deg);
  }
  to {
    transform: rotate(360deg);
  }
}

.cad-scanner {
  animation: cadSweep 3.8s ease-in-out infinite;
}

@keyframes cadSweep {
  0%,
  100% {
    transform: translateX(48px);
    opacity: 0.25;
  }
  50% {
    transform: translateX(368px);
    opacity: 1;
  }
}

/* ── 展厅 3：交互发光知识星图 ── */
.star-visual {
  padding: 12px 18px;
  background:
    radial-gradient(circle at 50% 48%, rgba(29, 78, 216, 0.06), transparent 65%),
    #f8fafc;
  border-bottom: 1px solid var(--color-line);
}

.star-svg {
  width: 100%;
  height: auto;
  display: block;
}

.star-edge {
  transition: stroke 0.22s, stroke-width 0.22s;
}

.star-node {
  cursor: pointer;
  outline: none;
  transition: opacity 0.22s;
}

.star-node.is-dim {
  opacity: 0.48;
}

.star-node:hover {
  opacity: 1;
}

.star-label {
  font-family: var(--font-sans);
  font-size: 13px;
  font-weight: 700;
  fill: #0f172a;
}

.star-halo {
  animation: starPulse 2s ease-in-out infinite;
}

@keyframes starPulse {
  0%,
  100% {
    opacity: 0.35;
  }
  50% {
    opacity: 0.9;
  }
}

/* ── 实机界面灯箱 ── */
.modal {
  position: fixed;
  inset: 0;
  z-index: 100;
  background: rgba(15, 23, 42, 0.72);
  backdrop-filter: blur(8px);
  display: grid;
  place-items: center;
  padding: 24px;
}

.modal-card {
  width: min(1120px, 100%);
  max-height: 90vh;
  display: flex;
  flex-direction: column;
  border-radius: 20px;
  background: #ffffff;
  overflow: hidden;
  box-shadow: 0 28px 80px rgba(15, 23, 42, 0.4);
}

.modal-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 18px;
  background: var(--color-surface-subtle);
  border-bottom: 1px solid var(--color-line);
}

.modal-tabs {
  display: inline-flex;
  gap: 8px;
}

.mtab {
  padding: 7px 14px;
  border-radius: 9px;
  border: 1px solid var(--color-line);
  background: #ffffff;
  color: var(--color-body);
  font-family: inherit;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
}

.mtab.is-active {
  border-color: var(--color-accent);
  background: var(--color-accent-soft);
  color: var(--color-accent);
}

.modal-close {
  width: 34px;
  height: 34px;
  border-radius: 9px;
  border: 1px solid var(--color-line);
  background: #ffffff;
  color: var(--color-text);
  display: grid;
  place-items: center;
  cursor: pointer;
}

.modal-body {
  overflow: auto;
  background: #ffffff;
}

.modal-img {
  display: block;
  width: 100%;
  height: auto;
}

@media (max-width: 960px) {
  .g-grid,
  .span-full {
    grid-template-columns: minmax(0, 1fr);
  }
  .span-full {
    grid-column: span 1;
  }
  .flow-visual {
    padding: 0 20px 24px;
  }
}

@media (max-width: 720px) {
  .gallery-sec {
    padding: 72px 0;
  }
  .g-wrap {
    padding: 0 20px;
  }
  .gc-copy {
    padding: 26px 22px 18px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .g-stream,
  .core-wave,
  .float-card,
  .cad-lock,
  .cad-scanner,
  .star-halo {
    animation: none;
  }
}
</style>
