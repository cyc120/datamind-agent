<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import AppIcon from '../ui/AppIcon.vue'
import wikiGraphShot from '../../assets/landing/wiki-graph.webp'
import reasoningCardShot from '../../assets/landing/reasoning-card.webp'
import {
  CAD_FEATURE_POINTS,
  FORMAT_PIPELINE_ITEMS,
  STAR_EDGES,
  STAR_NODES,
  type CadFeaturePoint,
  type FormatPipelineItem,
  type StarNode,
} from './landingPitchData'

const router = useRouter()

/** 展厅 1：5 类多格式文件交互聚焦 */
const activeFormatId = ref<FormatPipelineItem['id']>('pdf')
const activeFormat = computed<FormatPipelineItem>(
  () => FORMAT_PIPELINE_ITEMS.find((f) => f.id === activeFormatId.value) ?? FORMAT_PIPELINE_ITEMS[0],
)

/** 展厅 2：CAD 蓝图 3 个工程要素交互锁定 */
const activeCadId = ref<CadFeaturePoint['id']>('rightHole')
const activeCad = computed<CadFeaturePoint>(
  () => CAD_FEATURE_POINTS.find((c) => c.id === activeCadId.value) ?? CAD_FEATURE_POINTS[0],
)

/** 展厅 3：发光知识星图交互节点 + 邻域关联透视 */
const activeStar = ref<string>('center')

function starById(id: string): StarNode {
  return STAR_NODES.find((n) => n.id === id) ?? STAR_NODES[0]
}

const activeStarNode = computed<StarNode>(() => starById(activeStar.value))

const activeStarNeighbors = computed<StarNode[]>(() => {
  const neighborIds = new Set<string>()
  for (const [a, b] of STAR_EDGES) {
    if (a === activeStar.value) neighborIds.add(b)
    else if (b === activeStar.value) neighborIds.add(a)
  }
  return STAR_NODES.filter((n) => neighborIds.has(n.id))
})

function isStarEdgeActive(a: string, b: string): boolean {
  return a === activeStar.value || b === activeStar.value
}

function isStarNeighbor(id: string): boolean {
  if (id === activeStar.value) return true
  return STAR_EDGES.some(
    ([a, b]) => (a === activeStar.value && b === id) || (b === activeStar.value && a === id),
  )
}

function formatPathD(y: number): string {
  return y === 120 ? 'M 146 120 L 272 120' : `M 146 ${y} C 212 ${y}, 228 120, 272 120`
}

/** 实机产品截图按需灯箱（支持 Esc 关闭 + ←/→ 切换两张实景图） */
const previewOpen = ref(false)
const previewTab = ref<'wiki' | 'reasoning'>('wiki')

function openPreview(tab: 'wiki' | 'reasoning'): void {
  previewTab.value = tab
  previewOpen.value = true
}

function closePreview(): void {
  previewOpen.value = false
}

function goPreviewTarget(): void {
  const target =
    previewTab.value === 'wiki'
      ? { path: '/app', query: { panel: 'wiki' } }
      : { path: '/app' }
  closePreview()
  void router.push(target)
}

