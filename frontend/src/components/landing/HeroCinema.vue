<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import AppIcon from '../ui/AppIcon.vue'
import {
  CINEMA_ACTS,
  SQL_VISUAL_BARS,
  type CinemaAct,
  type CinemaActKey,
} from './landingPitchData'

const emit = defineEmits<{
  (e: 'launch', act: CinemaAct): void
}>()

const AUTO_DURATION_MS = 6500

const activeIndex = ref(0)
const isPaused = ref(false)
const isHovering = ref(false)
const progress = ref(0)
const actNonce = ref(0)

const currentAct = computed<CinemaAct>(() => CINEMA_ACTS[activeIndex.value] ?? CINEMA_ACTS[0])

let rafId: number | null = null
let lastTick = 0
let reducedMotion = false

function selectAct(index: number): void {
  activeIndex.value = index
  progress.value = 0
  actNonce.value += 1
  lastTick = performance.now()
}

function selectActByKey(key: CinemaActKey): void {
  const idx = CINEMA_ACTS.findIndex((a) => a.key === key)
  if (idx >= 0) selectAct(idx)
}

function togglePause(): void {
  isPaused.value = !isPaused.value
  lastTick = performance.now()
}

function tick(now: number): void {
  if (!lastTick) lastTick = now
  const dt = now - lastTick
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
    class="cinema"
    :class="`accent-${currentAct.accent}`"
    @mouseenter="isHovering = true"
    @mouseleave="isHovering = false"
  >
    <!-- 随场景变幻的环境极光 -->
    <div class="cinema-glow" aria-hidden="true" />

    <!-- 顶部三幕自动进度选择器 -->
    <div class="cinema-tabs" role="tablist" aria-label="产品动态演示场景">
      <button
        v-for="(act, idx) in CINEMA_ACTS"
        :key="act.key"
        type="button"
        role="tab"
        class="ctab"
        :class="{ 'is-active': idx === activeIndex }"
        :aria-selected="idx === activeIndex"
        @click="selectActByKey(act.key)"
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
            :style="{ width: idx === activeIndex ? `${progress}%` : idx < activeIndex ? '100%' : '0%' }"
          />
        </span>
      </button>
    </div>

    <!-- 顶部模拟对话提问条 -->
    <div class="cinema-prompt-row">
      <div :key="`${currentAct.key}-${actNonce}`" class="prompt-pill">
        <span class="prompt-spark" aria-hidden="true">
          <AppIcon name="sparkles" :size="15" />
        </span>
        <span class="prompt-text">{{ currentAct.question }}</span>
        <span class="prompt-badge">{{ currentAct.badge }}</span>
      </div>
    </div>

    <!-- 主视觉动画舞台（左：光学棱镜汇聚流 | 右：场景化动态画布） -->
    <div :key="`stage-${currentAct.key}-${actNonce}`" class="cinema-stage">
      <!-- 左侧：三源光学汇聚动画 -->
      <div class="prism-flow" aria-hidden="true">
        <svg class="prism-svg" viewBox="0 0 380 260" fill="none">
          <defs>
            <linearGradient id="beamBlue" x1="0%" y1="0%" x2="100%" y2="0%">
              <stop offset="0%" stop-color="#60a5fa" stop-opacity="0.2" />
              <stop offset="50%" stop-color="#38bdf8" stop-opacity="0.95" />
              <stop offset="100%" stop-color="#818cf8" stop-opacity="0.9" />
            </linearGradient>
            <linearGradient id="beamAmber" x1="0%" y1="0%" x2="100%" y2="0%">
              <stop offset="0%" stop-color="#38bdf8" stop-opacity="0.3" />
              <stop offset="60%" stop-color="#fb923c" stop-opacity="0.95" />
              <stop offset="100%" stop-color="#fbbf24" stop-opacity="0.95" />
            </linearGradient>
          </defs>

          <!-- 上下两条光纤汇聚曲线 -->
          <path
            d="M 142 68 C 205 68, 212 130, 266 130"
            stroke="rgba(148, 163, 184, 0.2)"
            stroke-width="2"
          />
          <path
            d="M 142 192 C 205 192, 212 130, 266 130"
            stroke="rgba(148, 163, 184, 0.2)"
            stroke-width="2"
          />
          <path
            d="M 326 130 L 376 130"
            stroke="rgba(148, 163, 184, 0.24)"
            stroke-width="2"
          />

          <!-- 流动光束脉冲 -->
          <path
            d="M 142 68 C 205 68, 212 130, 266 130"
            :stroke="currentAct.accent === 'amber' ? 'url(#beamAmber)' : 'url(#beamBlue)'"
            stroke-width="3"
            stroke-linecap="round"
            stroke-dasharray="28 110"
            class="beam-stream"
          />
          <path
            d="M 142 192 C 205 192, 212 130, 266 130"
            :stroke="currentAct.accent === 'amber' ? 'url(#beamAmber)' : 'url(#beamBlue)'"
            stroke-width="3"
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
              x="12"
              y="38"
              width="130"
              height="58"
              rx="14"
              fill="rgba(30, 41, 59, 0.85)"
              stroke="rgba(96, 165, 250, 0.45)"
              stroke-width="1.4"
            />
            <circle cx="34" cy="67" r="7" fill="#38bdf8" fill-opacity="0.22" />
            <circle cx="34" cy="67" r="3.5" fill="#38bdf8" />
            <text x="48" y="72" class="svg-node-text">{{ currentAct.sourceLeft }}</text>
          </g>

          <!-- 左下源节点 -->
          <g class="float-slow-alt">
            <rect
              x="12"
              y="164"
              width="130"
              height="58"
              rx="14"
              fill="rgba(30, 41, 59, 0.85)"
              :stroke="currentAct.accent === 'amber' ? 'rgba(251, 146, 60, 0.55)' : 'rgba(129, 140, 248, 0.45)'"
              stroke-width="1.4"
            />
            <circle
              cx="34"
              cy="193"
              r="7"
              :fill="currentAct.accent === 'amber' ? '#fb923c' : '#818cf8'"
              fill-opacity="0.22"
            />
            <circle
              cx="34"
              cy="193"
              r="3.5"
              :fill="currentAct.accent === 'amber' ? '#fb923c' : '#818cf8'"
            />
            <text x="48" y="198" class="svg-node-text">{{ currentAct.sourceRight }}</text>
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

      <!-- 右侧：三幕定制视觉秀 -->
      <div class="result-theater">
        <!-- 第 1 幕：智能问数动态榜单柱状图 -->
        <div v-if="currentAct.key === 'sql'" class="scene-card scene-sql">
          <div class="sc-header">
            <span class="sc-pill ok">
              <AppIcon name="check" :size="14" />
              <span>已直连业务库 · 结果核验一致</span>
            </span>
            <span class="sc-sub">热销产品前三甲</span>
          </div>

          <div class="bar-list">
            <div
              v-for="(item, idx) in SQL_VISUAL_BARS"
              :key="item.rank"
              class="bar-item"
              :style="{ '--delay': `${idx * 140}ms`, '--target-w': `${item.width}%` }"
            >
              <div class="bar-meta">
                <span class="bar-rank tabular-mono">{{ item.rank }}</span>
                <strong class="bar-name">{{ item.name }}</strong>
                <span class="bar-tag">{{ item.tag }}</span>
              </div>
              <div class="bar-track">
                <div class="bar-fill" />
              </div>
            </div>
          </div>

          <div class="sc-footer-chips">
            <span>只读安全保护</span>
            <span>口径自动校验</span>
            <span>点击可回放完整来源</span>
          </div>
        </div>

        <!-- 第 2 幕：文档激光扫描定位动画 -->
        <div v-else-if="currentAct.key === 'rag'" class="scene-card scene-rag">
          <div class="doc-scanner">
            <div class="doc-page">
              <div class="doc-page-top">
                <span class="doc-dot" />
                <span class="doc-name">售后服务与退款管理制度</span>
              </div>
              <div class="doc-lines">
                <span class="dl w-80" />
                <span class="dl w-95" />
                <div class="doc-target-box">
                  <span class="dt-tag">第 4 章 · 原页定位锁定</span>
                  <p class="dt-text">商品完好且签收七日内支持无理由退换，凭订单记录原路退回。</p>
                </div>
                <span class="dl w-70" />
              </div>
              <!-- 上下循环扫过的光学激光线 -->
              <div class="laser-beam" aria-hidden="true" />
            </div>

            <div class="doc-callout">
              <div class="dc-badge">
                <AppIcon name="locate" :size="14" />
                <span>原页高亮直达</span>
              </div>
              <p class="dc-msg">每一句制度解答都直接锚定原文档所在页码与段落区域，找不到依据直接拒答。</p>
            </div>
          </div>
        </div>

        <!-- 第 3 幕：双源冲突拦截护盾天平 -->
        <div v-else class="scene-card scene-conflict">
          <div class="sc-header">
            <span class="sc-pill warn">
              <AppIcon name="alert" :size="14" />
              <span>检测到跨源数值分歧 · 已自动保护</span>
            </span>
          </div>

          <div class="conflict-arena">
            <div class="ca-card left">
              <span class="ca-source">生产实测记录</span>
              <strong class="ca-state">保留实测原值</strong>
              <span class="ca-chip">原始单位与时间</span>
            </div>

            <div class="ca-shield" aria-hidden="true">
              <span class="ca-ring" />
              <span class="ca-core">并陈</span>
            </div>

            <div class="ca-card right">
              <span class="ca-source">质检报告原件</span>
              <strong class="ca-state">保留报告原值</strong>
              <span class="ca-chip">原文版本与页码</span>
            </div>
          </div>

          <div class="ca-banner">
            <AppIcon name="shield" :size="15" />
            <span>绝不靠大模型猜测选边站，双方原值完整并陈，交由专家规则裁决</span>
          </div>
        </div>
      </div>
    </div>

    <!-- 底部剧场字幕与一键实跑入口 -->
    <div class="cinema-foot">
      <p class="cf-caption">{{ currentAct.headline }}</p>
      <div class="cf-actions">
        <button
          type="button"
          class="cf-pause"
          :aria-label="isPaused ? '继续自动演示' : '暂停自动演示'"
          :title="isPaused ? '继续自动演示' : '暂停自动演示'"
          @click="togglePause"
        >
          <AppIcon :name="isPaused ? 'chevron-right' : 'stop'" :size="14" />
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
  border-radius: 28px;
  background: linear-gradient(155deg, #0b1328 0%, #0f172a 55%, #0c162c 100%);
  border: 1px solid rgba(148, 163, 184, 0.22);
  box-shadow:
    0 32px 80px -20px rgba(15, 23, 42, 0.34),
    0 0 0 1px rgba(255, 255, 255, 0.06) inset;
  overflow: hidden;
  color: #f8fafc;
}

/* ── 随场景流转的极光光晕 ── */
.cinema-glow {
  position: absolute;
  inset: -20%;
  pointer-events: none;
  opacity: 0.72;
  transition: background 0.8s ease;
  background:
    radial-gradient(circle at 22% 24%, rgba(59, 130, 246, 0.28), transparent 46%),
    radial-gradient(circle at 78% 72%, rgba(14, 165, 233, 0.2), transparent 48%);
}

.cinema.accent-cyan .cinema-glow {
  background:
    radial-gradient(circle at 24% 28%, rgba(6, 182, 212, 0.28), transparent 46%),
    radial-gradient(circle at 76% 70%, rgba(99, 102, 241, 0.24), transparent 48%);
}

.cinema.accent-amber .cinema-glow {
  background:
    radial-gradient(circle at 24% 30%, rgba(249, 115, 22, 0.24), transparent 46%),
    radial-gradient(circle at 78% 72%, rgba(245, 158, 11, 0.2), transparent 48%);
}

/* ── 顶部三幕自动进度选择器 ── */
.cinema-tabs {
  position: relative;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  border-bottom: 1px solid rgba(148, 163, 184, 0.16);
  background: rgba(15, 23, 42, 0.55);
}

.ctab {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
  padding: 18px 24px 16px;
  border: none;
  border-right: 1px solid rgba(148, 163, 184, 0.12);
  background: transparent;
  color: #94a3b8;
  text-align: left;
  font-family: inherit;
  cursor: pointer;
  transition: background 0.2s, color 0.2s;
}

.ctab:last-child {
  border-right: none;
}

.ctab:hover {
  background: rgba(255, 255, 255, 0.03);
  color: #e2e8f0;
}

.ctab.is-active {
  background: rgba(255, 255, 255, 0.055);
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
  font-size: 16px;
  font-weight: 700;
}

.ctab-no {
  margin-left: auto;
  font-size: 13px;
  opacity: 0.65;
}

.ctab-sub {
  font-size: 13.5px;
  color: #94a3b8;
}

.ctab.is-active .ctab-sub {
  color: #cbd5e1;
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
}

.cinema.accent-cyan .ctab-fill {
  background: linear-gradient(90deg, #06b6d4 0%, #818cf8 100%);
}

.cinema.accent-amber .ctab-fill {
  background: linear-gradient(90deg, #f97316 0%, #fbbf24 100%);
}

/* ── 顶部提问胶囊 ── */
.cinema-prompt-row {
  position: relative;
  padding: 22px 28px 0;
}

.prompt-pill {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  padding: 13px 18px;
  border-radius: 16px;
  background: rgba(255, 255, 255, 0.06);
  border: 1px solid rgba(148, 163, 184, 0.22);
  animation: fadeSlideIn 0.45s cubic-bezier(0.22, 1, 0.36, 1) both;
}

.prompt-spark {
  width: 30px;
  height: 30px;
  border-radius: 9px;
  background: rgba(59, 130, 246, 0.22);
  color: #93c5fd;
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.prompt-text {
  font-size: 16.5px;
  font-weight: 600;
  color: #ffffff;
  flex: 1;
  min-width: 200px;
}

.prompt-badge {
  font-size: 13.5px;
  font-weight: 600;
  padding: 4px 12px;
  border-radius: 999px;
  background: rgba(56, 189, 248, 0.16);
  color: #7dd3fc;
  border: 1px solid rgba(56, 189, 248, 0.3);
}

.cinema.accent-amber .prompt-badge {
  background: rgba(251, 146, 60, 0.18);
  color: #fdba74;
  border-color: rgba(251, 146, 60, 0.34);
}

/* ── 主舞台 ── */
.cinema-stage {
  position: relative;
  display: grid;
  grid-template-columns: minmax(0, 0.85fr) minmax(0, 1.15fr);
  gap: 24px;
  align-items: center;
  padding: 24px 28px 26px;
  min-height: 318px;
}

.prism-flow {
  display: flex;
  align-items: center;
  justify-content: center;
}

.prism-svg {
  width: 100%;
  max-width: 380px;
  height: auto;
  overflow: visible;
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
    transform: translateY(-5px);
  }
}

/* ── 右侧定制视觉卡片 ── */
.result-theater {
  min-width: 0;
}

.scene-card {
  border-radius: 20px;
  padding: 22px 24px;
  background: rgba(255, 255, 255, 0.055);
  border: 1px solid rgba(148, 163, 184, 0.2);
  backdrop-filter: blur(10px);
  display: flex;
  flex-direction: column;
  gap: 18px;
  animation: fadeSlideIn 0.5s cubic-bezier(0.22, 1, 0.36, 1) both;
}

@keyframes fadeSlideIn {
  from {
    opacity: 0;
    transform: translateY(12px);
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
  font-size: 13.5px;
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

.sc-sub {
  font-size: 14px;
  color: #94a3b8;
  font-weight: 500;
}

/* Act 1：动画榜单柱状图 */
.bar-list {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.bar-meta {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 7px;
}

.bar-rank {
  font-size: 13px;
  font-weight: 700;
  color: #93c5fd;
  padding: 2px 8px;
  border-radius: 6px;
  background: rgba(59, 130, 246, 0.2);
}

.bar-name {
  font-size: 15.5px;
  font-weight: 600;
  color: #ffffff;
}

.bar-tag {
  margin-left: auto;
  font-size: 13.5px;
  color: #94a3b8;
}

.bar-track {
  height: 11px;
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
  animation: barGrow 0.9s cubic-bezier(0.16, 1, 0.3, 1) var(--delay) both;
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

.sc-footer-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.sc-footer-chips span {
  font-size: 13.5px;
  color: #cbd5e1;
  padding: 4px 11px;
  border-radius: 8px;
  background: rgba(15, 23, 42, 0.56);
  border: 1px solid rgba(148, 163, 184, 0.16);
}

/* Act 2：PDF 光学激光扫描器 */
.doc-scanner {
  display: grid;
  grid-template-columns: minmax(0, 1.18fr) minmax(0, 0.82fr);
  gap: 16px;
  align-items: center;
}

.doc-page {
  position: relative;
  padding: 16px;
  border-radius: 14px;
  background: rgba(15, 23, 42, 0.86);
  border: 1px solid rgba(56, 189, 248, 0.34);
  overflow: hidden;
}

.doc-page-top {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}

.doc-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #22d3ee;
}

.doc-name {
  font-size: 14px;
  font-weight: 600;
  color: #e2e8f0;
}

.doc-lines {
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.dl {
  display: block;
  height: 7px;
  border-radius: 999px;
  background: rgba(148, 163, 184, 0.22);
}

.dl.w-80 {
  width: 80%;
}
.dl.w-95 {
  width: 95%;
}
.dl.w-70 {
  width: 68%;
}

.doc-target-box {
  padding: 10px 12px;
  border-radius: 10px;
  background: rgba(6, 182, 212, 0.16);
  border: 1px solid rgba(34, 211, 238, 0.65);
  box-shadow: 0 0 24px rgba(34, 211, 238, 0.2);
}

.dt-tag {
  display: inline-block;
  font-size: 13px;
  font-weight: 700;
  color: #67e8f9;
  margin-bottom: 4px;
}

.dt-text {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.55;
  color: #f8fafc;
}

.laser-beam {
  position: absolute;
  left: 0;
  right: 0;
  height: 3px;
  background: linear-gradient(90deg, transparent, #22d3ee, transparent);
  box-shadow: 0 0 18px 4px rgba(34, 211, 238, 0.45);
  animation: laserSweep 3.2s ease-in-out infinite;
}

@keyframes laserSweep {
  0%,
  100% {
    top: 12%;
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
  padding: 5px 12px;
  border-radius: 999px;
  background: rgba(34, 211, 238, 0.16);
  color: #67e8f9;
  font-size: 13.5px;
  font-weight: 600;
}

.dc-msg {
  margin: 0;
  font-size: 14.5px;
  line-height: 1.7;
  color: #e2e8f0;
}

/* Act 3：冲突双值天平 */
.conflict-arena {
  display: flex;
  align-items: center;
  gap: 14px;
}

.ca-card {
  flex: 1;
  padding: 16px;
  border-radius: 14px;
  background: rgba(15, 23, 42, 0.78);
  border: 1px solid rgba(148, 163, 184, 0.22);
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.ca-card.left {
  border-color: rgba(56, 189, 248, 0.45);
}

.ca-card.right {
  border-color: rgba(251, 146, 60, 0.5);
}

.ca-source {
  font-size: 14px;
  color: #cbd5e1;
}

.ca-state {
  font-size: 17px;
  font-weight: 700;
  color: #ffffff;
}

.ca-chip {
  font-size: 13px;
  color: #94a3b8;
}

.ca-shield {
  position: relative;
  width: 54px;
  height: 54px;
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

.ca-core {
  width: 46px;
  height: 46px;
  border-radius: 50%;
  background: linear-gradient(135deg, #ea580c, #f59e0b);
  color: #ffffff;
  font-size: 14px;
  font-weight: 800;
  display: grid;
  place-items: center;
  box-shadow: 0 0 24px rgba(249, 115, 22, 0.5);
}

.ca-banner {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 10px 14px;
  border-radius: 12px;
  background: rgba(251, 146, 60, 0.14);
  border: 1px solid rgba(251, 146, 60, 0.28);
  font-size: 14px;
  color: #ffedd5;
}

/* ── 剧场底栏 ── */
.cinema-foot {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 14px;
  padding: 16px 28px 20px;
  border-top: 1px solid rgba(148, 163, 184, 0.14);
  background: rgba(15, 23, 42, 0.48);
}

.cf-caption {
  margin: 0;
  font-size: 15px;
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
  border: 1px solid rgba(148, 163, 184, 0.28);
  background: rgba(255, 255, 255, 0.06);
  color: #e2e8f0;
  display: grid;
  place-items: center;
  cursor: pointer;
  transition: background 0.16s, border-color 0.16s;
}

.cf-pause:hover {
  background: rgba(255, 255, 255, 0.14);
  border-color: rgba(255, 255, 255, 0.45);
}

.cf-cta {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 10px 20px;
  border-radius: 11px;
  border: none;
  background: #ffffff;
  color: #0f172a;
  font-family: inherit;
  font-size: 14.5px;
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
    padding: 18px 20px 22px;
  }
  .prism-svg {
    max-width: 320px;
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
    padding: 13px 18px;
  }
  .cinema-prompt-row,
  .cinema-foot {
    padding-left: 18px;
    padding-right: 18px;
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
}
</style>
