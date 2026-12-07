<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import AppIcon from '../ui/AppIcon.vue'
import {
  CINEMA_ACTS,
  CONFLICT_SOURCES,
  RAG_CLAUSES,
  SQL_VERIFY_STEPS,
  SQL_VISUAL_BARS,
  type CinemaAct,
  type CinemaActKey,
} from './landingPitchData'

const emit = defineEmits<{
  (e: 'launch', act: CinemaAct): void
}>()

const AUTO_DURATION_MS = 7200

const activeIndex = ref(0)
const isPaused = ref(false)
const isHovering = ref(false)
const progress = ref(0)
const actNonce = ref(0)

/** 鼠标追踪微光坐标（仅在桌面非降噪模式下生效） */
const cinemaEl = ref<HTMLElement | null>(null)
const spotX = ref(50)
const spotY = ref(20)
const spotVisible = ref(false)

/** Act 1 交互态：选中的榜单行 + 「榜单 / 核验步骤」切换 */
const selectedBarIdx = ref(0)
const sqlView = ref<'bars' | 'verify'>('bars')

/** Act 2 交互态：选中的原文条款定位（点 [1]/[2] 立即切锁原页区域） */
const selectedClauseId = ref<'condition' | 'refund'>('condition')

/** Act 3 交互态：选中的冲突源 + 「并陈护航 / 模拟专家规则裁决」切换 */
const selectedSourceId = ref<'mes' | 'report'>('mes')
const conflictPreviewMode = ref<'unresolved' | 'authority'>('unresolved')

const currentAct = computed<CinemaAct>(() => CINEMA_ACTS[activeIndex.value] ?? CINEMA_ACTS[0])
const selectedBar = computed(() => SQL_VISUAL_BARS[selectedBarIdx.value] ?? SQL_VISUAL_BARS[0])
const selectedClause = computed(
  () => RAG_CLAUSES.find((c) => c.id === selectedClauseId.value) ?? RAG_CLAUSES[0],
)
const selectedConflictSource = computed(
  () => CONFLICT_SOURCES.find((s) => s.id === selectedSourceId.value) ?? CONFLICT_SOURCES[0],
)

/** 左侧光学棱镜高亮哪条输入源，随用户交互实时联动 */
const activePrismSource = computed<'left' | 'right' | 'both'>(() => {
  if (currentAct.value.key === 'sql') return selectedBar.value.sourceFocus
  if (currentAct.value.key === 'rag') return selectedClauseId.value === 'condition' ? 'left' : 'right'
  return selectedSourceId.value === 'mes' ? 'left' : 'right'
})

let rafId: number | null = null
let lastTick = 0
let reducedMotion = false

function selectAct(index: number): void {
  const safe = (index + CINEMA_ACTS.length) % CINEMA_ACTS.length
  activeIndex.value = safe
  progress.value = 0
  actNonce.value += 1
  lastTick = performance.now()
}

function selectActByKey(key: CinemaActKey): void {
  const idx = CINEMA_ACTS.findIndex((a) => a.key === key)
  if (idx >= 0) selectAct(idx)
}

function onTabKeydown(event: KeyboardEvent, idx: number): void {
  if (event.key === 'ArrowRight') {
    event.preventDefault()
    selectAct(idx + 1)
  } else if (event.key === 'ArrowLeft') {
    event.preventDefault()
    selectAct(idx - 1)
  } else if (event.key === 'Home') {
    event.preventDefault()
    selectAct(0)
  } else if (event.key === 'End') {
    event.preventDefault()
    selectAct(CINEMA_ACTS.length - 1)
  }
}

function togglePause(): void {
  isPaused.value = !isPaused.value
  lastTick = performance.now()
}

function onPointerMove(event: PointerEvent): void {
  if (reducedMotion || event.pointerType !== 'mouse' || !cinemaEl.value) return
  const rect = cinemaEl.value.getBoundingClientRect()
  if (!rect.width || !rect.height) return
  spotX.value = Math.round(((event.clientX - rect.left) / rect.width) * 100)
  spotY.value = Math.round(((event.clientY - rect.top) / rect.height) * 100)
  spotVisible.value = true
}

function onPointerLeave(): void {
  isHovering.value = false
  spotVisible.value = false
}

function tick(now: number): void {
  if (!lastTick) lastTick = now
  const dt = Math.min(120, now - lastTick)
  lastTick = now

  if (!reducedMotion && !isPaused.value && !isHovering.value) {
    progress.value += (dt / AUTO_DURATION_MS) * 100
    if (progress.value >= 100) {
      activeIndex.value = (activeIndex.value + 1) % CINEMA_ACTS.length
      progress.value = 0
      actNonce.value += 1
    }
  }
  rafId = window.requestAnimationFrame(tick)
}

onMounted(() => {
  reducedMotion = Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches)
  if (!reducedMotion) {
    lastTick = performance.now()
    rafId = window.requestAnimationFrame(tick)
  } else {
    progress.value = 100
  }
})

onBeforeUnmount(() => {
  if (rafId !== null) window.cancelAnimationFrame(rafId)
})
</script>