function onKeydown(e: KeyboardEvent): void {
  if (!previewOpen.value) return
  if (e.key === 'Escape') {
    closePreview()
  } else if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
    e.preventDefault()
    previewTab.value = previewTab.value === 'wiki' ? 'reasoning' : 'wiki'
  }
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
        <p class="g-sub">
          点击或悬停下方任意文件格式、图纸尺寸标注或星图节点，即可现场体验多模态解析与图谱追溯细节。
        </p>
      </div>

      <div class="g-grid">
        <!-- 展厅 1（通栏大画幅）：可交互 5 格式汇聚流 -->
        <article class="g-card span-full">
          <div class="gc-copy">
            <span class="gc-tag">全格式统一理解</span>
            <h3 class="gc-title">全格式企业资料，一站式智能打通</h3>
            <p class="gc-desc">
              无需人工反复整理搬运，多格式资料进入统一智能解析与复核闸门，自动转化为可追溯、可问答的高可信知识资产。
            </p>
            <div class="gc-format-pills" role="tablist" aria-label="切换资料格式预览">
              <button
                v-for="fmt in FORMAT_PIPELINE_ITEMS"
                :key="fmt.id"
                type="button"
                role="tab"
                class="fp-pill"
                :class="{ 'is-active': activeFormatId === fmt.id }"
                :aria-selected="activeFormatId === fmt.id"
                @mouseenter="activeFormatId = fmt.id"
                @click="activeFormatId = fmt.id"
              >
                <span class="fp-dot" :style="{ background: fmt.color }" aria-hidden="true" />
                <span>{{ fmt.label }}</span>
              </button>
            </div>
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

          <!-- 原创矢量流动动画：随点击/悬停实时切换聚焦光路与右侧产出卡片 -->
          <div class="gc-visual flow-visual">
            <svg class="flow-svg" viewBox="0 0 584 240" fill="none" role="img" :aria-label="`多格式解析示意：${activeFormat.label}`">
              <defs>
                <linearGradient id="sg-conv-grad" x1="0%" y1="0%" x2="100%" y2="0%">
                  <stop offset="0%" stop-color="#60a5fa" stop-opacity="0.3" />
                  <stop offset="50%" stop-color="#2563eb" stop-opacity="0.95" />
                  <stop offset="100%" stop-color="#06b6d4" stop-opacity="0.95" />
                </linearGradient>
              </defs>

              <!-- 左侧 5 条汇聚光路 -->
              <g>
                <path
                  v-for="fmt in FORMAT_PIPELINE_ITEMS"
                  :key="`track-${fmt.id}`"
                  :d="formatPathD(fmt.y)"
                  :stroke="activeFormatId === fmt.id ? fmt.color : 'rgba(29, 78, 216, 0.14)'"
                  :stroke-opacity="activeFormatId === fmt.id ? 0.55 : 1"
                  :stroke-width="activeFormatId === fmt.id ? 2.4 : 1.6"
                />
                <path d="M 326 120 L 392 120" stroke="rgba(29, 78, 216, 0.24)" stroke-width="2" />
              </g>

              <!-- 流动光粒子 -->
              <g stroke-linecap="round">
                <path
                  v-for="(fmt, idx) in FORMAT_PIPELINE_ITEMS"
                  :key="`stream-${fmt.id}`"
                  :d="formatPathD(fmt.y)"
                  :stroke="activeFormatId === fmt.id ? fmt.color : 'url(#sg-conv-grad)'"
                  :stroke-opacity="activeFormatId === fmt.id ? 1 : 0.35"
                  :stroke-width="activeFormatId === fmt.id ? 3.2 : 2.1"
                  stroke-dasharray="22 130"
                  class="g-stream"
                  :class="`s${idx + 1}`"
                />
                <path
                  d="M 326 120 L 392 120"
                  :stroke="activeFormat.color"
                  stroke-width="3"
                  stroke-dasharray="16 42"
                  class="g-stream s2"
                />
              </g>

              <!-- 左侧 5 类可交互资料胶囊 -->
              <g>
                <g
                  v-for="fmt in FORMAT_PIPELINE_ITEMS"
                  :key="`chip-${fmt.id}`"
                  class="svg-chip-btn"
                  role="button"
                  tabindex="0"
                  :aria-label="`聚焦资料格式：${fmt.label}`"
                  @mouseenter="activeFormatId = fmt.id"
                  @focus="activeFormatId = fmt.id"
                  @click="activeFormatId = fmt.id"
                  @keydown.enter.prevent="activeFormatId = fmt.id"
                  @keydown.space.prevent="activeFormatId = fmt.id"
                >
                  <rect
                    x="8"
                    :y="fmt.y - 16"
                    width="138"
                    height="32"
                    rx="10"
                    :fill="activeFormatId === fmt.id ? '#eff6ff' : '#ffffff'"
                    :stroke="activeFormatId === fmt.id ? fmt.color : 'rgba(15,23,42,0.12)'"
                    :stroke-width="activeFormatId === fmt.id ? 1.8 : 1"
                  />
                  <circle cx="24" :cy="fmt.y" r="4.2" :fill="fmt.color" />
                  <text x="36" :y="fmt.y + 5" class="fv-chip">{{ fmt.label }}</text>
                </g>
              </g>

              <!-- 中央发光解析核 -->
              <g transform="translate(298, 120)">
                <circle r="38" :stroke="activeFormat.color" stroke-width="1.3" class="core-wave" />
                <circle r="28" fill="#1d4ed8" />
                <path d="M 0 -11 L 11 8 H -11 Z" stroke="#ffffff" stroke-width="2" stroke-linejoin="round" />
                <circle cx="0" cy="2" r="2.8" fill="#38bdf8" />
              </g>

              <!-- 右侧产出的可信知识卡片（随左侧格式实时切换） -->
              <g transform="translate(390, 50)" class="float-card">
                <rect
                  width="184"
                  height="140"
                  rx="16"
                  fill="#ffffff"
                  :stroke="activeFormat.color"
                  stroke-opacity="0.45"
                  stroke-width="1.6"
                />
                <rect x="14" y="15" width="112" height="22" rx="99" fill="rgba(21,128,61,0.12)" />
                <text x="70" y="30" text-anchor="middle" class="fv-ok">{{ activeFormat.badge }}</text>
                <text x="15" y="64" class="fv-title">{{ activeFormat.cardTitle }}</text>
                <text x="15" y="90" class="fv-sub">● {{ activeFormat.bullet1 }}</text>
                <text x="15" y="113" class="fv-sub">● {{ activeFormat.bullet2 }}</text>
              </g>
            </svg>
          </div>
        </article>

        <!-- 展厅 2（左半）：可交互激光扫描 CAD 工程蓝图 -->
        <article class="g-card">
          <div class="gc-visual cad-visual">
            <svg class="cad-svg" viewBox="0 0 420 200" fill="none" role="img" :aria-label="`CAD 图纸尺寸核验：${activeCad.label}`">
              <defs>
                <linearGradient id="sg-cad-laser" x1="0%" y1="0%" x2="0%" y2="100%">
                  <stop offset="0%" stop-color="#22d3ee" stop-opacity="0" />
                  <stop offset="50%" stop-color="#22d3ee" stop-opacity="0.9" />
                  <stop offset="100%" stop-color="#22d3ee" stop-opacity="0" />
                </linearGradient>
              </defs>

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
              <rect x="162" y="86" width="96" height="24" rx="12" fill="rgba(15,23,42,0.82)" stroke="#60a5fa" stroke-width="1.6" />

              <!-- 左侧定位孔（可点击聚焦） -->
              <g
                class="cad-hotspot"
                role="button"
                tabindex="0"
                aria-label="检查左侧定位孔"
                @mouseenter="activeCadId = 'leftHole'"
                @focus="activeCadId = 'leftHole'"
                @click="activeCadId = 'leftHole'"
                @keydown.enter.prevent="activeCadId = 'leftHole'"
                @keydown.space.prevent="activeCadId = 'leftHole'"
              >
                <circle
                  cx="108"
                  cy="104"
                  r="16"
                  fill="rgba(15,23,42,0.9)"
                  :stroke="activeCadId === 'leftHole' ? '#38bdf8' : '#93c5fd'"
                  :stroke-width="activeCadId === 'leftHole' ? 2.4 : 1.8"
                />
                <circle
                  v-if="activeCadId === 'leftHole'"
                  cx="108"
                  cy="104"
                  r="24"
                  stroke="#38bdf8"
                  stroke-width="1.6"
                  stroke-dasharray="5 4"
                  class="cad-lock"
                />
                <line x1="86" y1="104" x2="130" y2="104" stroke="#38bdf8" stroke-dasharray="3 3" />
                <line x1="108" y1="82" x2="108" y2="126" stroke="#38bdf8" stroke-dasharray="3 3" />
              </g>

              <!-- 右侧核验目标孔（可点击聚焦） -->
              <g
                class="cad-hotspot"
                role="button"
                tabindex="0"
                aria-label="检查右侧核验目标孔"
                @mouseenter="activeCadId = 'rightHole'"
                @focus="activeCadId = 'rightHole'"
                @click="activeCadId = 'rightHole'"
                @keydown.enter.prevent="activeCadId = 'rightHole'"
                @keydown.space.prevent="activeCadId = 'rightHole'"
              >
                <circle
                  cx="312"
                  cy="104"
                  r="16"
                  fill="rgba(15,23,42,0.9)"
                  :stroke="activeCadId === 'rightHole' ? '#fb923c' : '#fdba74'"
                  :stroke-width="activeCadId === 'rightHole' ? 2.4 : 1.8"
                />
                <circle
                  v-if="activeCadId === 'rightHole'"
                  cx="312"
                  cy="104"
                  r="24"
                  stroke="#fb923c"
                  stroke-width="1.6"
                  stroke-dasharray="5 4"
                  class="cad-lock"
                />
                <line x1="290" y1="104" x2="334" y2="104" stroke="#fb923c" stroke-dasharray="3 3" />
                <line x1="312" y1="82" x2="312" y2="126" stroke="#fb923c" stroke-dasharray="3 3" />
              </g>

              <!-- 顶部尺寸标尺（可点击聚焦） -->
              <g
                class="cad-hotspot"
                role="button"
                tabindex="0"
                aria-label="检查总长基准尺寸"
                @mouseenter="activeCadId = 'length'"
                @focus="activeCadId = 'length'"
                @click="activeCadId = 'length'"
                @keydown.enter.prevent="activeCadId = 'length'"
                @keydown.space.prevent="activeCadId = 'length'"
              >
                <line x1="68" y1="42" x2="352" y2="42" stroke="#38bdf8" stroke-width="1.5" />
                <polygon points="68,42 76,38 76,46" fill="#38bdf8" />
                <polygon points="352,42 344,38 344,46" fill="#38bdf8" />
                <rect
                  x="134"
                  y="27"
                  width="152"
                  height="28"
                  rx="8"
                  fill="#0f172a"
                  :stroke="activeCadId === 'length' ? '#34d399' : '#38bdf8'"
                  :stroke-width="activeCadId === 'length' ? 2 : 1.4"
                />
                <text x="210" y="45" text-anchor="middle" class="cad-dim">{{ activeCad.value }}</text>
              </g>

              <!-- 左右来回扫过的垂直激光束 -->
              <rect x="0" y="22" width="4" height="154" fill="url(#sg-cad-laser)" class="cad-scanner" />
            </svg>

            <!-- CAD 实时要素选择与公差状态条 -->
            <div class="cad-hud">
              <div class="cad-hud-tabs">
                <button
                  v-for="pt in CAD_FEATURE_POINTS"
                  :key="pt.id"
                  type="button"
                  class="cad-chip"
                  :class="{ 'is-active': activeCadId === pt.id }"
                  @click="activeCadId = pt.id"
                >
                  {{ pt.label }}
                </button>
              </div>
              <p class="cad-hud-note">
                <span class="cad-status-pill" :class="`tone-${activeCad.tone}`">{{ activeCad.statusText }}</span>
                <span>{{ activeCad.detail }}</span>
              </p>
            </div>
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

        <!-- 展厅 3（右半）：交互发光企业知识星图 + 实时节点关联透视 -->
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
                  :stroke="isStarEdgeActive(a, b) ? activeStarNode.color : 'rgba(15, 23, 42, 0.14)'"
                  :stroke-width="isStarEdgeActive(a, b) ? 2.2 : 1.2"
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

            <!-- 节点关联透视条：可一键跳转到相邻节点 -->
            <div class="star-hud">
              <div class="sh-head">
                <span class="sh-dot" :style="{ background: activeStarNode.color }" aria-hidden="true" />
                <strong>{{ activeStarNode.label }}</strong>
                <span class="sh-role">{{ activeStarNode.role }}</span>
                <div class="sh-neighbors">
                  <button
                    v-for="nb in activeStarNeighbors"
                    :key="nb.id"
                    type="button"
                    class="sh-nb-btn"
                    @click="activeStar = nb.id"
                  >
                    → {{ nb.label }}
                  </button>
                </div>
              </div>
              <p class="sh-desc">{{ activeStarNode.summary }}</p>
            </div>
          </div>

          <div class="gc-body">
            <span class="gc-tag">越用越懂业务</span>
            <h3 class="gc-title">每次问答沉淀为企业知识库，换版自动提醒</h3>
            <p class="gc-desc">
              回答不再聊完即焚——系统把业务实体、指标口径、规范条款与核验结论整理为结构化词条，支持三列关系脉络、原页溯源与在线编审发布。
            </p>
            <div class="gc-row-links">
              <button
                type="button"
                class="gc-link"
                @click="router.push({ path: '/app', query: { panel: 'wiki' } })"
              >
                <span>进入知识库</span>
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

    <!-- 按需打开的实机界面高清灯箱（带丝滑过渡 + 键盘 ←/→ 切换 + 直达入口） -->
    <Teleport to="body">
      <Transition name="modal-fade">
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
              <div class="modal-tabs" role="tablist" aria-label="切换实机界面截图">
                <button
                  type="button"
                  role="tab"
                  class="mtab"
                  :class="{ 'is-active': previewTab === 'wiki' }"
                  :aria-selected="previewTab === 'wiki'"
                  @click="previewTab = 'wiki'"
                >
                  知识库实景
                </button>
                <button
                  type="button"
                  role="tab"
                  class="mtab"
                  :class="{ 'is-active': previewTab === 'reasoning' }"
                  :aria-selected="previewTab === 'reasoning'"
                  @click="previewTab = 'reasoning'"
                >
                  证据推理星链实景
                </button>
              </div>
              <div class="modal-right">
                <button type="button" class="modal-go" @click="goPreviewTarget">
                  <span>进入真实界面</span>
                  <AppIcon name="chevron-right" :size="14" />
                </button>
                <button
                  type="button"
                  class="modal-close"
                  aria-label="关闭实机界面预览"
                  title="关闭实机界面预览（Esc）"
                  @click="closePreview"
                >
                  <AppIcon name="close" :size="16" />
                </button>
              </div>
            </div>
            <div class="modal-body">
              <img
                class="modal-img"
                :src="previewTab === 'wiki' ? wikiGraphShot : reasoningCardShot"
                :alt="previewTab === 'wiki' ? '知识库实景截图' : '证据推理星链实景截图'"
              />
            </div>
            <div class="modal-foot">
              <span>
                {{
                  previewTab === 'wiki'
                    ? '知识库工作台：词条目录、正文与原页出处溯源、结构化三列关系脉络与在线编审一屏联动。'
                    : '证据推理星链：将 SQL 查询、结果行、检索片段与答案主张编织为可逐卡核验的有向图。'
                }}
              </span>
              <span class="modal-kbd tabular-mono">← / → 切换 · Esc 关闭</span>
            </div>
          </div>
        </div>
      </Transition>
    </Teleport>
  </section>