<template>
  <div
    ref="cinemaEl"
    class="cinema"
    :class="`accent-${currentAct.accent}`"
    :style="{
      '--spot-x': `${spotX}%`,
      '--spot-y': `${spotY}%`,
      '--spot-opacity': spotVisible ? 1 : 0,
    }"
    @mouseenter="isHovering = true"
    @pointermove="onPointerMove"
    @mouseleave="onPointerLeave"
  >
    <!-- 顶部高光镜面边线 + 环境极光 + 鼠标追踪微光 -->
    <div class="cinema-rim" aria-hidden="true" />
    <div class="cinema-glow" aria-hidden="true" />
    <div class="cinema-spot" aria-hidden="true" />

    <!-- 顶部三幕自动进度选择器（支持键盘左右方向键切换） -->
    <div class="cinema-tabs" role="tablist" aria-label="产品动态演示场景">
      <button
        v-for="(act, idx) in CINEMA_ACTS"
        :key="act.key"
        type="button"
        role="tab"
        class="ctab"
        :class="{ 'is-active': idx === activeIndex }"
        :aria-selected="idx === activeIndex"
        :tabindex="idx === activeIndex ? 0 : -1"
        @click="selectActByKey(act.key)"
        @keydown="onTabKeydown($event, idx)"
      >
        <div class="ctab-top">
          <span class="ctab-icon"><AppIcon :name="act.icon" :size="16" /></span>
          <span class="ctab-title">{{ act.tabTitle }}</span>
          <span class="ctab-no tabular-mono">{{ act.stepNo }}</span>
        </div>
        <span class="ctab-sub">{{ act.tabSubtitle }}</span>
        <span class="ctab-bar" aria-hidden="true">
          <span
            class="ctab-fill"
            :style="{ width: idx === activeIndex ? `${progress}%` : '0%' }"
          />
        </span>
      </button>
    </div>

    <!-- 模拟提问条：点击可直接携带该问题进入真实工作台 -->
    <div class="cinema-prompt-row">
      <button
        :key="`${currentAct.key}-${actNonce}`"
        type="button"
        class="prompt-pill"
        :title="`点击立即用此问题在工作台实跑：${currentAct.question}`"
        @click="emit('launch', currentAct)"
      >
        <span class="prompt-spark" aria-hidden="true">
          <AppIcon name="sparkles" :size="15" />
        </span>
        <span class="prompt-text">{{ currentAct.question }}</span>
        <span class="prompt-badge">{{ currentAct.badge }}</span>
      </button>
    </div>

    <!-- 主视觉动画舞台（左：光学棱镜汇聚流 | 右：可交互场景画布） -->
    <div :key="`stage-${currentAct.key}-${actNonce}`" class="cinema-stage">
      <!-- 左侧：三源光学汇聚动画（随右侧点击实时联动源节点） -->
      <div class="prism-flow" aria-hidden="true">
        <svg class="prism-svg" viewBox="0 0 380 260" fill="none">
          <defs>
            <linearGradient id="hc-beam-blue" x1="0%" y1="0%" x2="100%" y2="0%">
              <stop offset="0%" stop-color="#60a5fa" stop-opacity="0.25" />
              <stop offset="50%" stop-color="#38bdf8" stop-opacity="0.98" />
              <stop offset="100%" stop-color="#818cf8" stop-opacity="0.92" />
            </linearGradient>
            <linearGradient id="hc-beam-amber" x1="0%" y1="0%" x2="100%" y2="0%">
              <stop offset="0%" stop-color="#38bdf8" stop-opacity="0.32" />
              <stop offset="60%" stop-color="#fb923c" stop-opacity="0.98" />
              <stop offset="100%" stop-color="#fbbf24" stop-opacity="0.98" />
            </linearGradient>
          </defs>

          <!-- 上下两条光纤汇聚曲线 -->
          <path
            d="M 142 68 C 205 68, 212 130, 266 130"
            :stroke="activePrismSource === 'left' ? 'rgba(96, 165, 250, 0.5)' : 'rgba(148, 163, 184, 0.2)'"
            :stroke-width="activePrismSource === 'left' ? 2.4 : 1.8"
          />
          <path
            d="M 142 192 C 205 192, 212 130, 266 130"
            :stroke="activePrismSource === 'right' ? (currentAct.accent === 'amber' ? 'rgba(251, 146, 60, 0.55)' : 'rgba(129, 140, 248, 0.55)') : 'rgba(148, 163, 184, 0.2)'"
            :stroke-width="activePrismSource === 'right' ? 2.4 : 1.8"
          />
          <path
            d="M 326 130 L 376 130"
            stroke="rgba(148, 163, 184, 0.28)"
            stroke-width="2"
          />

          <!-- 流动光束脉冲 -->
          <path
            d="M 142 68 C 205 68, 212 130, 266 130"
            :stroke="currentAct.accent === 'amber' ? 'url(#hc-beam-amber)' : 'url(#hc-beam-blue)'"
            :stroke-width="activePrismSource === 'left' ? 3.5 : 2.6"
            stroke-linecap="round"
            stroke-dasharray="28 110"
            class="beam-stream"
          />
          <path
            d="M 142 192 C 205 192, 212 130, 266 130"
            :stroke="currentAct.accent === 'amber' ? 'url(#hc-beam-amber)' : 'url(#hc-beam-blue)'"
            :stroke-width="activePrismSource === 'right' ? 3.5 : 2.6"
            stroke-linecap="round"
            stroke-dasharray="28 110"
            class="beam-stream delay-stream"
          />
          <path
            d="M 326 130 L 376 130"
            :stroke="currentAct.accent === 'amber' ? '#fb923c' : '#38bdf8'"
            stroke-width="3"
            stroke-linecap="round"
            stroke-dasharray="16 40"
            class="beam-stream"
          />

          <!-- 左上源节点 -->
          <g class="float-slow">
            <rect
              x="10"
              y="38"
              width="134"
              height="58"
              rx="14"
              :fill="activePrismSource === 'left' ? 'rgba(37, 99, 235, 0.24)' : 'rgba(30, 41, 59, 0.85)'"
              :stroke="activePrismSource === 'left' ? '#60a5fa' : 'rgba(96, 165, 250, 0.4)'"
              :stroke-width="activePrismSource === 'left' ? 2 : 1.4"
            />
            <circle cx="32" cy="67" r="7" fill="#38bdf8" fill-opacity="0.24" />
            <circle cx="32" cy="67" r="3.5" fill="#38bdf8" />
            <text x="46" y="72" class="svg-node-text">{{ currentAct.sourceLeft }}</text>
          </g>

          <!-- 左下源节点 -->
          <g class="float-slow-alt">
            <rect
              x="10"
              y="164"
              width="134"
              height="58"
              rx="14"
              :fill="activePrismSource === 'right' ? (currentAct.accent === 'amber' ? 'rgba(249, 115, 22, 0.22)' : 'rgba(99, 102, 241, 0.24)') : 'rgba(30, 41, 59, 0.85)'"
              :stroke="activePrismSource === 'right' ? (currentAct.accent === 'amber' ? '#fb923c' : '#818cf8') : (currentAct.accent === 'amber' ? 'rgba(251, 146, 60, 0.45)' : 'rgba(129, 140, 248, 0.4)')"
              :stroke-width="activePrismSource === 'right' ? 2 : 1.4"
            />
            <circle
              cx="32"
              cy="193"
              r="7"
              :fill="currentAct.accent === 'amber' ? '#fb923c' : '#818cf8'"
              fill-opacity="0.24"
            />
            <circle
              cx="32"
              cy="193"
              r="3.5"
              :fill="currentAct.accent === 'amber' ? '#fb923c' : '#818cf8'"
            />
            <text x="46" y="198" class="svg-node-text">{{ currentAct.sourceRight }}</text>
          </g>

          <!-- 中央核验棱镜核心（带呼吸波纹） -->
          <g transform="translate(296, 130)">
            <circle
              r="42"
              :stroke="currentAct.accent === 'amber' ? '#fb923c' : '#38bdf8'"
              stroke-width="1.2"
              class="prism-ripple"
            />
            <circle
              r="30"
              fill="rgba(15, 23, 42, 0.96)"
              :stroke="currentAct.accent === 'amber' ? '#fb923c' : '#60a5fa'"
              stroke-width="2"
            />
            <path
              d="M 0 -13 L 13 9 H -13 Z"
              :stroke="currentAct.accent === 'amber' ? '#fdba74' : '#93c5fd'"
              stroke-width="2"
              stroke-linejoin="round"
            />
            <circle
              cx="0"
              cy="2"
              r="3.2"
              :fill="currentAct.accent === 'amber' ? '#fb923c' : '#38bdf8'"
            />
          </g>
        </svg>
      </div>

      <!-- 右侧：三幕可交互实景剧场 -->
      <div class="result-theater">
        <!-- 第 1 幕：智能问数（支持点击榜单行透视口径 + 切换核验管线） -->
        <div v-if="currentAct.key === 'sql'" class="scene-card scene-sql">
          <div class="sc-header">
            <span class="sc-pill ok">
              <AppIcon name="check" :size="14" />
              <span>已直连业务库 · 结果核验一致</span>
            </span>
            <div class="sc-mode-switch" role="group" aria-label="切换问数预览视图">
              <button
                type="button"
                class="sms-btn"
                :class="{ 'is-on': sqlView === 'bars' }"
                @click="sqlView = 'bars'"
              >
                热销榜单
              </button>
              <button
                type="button"
                class="sms-btn"
                :class="{ 'is-on': sqlView === 'verify' }"
                @click="sqlView = 'verify'"
              >
                核验管线
              </button>
            </div>
          </div>

          <template v-if="sqlView === 'bars'">
            <div class="bar-list">
              <button
                v-for="(item, idx) in SQL_VISUAL_BARS"
                :key="item.rank"
                type="button"
                class="bar-item"
                :class="{ 'is-picked': selectedBarIdx === idx }"
                :style="{ '--delay': `${idx * 120}ms`, '--target-w': `${item.width}%` }"
                @mouseenter="selectedBarIdx = idx"
                @click="selectedBarIdx = idx"
              >
                <div class="bar-meta">
                  <span class="bar-rank tabular-mono">{{ item.rank }}</span>
                  <strong class="bar-name">{{ item.name }}</strong>
                  <span class="bar-tag">{{ item.tag }}</span>
                </div>
                <div class="bar-track">
                  <div class="bar-fill" />
                </div>
              </button>
            </div>

            <!-- 点击/悬停任意榜单行实时透视数据血缘 -->
            <div class="inspect-strip">
              <span class="is-kicker">{{ selectedBar.category }}</span>
              <span class="is-msg">{{ selectedBar.verifyNote }}</span>
            </div>
          </template>

          <div v-else class="verify-steps">
            <div v-for="item in SQL_VERIFY_STEPS" :key="item.step" class="vs-row">
              <span class="vs-no tabular-mono">{{ item.step }}</span>
              <div class="vs-copy">
                <strong>{{ item.title }}</strong>
                <span>{{ item.detail }}</span>
              </div>
              <span class="vs-ok" aria-hidden="true"><AppIcon name="check" :size="14" /></span>
            </div>
          </div>
        </div>

        <!-- 第 2 幕：文档激光扫描定位（支持点击 [1]/[2] 角标实时切锁原页区域） -->
        <div v-else-if="currentAct.key === 'rag'" class="scene-card scene-rag">
          <div class="doc-scanner">
            <div class="doc-page">
              <div class="doc-page-top">
                <span class="doc-dot" />
                <span class="doc-name">售后服务与退款管理制度.pdf</span>
                <span class="doc-page-tag tabular-mono">{{ selectedClause.page }}</span>
              </div>
              <div class="doc-lines">
                <span class="dl w-80" />
                <div
                  v-for="clause in RAG_CLAUSES"
                  :key="clause.id"
                  class="doc-clause"
                  :class="{ 'is-locked': selectedClauseId === clause.id }"
                  role="button"
                  tabindex="0"
                  :aria-label="`锁定原文条款：${clause.label}`"
                  @mouseenter="selectedClauseId = clause.id"
                  @click="selectedClauseId = clause.id"
                  @keydown.enter.prevent="selectedClauseId = clause.id"
                  @keydown.space.prevent="selectedClauseId = clause.id"
                >
                  <span class="dt-tag">{{ clause.marker }} {{ clause.chapter }}</span>
                  <p class="dt-text">{{ clause.quote }}</p>
                </div>
                <span class="dl w-70" />
              </div>
              <!-- 上下循环扫过的光学激光线 -->
              <div class="laser-beam" aria-hidden="true" />
            </div>

            <div class="doc-callout">
              <div class="dc-badge">
                <AppIcon name="locate" :size="14" />
                <span>点击角标 · 原页高亮直达</span>
              </div>
              <div class="dc-markers">
                <button
                  v-for="clause in RAG_CLAUSES"
                  :key="clause.id"
                  type="button"
                  class="dc-chip"
                  :class="{ 'is-active': selectedClauseId === clause.id }"
                  @click="selectedClauseId = clause.id"
                >
                  <span class="dc-num tabular-mono">{{ clause.marker }}</span>
                  <span>{{ clause.label }}</span>
                </button>
              </div>
              <p class="dc-msg">
                <strong>{{ selectedClause.answerLine }}</strong>
                —— 每句制度解答均直接锚定原页坐标，找不到确凿依据直接拒答。
              </p>
            </div>
          </div>
        </div>

        <!-- 第 3 幕：双源冲突拦截（支持点选左右源卡 + 切换并陈/权威规则裁决视图） -->
        <div v-else class="scene-card scene-conflict">
          <div class="sc-header">
            <span class="sc-pill" :class="conflictPreviewMode === 'unresolved' ? 'warn' : 'ok'">
              <AppIcon :name="conflictPreviewMode === 'unresolved' ? 'alert' : 'shield'" :size="14" />
              <span>
                {{
                  conflictPreviewMode === 'unresolved'
                    ? '检测到跨源数值分歧 · 已自动保护'
                    : '已套用人工审批权威规则 · 原值留痕'
                }}
              </span>
            </span>
            <div class="sc-mode-switch" role="group" aria-label="切换冲突处置视图">
              <button
                type="button"
                class="sms-btn"
                :class="{ 'is-on': conflictPreviewMode === 'unresolved' }"
                @click="conflictPreviewMode = 'unresolved'"
              >
                冲突并陈
              </button>
              <button
                type="button"
                class="sms-btn"
                :class="{ 'is-on': conflictPreviewMode === 'authority' }"
                @click="conflictPreviewMode = 'authority'"
              >
                专家裁决
              </button>
            </div>
          </div>

          <div class="conflict-arena">
            <button
              type="button"
              class="ca-card left"
              :class="{ 'is-selected': selectedSourceId === 'mes' }"
              @mouseenter="selectedSourceId = 'mes'"
              @click="selectedSourceId = 'mes'"
            >
              <span class="ca-source">{{ CONFLICT_SOURCES[0].title }}</span>
              <strong class="ca-state">{{ CONFLICT_SOURCES[0].state }}</strong>
              <span class="ca-chip">{{ CONFLICT_SOURCES[0].chip }}</span>
            </button>

            <div class="ca-shield" :class="{ 'is-resolved': conflictPreviewMode === 'authority' }" aria-hidden="true">
              <span class="ca-ring" />
              <span class="ca-core">{{ conflictPreviewMode === 'authority' ? '裁决' : '并陈' }}</span>
            </div>

            <button
              type="button"
              class="ca-card right"
              :class="{ 'is-selected': selectedSourceId === 'report' }"
              @mouseenter="selectedSourceId = 'report'"
              @click="selectedSourceId = 'report'"
            >
              <span class="ca-source">{{ CONFLICT_SOURCES[1].title }}</span>
              <strong class="ca-state">{{ CONFLICT_SOURCES[1].state }}</strong>
              <span class="ca-chip">{{ CONFLICT_SOURCES[1].chip }}</span>
            </button>
          </div>

          <div class="ca-banner" :class="{ 'is-resolved': conflictPreviewMode === 'authority' }">
            <AppIcon name="shield" :size="15" />
            <span>
              <template v-if="conflictPreviewMode === 'unresolved'">
                {{ selectedConflictSource.detail }}
              </template>
              <template v-else>
                专家在「数据治理」审批生效规则后，系统按规则给出结论，同时永久保留双方原始证据与审批留痕。
              </template>
            </span>
          </div>
        </div>
      </div>
    </div>

    <!-- 底部剧场字幕 + 状态控制与一键实跑入口 -->
    <div class="cinema-foot">
      <div class="cf-left">
        <span class="cf-status" :class="{ 'is-paused': isPaused || isHovering }">
          <span class="cf-dot" aria-hidden="true" />
          <span>{{ isPaused ? '已暂停轮播' : isHovering ? '交互探索中' : '自动演示中' }}</span>
        </span>
        <p class="cf-caption">{{ currentAct.headline }}</p>
      </div>
      <div class="cf-actions">
        <button
          type="button"
          class="cf-pause"
          :aria-label="isPaused ? '继续自动演示' : '暂停自动演示'"
          :title="isPaused ? '继续自动演示' : '暂停自动演示'"
          @click="togglePause"
        >
          <AppIcon :name="isPaused ? 'play' : 'pause'" :size="14" />
        </button>
        <button type="button" class="cf-cta" @click="emit('launch', currentAct)">
          <span>{{ currentAct.ctaLabel }}</span>
          <AppIcon name="chevron-right" :size="15" />
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.cinema {
  position: relative;
  border-radius: 26px;
  background: linear-gradient(155deg, #091124 0%, #0f172a 55%, #0a1428 100%);
  border: 1px solid rgba(148, 163, 184, 0.22);
  box-shadow:
    0 34px 86px -22px rgba(15, 23, 42, 0.36),
    0 0 0 1px rgba(255, 255, 255, 0.06) inset;
  overflow: hidden;
  color: #f8fafc;
}

.cinema-rim {
  position: absolute;
  top: 0;
  left: 10%;
  right: 10%;
  height: 1px;
  background: linear-gradient(90deg, transparent, rgba(147, 197, 253, 0.65), transparent);
  pointer-events: none;
  z-index: 2;
}

/* ── 随场景流转的极光光晕 + 鼠标微光 ── */
.cinema-glow {
  position: absolute;
  inset: -20%;
  pointer-events: none;
  opacity: 0.74;
  transition: background 0.8s ease;
  background:
    radial-gradient(circle at 22% 24%, rgba(59, 130, 246, 0.28), transparent 46%),
    radial-gradient(circle at 78% 72%, rgba(14, 165, 233, 0.22), transparent 48%);
}

.cinema.accent-cyan .cinema-glow {
  background:
    radial-gradient(circle at 24% 28%, rgba(6, 182, 212, 0.3), transparent 46%),
    radial-gradient(circle at 76% 70%, rgba(99, 102, 241, 0.24), transparent 48%);
}

.cinema.accent-amber .cinema-glow {
  background:
    radial-gradient(circle at 24% 30%, rgba(249, 115, 22, 0.26), transparent 46%),
    radial-gradient(circle at 78% 72%, rgba(245, 158, 11, 0.22), transparent 48%);
}

.cinema-spot {
  position: absolute;
  inset: 0;
  pointer-events: none;
  opacity: var(--spot-opacity, 0);
  transition: opacity 0.3s ease;
  background: radial-gradient(
    420px circle at var(--spot-x, 50%) var(--spot-y, 20%),
    rgba(147, 197, 253, 0.11),
    transparent 65%
  );
}

/* ── 顶部三幕自动进度选择器 ── */
.cinema-tabs {
  position: relative;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  border-bottom: 1px solid rgba(148, 163, 184, 0.16);
  background: rgba(15, 23, 42, 0.62);
}

.ctab {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
  padding: 15px 22px 14px;
  border: none;
  border-right: 1px solid rgba(148, 163, 184, 0.12);
  background: transparent;
  color: #cbd5e1;
  text-align: left;
  font-family: inherit;
  cursor: pointer;
  transition: background 0.2s, color 0.2s;
}

.ctab:last-child {
  border-right: none;
}

.ctab:hover {
  background: rgba(255, 255, 255, 0.045);
  color: #f8fafc;
}

.ctab:focus-visible {
  outline: 2px solid #60a5fa;
  outline-offset: -2px;
}

.ctab.is-active {
  background: rgba(255, 255, 255, 0.07);
  color: #ffffff;
}

.ctab-top {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 9px;
}

.ctab-icon {
  color: #60a5fa;
  display: inline-flex;
}

.cinema.accent-cyan .ctab.is-active .ctab-icon {
  color: #22d3ee;
}

.cinema.accent-amber .ctab.is-active .ctab-icon {
  color: #fb923c;
}

.ctab-title {
  font-size: 15.5px;
  font-weight: 700;
}

.ctab-no {
  margin-left: auto;
  font-size: 12.5px;
  color: #94a3b8;
}

.ctab.is-active .ctab-no {
  color: #e2e8f0;
}

.ctab-sub {
  font-size: 13.5px;
  color: #94a3b8;
}

.ctab.is-active .ctab-sub {
  color: #dbeafe;
}

.ctab-bar {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 2.5px;
  background: rgba(148, 163, 184, 0.14);
  overflow: hidden;
}

.ctab-fill {
  display: block;
  height: 100%;
  background: linear-gradient(90deg, #3b82f6 0%, #38bdf8 100%);
  box-shadow: 0 0 10px rgba(56, 189, 248, 0.7);
}

.cinema.accent-cyan .ctab-fill {
  background: linear-gradient(90deg, #06b6d4 0%, #818cf8 100%);
}

.cinema.accent-amber .ctab-fill {
  background: linear-gradient(90deg, #f97316 0%, #fbbf24 100%);
}

/* ── 顶部可点提问胶囊 ── */
.cinema-prompt-row {
  position: relative;
  padding: 18px 26px 0;
}

.prompt-pill {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  padding: 12px 16px;
  border-radius: 15px;
  background: rgba(255, 255, 255, 0.065);
  border: 1px solid rgba(148, 163, 184, 0.22);
  color: #ffffff;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  animation: fadeSlideIn 0.42s cubic-bezier(0.22, 1, 0.36, 1) both;
  transition: background 0.18s, border-color 0.18s;
}

.prompt-pill:hover {
  background: rgba(255, 255, 255, 0.1);
  border-color: rgba(147, 197, 253, 0.45);
}

.prompt-spark {
  width: 30px;
  height: 30px;
  border-radius: 9px;
  background: rgba(59, 130, 246, 0.24);
  color: #93c5fd;
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.prompt-text {
  font-size: 16px;
  font-weight: 600;
  color: #ffffff;
  flex: 1;
  min-width: 200px;
}

.prompt-badge {
  font-size: 13px;
  font-weight: 600;
  padding: 4px 12px;
  border-radius: 999px;
  background: rgba(56, 189, 248, 0.16);
  color: #7dd3fc;
  border: 1px solid rgba(56, 189, 248, 0.32);
}

.cinema.accent-amber .prompt-badge {
  background: rgba(251, 146, 60, 0.18);
  color: #fdba74;
  border-color: rgba(251, 146, 60, 0.36);
}

/* ── 主舞台 ── */
.cinema-stage {
  position: relative;
  display: grid;
  grid-template-columns: minmax(0, 0.82fr) minmax(0, 1.18fr);
  gap: 22px;
  align-items: center;
  padding: 20px 26px 22px;
  min-height: 298px;
}

.prism-flow {
  display: flex;
  align-items: center;
  justify-content: center;
}

.prism-svg {
  width: 100%;
  max-width: 376px;
  height: auto;
  overflow: visible;
}

.prism-svg rect,
.prism-svg path {
  transition: stroke 0.24s ease, fill 0.24s ease, stroke-width 0.24s ease;
}

.svg-node-text {
  font-family: var(--font-sans);
  font-size: 13.5px;
  font-weight: 600;
  fill: #f1f5f9;
}

.beam-stream {
  animation: streamFlow 1.9s linear infinite;
}

.delay-stream {
  animation-delay: -0.95s;
}

@keyframes streamFlow {
  from {
    stroke-dashoffset: 138;
  }
  to {
    stroke-dashoffset: 0;
  }
}

.prism-ripple {
  transform-box: fill-box;
  transform-origin: center;
  animation: ripplePulse 2.4s ease-out infinite;
}

@keyframes ripplePulse {
  0% {
    transform: scale(0.76);
    opacity: 0.75;
  }
  100% {
    transform: scale(1.38);
    opacity: 0;
  }
}

.float-slow {
  animation: floatY 4.2s ease-in-out infinite;
}

.float-slow-alt {
  animation: floatY 4.2s ease-in-out infinite;
  animation-delay: -2.1s;
}

@keyframes floatY {
  0%,
  100% {
    transform: translateY(0);
  }
  50% {
    transform: translateY(-4px);
  }
}

/* ── 右侧定制视觉卡片 ── */
.result-theater {
  min-width: 0;
}

.scene-card {
  border-radius: 19px;
  padding: 18px 20px;
  background: rgba(255, 255, 255, 0.055);
  border: 1px solid rgba(148, 163, 184, 0.22);
  backdrop-filter: blur(10px);
  display: flex;
  flex-direction: column;
  gap: 14px;
  animation: fadeSlideIn 0.45s cubic-bezier(0.22, 1, 0.36, 1) both;
}

@keyframes fadeSlideIn {
  from {
    opacity: 0;
    transform: translateY(10px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

.sc-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.sc-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 12px;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 600;
}

.sc-pill.ok {
  background: rgba(52, 211, 153, 0.16);
  color: #6ee7b7;
}

.sc-pill.warn {
  background: rgba(251, 146, 60, 0.18);
  color: #fdba74;
}

.sc-mode-switch {
  display: inline-flex;
  padding: 3px;
  border-radius: 10px;
  background: rgba(15, 23, 42, 0.72);
  border: 1px solid rgba(148, 163, 184, 0.2);
}

.sms-btn {
  padding: 4px 10px;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: #94a3b8;
  font-family: inherit;
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.16s, color 0.16s;
}

.sms-btn:hover {
  color: #e2e8f0;
}

.sms-btn.is-on {
  background: rgba(59, 130, 246, 0.28);
  color: #ffffff;
}

.cinema.accent-amber .sms-btn.is-on {
  background: rgba(249, 115, 22, 0.3);
}

/* Act 1：可交互榜单柱状图 */
.bar-list {
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.bar-item {
  display: block;
  width: 100%;
  padding: 8px 10px;
  border-radius: 12px;
  border: 1px solid transparent;
  background: rgba(15, 23, 42, 0.32);
  text-align: left;
  font-family: inherit;
  cursor: pointer;
  transition: background 0.18s, border-color 0.18s, transform 0.18s;
}

.bar-item:hover,
.bar-item.is-picked {
  background: rgba(37, 99, 235, 0.16);
  border-color: rgba(96, 165, 250, 0.42);
  transform: translateX(2px);
}

.bar-meta {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 6px;
}

.bar-rank {
  font-size: 12.5px;
  font-weight: 700;
  color: #93c5fd;
  padding: 2px 8px;
  border-radius: 6px;
  background: rgba(59, 130, 246, 0.22);
}

.bar-name {
  font-size: 15px;
  font-weight: 600;
  color: #ffffff;
}

.bar-tag {
  margin-left: auto;
  font-size: 13px;
  color: #cbd5e1;
}

.bar-track {
  height: 9px;
  border-radius: 999px;
  background: rgba(148, 163, 184, 0.16);
  overflow: hidden;
}

.bar-fill {
  height: 100%;
  width: var(--target-w);
  border-radius: 999px;
  background: linear-gradient(90deg, #2563eb 0%, #38bdf8 100%);
  transform-origin: left center;
  animation: barGrow 0.85s cubic-bezier(0.16, 1, 0.3, 1) var(--delay) both;
}

@keyframes barGrow {
  from {
    transform: scaleX(0.06);
    opacity: 0.4;
  }
  to {
    transform: scaleX(1);
    opacity: 1;
  }
}

.inspect-strip {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 9px 12px;
  border-radius: 11px;
  background: rgba(15, 23, 42, 0.65);
  border: 1px solid rgba(96, 165, 250, 0.24);
}

.is-kicker {
  font-size: 12px;
  font-weight: 700;
  color: #7dd3fc;
}

.is-msg {
  font-size: 13px;
  color: #e2e8f0;
  line-height: 1.5;
}

.verify-steps {
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.vs-row {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  border-radius: 12px;
  background: rgba(15, 23, 42, 0.56);
  border: 1px solid rgba(148, 163, 184, 0.18);
}

.vs-no {
  width: 28px;
  height: 28px;
  border-radius: 8px;
  background: rgba(59, 130, 246, 0.22);
  color: #93c5fd;
  font-size: 12.5px;
  font-weight: 700;
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.vs-copy {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.vs-copy strong {
  font-size: 14px;
  color: #ffffff;
}

.vs-copy span {
  font-size: 12.5px;
  color: #cbd5e1;
  line-height: 1.45;
}

.vs-ok {
  width: 24px;
  height: 24px;
  border-radius: 999px;
  background: rgba(52, 211, 153, 0.18);
  color: #6ee7b7;
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

/* Act 2：可点角标 PDF 光学扫描器 */
.doc-scanner {
  display: grid;
  grid-template-columns: minmax(0, 1.2fr) minmax(0, 0.8fr);
  gap: 16px;
  align-items: center;
}

.doc-page {
  position: relative;
  padding: 14px;
  border-radius: 14px;
  background: rgba(15, 23, 42, 0.88);
  border: 1px solid rgba(56, 189, 248, 0.34);
  overflow: hidden;
}

.doc-page-top {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-bottom: 10px;
}

.doc-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #22d3ee;
  flex-shrink: 0;
}

.doc-name {
  font-size: 13px;
  font-weight: 600;
  color: #e2e8f0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.doc-page-tag {
  margin-left: auto;
  font-size: 11.5px;
  color: #67e8f9;
  white-space: nowrap;
}

.doc-lines {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.dl {
  display: block;
  height: 6px;
  border-radius: 999px;
  background: rgba(148, 163, 184, 0.22);
}

.dl.w-80 {
  width: 80%;
}
.dl.w-70 {
  width: 66%;
}

.doc-clause {
  padding: 8px 10px;
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.03);
  border: 1px solid rgba(148, 163, 184, 0.16);
  cursor: pointer;
  transition: background 0.2s, border-color 0.2s, box-shadow 0.2s;
}

.doc-clause:hover {
  border-color: rgba(34, 211, 238, 0.45);
}

.doc-clause.is-locked {
  background: rgba(6, 182, 212, 0.17);
  border-color: rgba(34, 211, 238, 0.72);
  box-shadow: 0 0 22px rgba(34, 211, 238, 0.22);
}

.dt-tag {
  display: inline-block;
  font-size: 12px;
  font-weight: 700;
  color: #67e8f9;
  margin-bottom: 3px;
}

.dt-text {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.5;
  color: #f1f5f9;
}

.laser-beam {
  position: absolute;
  left: 0;
  right: 0;
  height: 3px;
  background: linear-gradient(90deg, transparent, #22d3ee, transparent);
  box-shadow: 0 0 18px 4px rgba(34, 211, 238, 0.45);
  animation: laserSweep 3.2s ease-in-out infinite;
  pointer-events: none;
}

@keyframes laserSweep {
  0%,
  100% {
    top: 14%;
    opacity: 0.35;
  }
  50% {
    top: 84%;
    opacity: 1;
  }
}

.doc-callout {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.dc-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  align-self: flex-start;
  padding: 5px 11px;
  border-radius: 999px;
  background: rgba(34, 211, 238, 0.16);
  color: #67e8f9;
  font-size: 13px;
  font-weight: 600;
}

.dc-markers {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.dc-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 11px;
  border-radius: 9px;
  border: 1px solid rgba(148, 163, 184, 0.24);
  background: rgba(15, 23, 42, 0.56);
  color: #cbd5e1;
  font-family: inherit;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: border-color 0.16s, background 0.16s, color 0.16s;
}

.dc-chip.is-active {
  border-color: rgba(34, 211, 238, 0.7);
  background: rgba(6, 182, 212, 0.2);
  color: #ffffff;
}

.dc-num {
  color: #67e8f9;
  font-size: 12px;
}

.dc-msg {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.65;
  color: #cbd5e1;
}

.dc-msg strong {
  color: #ffffff;
}

/* Act 3：冲突双值天平 */
.conflict-arena {
  display: flex;
  align-items: center;
  gap: 12px;
}

.ca-card {
  flex: 1;
  padding: 14px;
  border-radius: 14px;
  background: rgba(15, 23, 42, 0.78);
  border: 1px solid rgba(148, 163, 184, 0.22);
  display: flex;
  flex-direction: column;
  gap: 5px;
  text-align: left;
  font-family: inherit;
  cursor: pointer;
  transition: border-color 0.18s, background 0.18s, transform 0.18s;
}

.ca-card.left {
  border-color: rgba(56, 189, 248, 0.36);
}

.ca-card.right {
  border-color: rgba(251, 146, 60, 0.42);
}

.ca-card.left.is-selected {
  border-color: #38bdf8;
  background: rgba(14, 165, 233, 0.16);
  transform: translateY(-2px);
}

.ca-card.right.is-selected {
  border-color: #fb923c;
  background: rgba(249, 115, 22, 0.16);
  transform: translateY(-2px);
}

.ca-source {
  font-size: 13.5px;
  color: #cbd5e1;
}

.ca-state {
  font-size: 16px;
  font-weight: 700;
  color: #ffffff;
}

.ca-chip {
  font-size: 12.5px;
  color: #94a3b8;
}

.ca-shield {
  position: relative;
  width: 52px;
  height: 52px;
  flex-shrink: 0;
  display: grid;
  place-items: center;
}

.ca-ring {
  position: absolute;
  inset: 0;
  border-radius: 50%;
  border: 2px solid rgba(251, 146, 60, 0.55);
  animation: ripplePulse 2s ease-out infinite;
}

.ca-shield.is-resolved .ca-ring {
  border-color: rgba(52, 211, 153, 0.55);
}

.ca-core {
  width: 44px;
  height: 44px;
  border-radius: 50%;
  background: linear-gradient(135deg, #ea580c, #f59e0b);
  color: #ffffff;
  font-size: 13.5px;
  font-weight: 800;
  display: grid;
  place-items: center;
  box-shadow: 0 0 24px rgba(249, 115, 22, 0.48);
  transition: background 0.25s, box-shadow 0.25s;
}

.ca-shield.is-resolved .ca-core {
  background: linear-gradient(135deg, #059669, #10b981);
  box-shadow: 0 0 24px rgba(16, 185, 129, 0.45);
}

.ca-banner {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  padding: 10px 13px;
  border-radius: 12px;
  background: rgba(251, 146, 60, 0.14);
  border: 1px solid rgba(251, 146, 60, 0.3);
  font-size: 13.5px;
  line-height: 1.55;
  color: #ffedd5;
}

.ca-banner.is-resolved {
  background: rgba(16, 185, 129, 0.14);
  border-color: rgba(52, 211, 153, 0.34);
  color: #d1fae5;
}

/* ── 剧场底栏 ── */
.cinema-foot {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px 16px;
  padding: 14px 26px 16px;
  border-top: 1px solid rgba(148, 163, 184, 0.14);
  background: rgba(15, 23, 42, 0.56);
}

.cf-left {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  min-width: 0;
  flex: 1;
}

.cf-status {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 10px;
  border-radius: 999px;
  background: rgba(52, 211, 153, 0.14);
  border: 1px solid rgba(52, 211, 153, 0.28);
  font-size: 12px;
  font-weight: 600;
  color: #6ee7b7;
  white-space: nowrap;
}

.cf-status.is-paused {
  background: rgba(148, 163, 184, 0.14);
  border-color: rgba(148, 163, 184, 0.28);
  color: #cbd5e1;
}

.cf-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}

.cf-caption {
  margin: 0;
  font-size: 14.5px;
  color: #e2e8f0;
  font-weight: 500;
}

.cf-actions {
  display: inline-flex;
  align-items: center;
  gap: 10px;
}

.cf-pause {
  width: 38px;
  height: 38px;
  border-radius: 10px;
  border: 1px solid rgba(148, 163, 184, 0.3);
  background: rgba(255, 255, 255, 0.07);
  color: #f1f5f9;
  display: grid;
  place-items: center;
  cursor: pointer;
  transition: background 0.16s, border-color 0.16s;
}

.cf-pause:hover {
  background: rgba(255, 255, 255, 0.15);
  border-color: rgba(255, 255, 255, 0.5);
}

.cf-cta {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 9px 18px;
  border-radius: 11px;
  border: none;
  background: #ffffff;
  color: #0f172a;
  font-family: inherit;
  font-size: 14px;
  font-weight: 700;
  cursor: pointer;
  box-shadow: 0 8px 24px rgba(15, 23, 42, 0.35);
  transition: transform 0.16s, background 0.16s;
}

.cf-cta:hover {
  background: #eff6ff;
  transform: translateY(-1px);
}

@media (max-width: 980px) {
  .cinema-stage {
    grid-template-columns: minmax(0, 1fr);
    padding: 16px 18px 20px;
  }
  .prism-svg {
    max-width: 310px;
  }
  .doc-scanner {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 720px) {
  .cinema-tabs {
    grid-template-columns: minmax(0, 1fr);
  }
  .ctab {
    border-right: none;
    border-bottom: 1px solid rgba(148, 163, 184, 0.12);
    padding: 12px 16px;
  }
  .cinema-prompt-row,
  .cinema-foot {
    padding-left: 16px;
    padding-right: 16px;
  }
  .conflict-arena {
    flex-direction: column;
  }
  .ca-card {
    width: 100%;
  }
}

@media (prefers-reduced-motion: reduce) {
  .beam-stream,
  .prism-ripple,
  .float-slow,
  .float-slow-alt,
  .laser-beam,
  .ca-ring,
  .bar-fill,
  .scene-card,
  .prompt-pill {
    animation: none;
  }
  .cinema-spot {
    display: none;
  }
}
</style>