</template>

<style scoped>
.gallery-sec {
  padding: 108px 0;
  background: var(--color-surface-subtle);
  border-top: 1px solid var(--color-line);
  border-bottom: 1px solid var(--color-line);
  scroll-margin-top: 68px;
}

.g-wrap {
  max-width: 1200px;
  margin: 0 auto;
  padding: 0 36px;
}

.g-head {
  text-align: center;
  max-width: 900px;
  margin: 0 auto 48px;
}

.g-kicker {
  display: inline-block;
  font-size: 14px;
  font-weight: 600;
  color: var(--color-accent);
  padding: 5px 14px;
  border-radius: 999px;
  background: var(--color-accent-soft);
  margin-bottom: 14px;
}

.g-title {
  margin: 0;
  font-size: clamp(2rem, 3.5vw, 2.95rem);
  font-weight: 800;
  line-height: 1.18;
  letter-spacing: -0.03em;
  color: var(--color-text);
  text-wrap: balance;
}

.g-hl {
  white-space: nowrap;
  background: linear-gradient(120deg, #1d4ed8 0%, #0284c7 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}

.g-sub {
  margin: 14px auto 0;
  max-width: 640px;
  font-size: 15.5px;
  line-height: 1.7;
  color: var(--color-muted);
  text-wrap: balance;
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
  padding: 34px 32px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.gc-body {
  padding: 24px 26px 28px;
  display: flex;
  flex-direction: column;
  gap: 11px;
  flex: 1;
}

.gc-tag {
  align-self: flex-start;
  font-size: 13px;
  font-weight: 600;
  color: var(--color-accent);
  padding: 4px 11px;
  border-radius: 999px;
  background: var(--color-accent-soft);
}

.gc-title {
  margin: 0;
  font-size: 21px;
  font-weight: 800;
  line-height: 1.3;
  letter-spacing: -0.02em;
  color: var(--color-text);
}

.gc-desc {
  margin: 0;
  font-size: 14.5px;
  line-height: 1.72;
  color: var(--color-body);
}

.gc-format-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
  margin-top: 2px;
}

.fp-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 11px;
  border-radius: 999px;
  border: 1px solid var(--color-line);
  background: var(--color-surface-subtle);
  color: var(--color-body);
  font-family: inherit;
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
  transition: border-color 0.16s, background 0.16s, color 0.16s;
}

.fp-pill:hover,
.fp-pill.is-active {
  border-color: var(--color-accent);
  background: var(--color-accent-soft);
  color: var(--color-accent);
}

.fp-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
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
  transition: gap 0.16s, color 0.16s;
}

.gc-link:hover {
  color: var(--color-accent-hover);
  gap: 8px;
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
  padding: 24px 24px 24px 10px;
  background: radial-gradient(circle at 60% 50%, rgba(29, 78, 216, 0.06), transparent 70%);
}

.flow-svg {
  width: 100%;
  height: auto;
  display: block;
}

.svg-chip-btn {
  cursor: pointer;
  outline: none;
}

.svg-chip-btn rect {
  transition: fill 0.18s, stroke 0.18s, stroke-width 0.18s;
}

.fv-chip {
  font-family: var(--font-sans);
  font-size: 12.5px;
  font-weight: 600;
  fill: #1e293b;
}

.fv-ok {
  font-family: var(--font-sans);
  font-size: 11px;
  font-weight: 700;
  fill: #15803d;
}

.fv-title {
  font-family: var(--font-sans);
  font-size: 13.5px;
  font-weight: 700;
  fill: #0f172a;
}

.fv-sub {
  font-family: var(--font-sans);
  font-size: 11px;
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
    transform: translate(390px, 50px);
  }
  50% {
    transform: translate(390px, 44px);
  }
}

/* ── 展厅 2：深蓝 CAD 激光扫描画布 + 实时公差 HUD ── */
.cad-visual {
  padding: 18px 20px 16px;
  background: linear-gradient(155deg, #0b1428 0%, #101c36 100%);
  border-bottom: 1px solid var(--color-line);
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.cad-svg {
  width: 100%;
  height: auto;
  display: block;
}

.cad-hotspot {
  cursor: pointer;
  outline: none;
}

.cad-dim {
  font-family: var(--font-sans);
  font-size: 12px;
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
  pointer-events: none;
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

.cad-hud {
  padding: 10px 12px;
  border-radius: 12px;
  background: rgba(15, 23, 42, 0.76);
  border: 1px solid rgba(56, 189, 248, 0.2);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.cad-hud-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.cad-chip {
  padding: 4px 10px;
  border-radius: 7px;
  border: 1px solid rgba(148, 163, 184, 0.24);
  background: rgba(255, 255, 255, 0.04);
  color: #cbd5e1;
  font-family: inherit;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.16s, border-color 0.16s, color 0.16s;
}

.cad-chip:hover,
.cad-chip.is-active {
  background: rgba(56, 189, 248, 0.2);
  border-color: rgba(56, 189, 248, 0.65);
  color: #ffffff;
}

.cad-hud-note {
  margin: 0;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
  font-size: 12.5px;
  line-height: 1.5;
  color: #cbd5e1;
}

.cad-status-pill {
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 700;
  white-space: nowrap;
}

.cad-status-pill.tone-ok {
  background: rgba(52, 211, 153, 0.18);
  color: #6ee7b7;
}

.cad-status-pill.tone-info {
  background: rgba(56, 189, 248, 0.18);
  color: #7dd3fc;
}

.cad-status-pill.tone-warn {
  background: rgba(251, 146, 60, 0.2);
  color: #fdba74;
}

/* ── 展厅 3：交互发光知识星图 + 关联透视 ── */
.star-visual {
  padding: 12px 18px 16px;
  background:
    radial-gradient(circle at 50% 44%, rgba(29, 78, 216, 0.06), transparent 65%),
    #f8fafc;
  border-bottom: 1px solid var(--color-line);
  display: flex;
  flex-direction: column;
  gap: 8px;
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

.star-hud {
  padding: 10px 12px;
  border-radius: 12px;
  background: #ffffff;
  border: 1px solid var(--color-line);
  box-shadow: var(--shadow-xs);
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.sh-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 8px;
}

.sh-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.sh-head strong {
  font-size: 13.5px;
  color: var(--color-text);
}

.sh-role {
  font-size: 11.5px;
  font-weight: 600;
  padding: 1px 8px;
  border-radius: 999px;
  background: var(--color-surface-sunken);
  color: var(--color-muted);
}

.sh-neighbors {
  margin-left: auto;
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.sh-nb-btn {
  padding: 2px 8px;
  border-radius: 6px;
  border: 1px solid var(--color-line);
  background: var(--color-surface-subtle);
  color: var(--color-accent);
  font-family: inherit;
  font-size: 11.5px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.14s, border-color 0.14s;
}

.sh-nb-btn:hover {
  background: var(--color-accent-soft);
  border-color: var(--color-accent);
}

.sh-desc {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.55;
  color: var(--color-body);
}

/* ── 实机界面灯箱 ── */
.modal {
  position: fixed;
  inset: 0;
  z-index: 100;
  background: rgba(15, 23, 42, 0.74);
  backdrop-filter: blur(8px);
  display: grid;
  place-items: center;
  padding: 24px;
}

.modal-fade-enter-active,
.modal-fade-leave-active {
  transition: opacity 0.2s ease;
}
.modal-fade-enter-from,
.modal-fade-leave-to {
  opacity: 0;
}

.modal-card {
  width: min(1120px, 100%);
  max-height: 90vh;
  display: flex;
  flex-direction: column;
  border-radius: 20px;
  background: #ffffff;
  overflow: hidden;
  box-shadow: 0 28px 80px rgba(15, 23, 42, 0.42);
}

.modal-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  padding: 13px 18px;
  background: var(--color-surface-subtle);
  border-bottom: 1px solid var(--color-line);
}

.modal-tabs {
  display: inline-flex;
  gap: 8px;
}

.modal-right {
  display: inline-flex;
  align-items: center;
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

.modal-go {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 7px 13px;
  border-radius: 9px;
  border: none;
  background: var(--color-accent);
  color: #ffffff;
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 600;
  cursor: pointer;
}

.modal-go:hover {
  background: var(--color-accent-hover);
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

.modal-close:hover {
  border-color: var(--color-line-strong);
  background: var(--color-surface-sunken);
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

.modal-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 16px;
  padding: 11px 18px;
  background: var(--color-surface-subtle);
  border-top: 1px solid var(--color-line);
  font-size: 13px;
  color: var(--color-body);
}

.modal-kbd {
  font-size: 12px;
  color: var(--color-muted);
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
    padding: 0 18px 22px;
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
    padding: 26px 20px 18px;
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
