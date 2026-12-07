<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import AppIcon from '../ui/AppIcon.vue'
import {
  ENGINE_SCENES,
  type EngineNodeId,
  type EngineScene,
  type EngineSceneKey,
} from './landingPitchData'

const AUTO_DURATION_MS = 5800

const activeKey = ref<EngineSceneKey>('heal')
const selectedNode = ref<EngineNodeId>('doc')
const isHovering = ref(false)
const isPaused = ref(false)
const progress = ref(0)

let rafId: number | null = null
let lastTick = 0
let reducedMotion = false

const scene = computed<EngineScene>(
  () => ENGINE_SCENES.find((s) => s.key === activeKey.value) ?? ENGINE_SCENES[0],
)

const activeNodeInfo = computed(() => scene.value.nodeDetails[selectedNode.value])

function defaultNodeFor(key: EngineSceneKey): EngineNodeId {
  if (key === 'heal') return 'doc'
  if (key === 'shield') return 'verify'
  return 'sql'
}

function selectScene(key: EngineSceneKey): void {
  activeKey.value = key
  selectedNode.value = defaultNodeFor(key)
  progress.value = 0
  lastTick = performance.now()
}

function onSceneKeydown(event: KeyboardEvent, idx: number): void {
  const len = ENGINE_SCENES.length
  let next: number | null = null
  if (event.key === 'ArrowRight') next = (idx + 1) % len
  else if (event.key === 'ArrowLeft') next = (idx - 1 + len) % len
  else if (event.key === 'Home') next = 0
  else if (event.key === 'End') next = len - 1
  if (next === null) return
  event.preventDefault()
  selectScene(ENGINE_SCENES[next].key)
}

function togglePause(): void {
  isPaused.value = !isPaused.value
  lastTick = performance.now()
}

function tick(now: number): void {
  if (!lastTick) lastTick = now
  const dt = Math.min(120, now - lastTick)
  lastTick = now

  if (!reducedMotion && !isPaused.value && !isHovering.value) {
    progress.value += (dt / AUTO_DURATION_MS) * 100
    if (progress.value >= 100) {
      const idx = ENGINE_SCENES.findIndex((s) => s.key === activeKey.value)
      const nextKey = ENGINE_SCENES[(idx + 1) % ENGINE_SCENES.length].key
      activeKey.value = nextKey
      selectedNode.value = defaultNodeFor(nextKey)
      progress.value = 0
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
  <section
    id="engine"
    class="engine-band"
    :class="`tone-${scene.tone}`"
    @mouseenter="isHovering = true"
    @mouseleave="isHovering = false"
  >
    <div class="engine-aura" aria-hidden="true" />
    <div class="engine-grid-bg" aria-hidden="true" />

    <div class="engine-wrap">
      <div class="engine-head">
        <span class="e-pill">独创智能自愈调度引擎</span>
        <h2 class="e-title">
          多源并行加速，遇错精准自愈，<span class="e-accent">遇冲突即刻护航</span>
        </h2>
        <p class="e-sub">
          像高精度自动驾驶系统一样编排每一次复杂提问——快而不乱，错不连累，点击画布中任意节点可透视该环节保障机制。
        </p>
      </div>

      <!-- 3 个通俗直观的动态场景按钮（带进度条与键盘切换） -->
      <div class="scene-tabs" role="tablist" aria-label="切换智能引擎工作动画">
        <button
          v-for="(item, idx) in ENGINE_SCENES"
          :key="item.key"
          type="button"
          role="tab"
          class="stab"
          :class="{ 'is-active': activeKey === item.key }"
          :aria-selected="activeKey === item.key"
          :tabindex="activeKey === item.key ? 0 : -1"
          @click="selectScene(item.key)"
          @keydown="onSceneKeydown($event, idx)"
        >
          <strong>{{ item.label }}</strong>
          <span>{{ item.tagline }}</span>
          <span class="stab-bar" aria-hidden="true">
            <span
              class="stab-fill"
              :style="{ width: activeKey === item.key ? `${progress}%` : '0%' }"
            />
          </span>
        </button>
      </div>

      <!-- 巨幅全动效可交互舞台 -->
      <div class="engine-stage">
        <div class="stage-top">
          <div class="stage-status">
            <span class="ss-dot" aria-hidden="true" />
            <span class="ss-text">{{ scene.badge }}</span>
          </div>
          <div class="stage-controls">
            <span class="stage-tip">点击下方任意节点查看详情</span>
            <button
              type="button"
              class="stage-pause"
              :aria-label="isPaused ? '继续引擎场景轮播' : '暂停引擎场景轮播'"
              :title="isPaused ? '继续引擎场景轮播' : '暂停引擎场景轮播'"
              @click="togglePause"
            >
              <AppIcon :name="isPaused ? 'play' : 'pause'" :size="14" />
            </button>
          </div>
        </div>

        <svg
          class="engine-svg"
          viewBox="0 0 920 300"
          role="img"
          :aria-label="`智能调度动画：${scene.label}`"
        >
          <!-- 背景轻轨道线 -->
          <g fill="none" stroke="rgba(148, 163, 184, 0.22)" stroke-width="2.5">
            <path d="M 196 150 C 260 150, 266 78, 332 78" />
            <path d="M 196 150 C 260 150, 266 222, 332 222" />
            <path d="M 526 78 C 584 78, 592 150, 646 150" />
            <path d="M 526 222 C 584 222, 592 150, 646 150" />
            <path d="M 812 150 L 892 150" />
          </g>

          <!-- 动态光束流：随场景智能变色与控制流向 -->
          <g fill="none" stroke-width="3.2" stroke-linecap="round">
            <!-- 上支路（业务库） -->
            <path
              d="M 196 150 C 260 150, 266 78, 332 78"
              :stroke="activeKey === 'heal' ? '#38bdf8' : activeKey === 'shield' ? '#38bdf8' : '#34d399'"
              :stroke-dasharray="activeKey === 'heal' ? 'none' : '32 130'"
              :class="{ 'flow-pulse': activeKey !== 'heal', 'dim-line': activeKey === 'heal' }"
            />
            <path
              d="M 526 78 C 584 78, 592 150, 646 150"
              :stroke="activeKey === 'heal' ? '#38bdf8' : activeKey === 'shield' ? '#fb923c' : '#34d399'"
              :stroke-dasharray="activeKey === 'heal' ? 'none' : '32 130'"
              :class="{ 'flow-pulse': activeKey !== 'heal', 'dim-line': activeKey === 'heal' }"
            />

            <!-- 下支路（企业文档） -->
            <path
              d="M 196 150 C 260 150, 266 222, 332 222"
              :stroke="activeKey === 'heal' ? '#fbbf24' : activeKey === 'shield' ? '#fb923c' : '#34d399'"
              stroke-dasharray="32 130"
              class="flow-pulse"
            />
            <path
              d="M 526 222 C 584 222, 592 150, 646 150"
              :stroke="activeKey === 'heal' ? '#fbbf24' : activeKey === 'shield' ? '#fb923c' : '#34d399'"
              stroke-dasharray="32 130"
              class="flow-pulse"
            />

            <!-- 输出通道（冲突时断开拦截） -->
            <path
              v-if="activeKey !== 'shield'"
              d="M 812 150 L 892 150"
              :stroke="activeKey === 'heal' ? '#fbbf24' : '#34d399'"
              stroke-dasharray="18 44"
              class="flow-pulse"
            />
          </g>

          <!-- 节点 1：自然语言提问（可交互） -->
          <g
            transform="translate(24, 108)"
            class="engine-node"
            :class="{ 'is-focused': selectedNode === 'query' }"
            role="button"
            tabindex="0"
            aria-label="查看节点详情：企业自然提问"
            @mouseenter="selectedNode = 'query'"
            @focus="selectedNode = 'query'"
            @click="selectedNode = 'query'"
            @keydown.enter.prevent="selectedNode = 'query'"
            @keydown.space.prevent="selectedNode = 'query'"
          >
            <rect
              v-if="selectedNode === 'query'"
              x="-5"
              y="-5"
              width="182"
              height="94"
              rx="22"
              fill="none"
              stroke="rgba(96, 165, 250, 0.55)"
              stroke-width="1.6"
            />
            <rect
              width="172"
              height="84"
              rx="18"
              fill="rgba(15, 23, 42, 0.94)"
              :stroke="selectedNode === 'query' ? '#60a5fa' : 'rgba(148, 163, 184, 0.36)'"
              :stroke-width="selectedNode === 'query' ? 2.2 : 1.6"
            />
            <circle cx="28" cy="34" r="6" fill="#60a5fa" />
            <text x="44" y="39" class="n-title">企业自然提问</text>
            <text x="22" y="64" class="n-sub">自动识别多路数据源</text>
          </g>

          <!-- 节点 2A（上）：业务数据库分支（可交互） -->
          <g
            transform="translate(332, 34)"
            class="engine-node"
            :class="{ 'is-focused': selectedNode === 'sql' }"
            role="button"
            tabindex="0"
            aria-label="查看节点详情：业务数据库通道"
            @mouseenter="selectedNode = 'sql'"
            @focus="selectedNode = 'sql'"
            @click="selectedNode = 'sql'"
            @keydown.enter.prevent="selectedNode = 'sql'"
            @keydown.space.prevent="selectedNode = 'sql'"
          >
            <rect
              v-if="selectedNode === 'sql'"
              x="-5"
              y="-5"
              width="204"
              height="98"
              rx="22"
              fill="none"
              :stroke="activeKey === 'heal' ? 'rgba(56, 189, 248, 0.55)' : 'rgba(52, 211, 153, 0.55)'"
              stroke-width="1.8"
            />
            <rect
              width="194"
              height="88"
              rx="18"
              fill="rgba(15, 23, 42, 0.94)"
              :stroke="activeKey === 'heal' ? '#38bdf8' : '#34d399'"
              :stroke-width="selectedNode === 'sql' ? 2.4 : 1.9"
            />
            <circle
              cx="26"
              cy="34"
              r="6"
              :fill="activeKey === 'heal' ? '#38bdf8' : '#34d399'"
            />
            <text x="42" y="39" class="n-title">业务数据库通道</text>
            <text
              x="22"
              y="66"
              class="n-state"
              :fill="activeKey === 'heal' ? '#7dd3fc' : '#6ee7b7'"
            >
              {{
                activeKey === 'heal'
                  ? '✓ 结果锁定 · 复用不重跑'
                  : activeKey === 'shield'
                    ? '● 保留生产实测原值'
                    : '● 只读安全并行检索'
              }}
            </text>
          </g>

          <!-- 节点 2B（下）：企业文档分支（可交互） -->
          <g
            transform="translate(332, 178)"
            class="engine-node"
            :class="{ 'is-focused': selectedNode === 'doc' }"
            role="button"
            tabindex="0"
            aria-label="查看节点详情：企业文档与图纸"
            @mouseenter="selectedNode = 'doc'"
            @focus="selectedNode = 'doc'"
            @click="selectedNode = 'doc'"
            @keydown.enter.prevent="selectedNode = 'doc'"
            @keydown.space.prevent="selectedNode = 'doc'"
          >
            <rect
              v-if="activeKey === 'heal'"
              x="-6"
              y="-6"
              width="206"
              height="100"
              rx="22"
              fill="none"
              stroke="#fbbf24"
              stroke-width="2"
              class="heal-ring"
            />
            <rect
              v-else-if="selectedNode === 'doc'"
              x="-5"
              y="-5"
              width="204"
              height="98"
              rx="22"
              fill="none"
              :stroke="activeKey === 'shield' ? 'rgba(251, 146, 60, 0.55)' : 'rgba(52, 211, 153, 0.55)'"
              stroke-width="1.8"
            />
            <rect
              width="194"
              height="88"
              rx="18"
              fill="rgba(15, 23, 42, 0.94)"
              :stroke="
                activeKey === 'heal'
                  ? '#fbbf24'
                  : activeKey === 'shield'
                    ? '#fb923c'
                    : '#34d399'
              "
              :stroke-width="selectedNode === 'doc' ? 2.4 : 1.9"
            />
            <circle
              cx="26"
              cy="34"
              r="6"
              :fill="
                activeKey === 'heal'
                  ? '#fbbf24'
                  : activeKey === 'shield'
                    ? '#fb923c'
                    : '#34d399'
              "
            />
            <text x="42" y="39" class="n-title">企业文档与图纸</text>
            <text
              x="22"
              y="66"
              class="n-state"
              :fill="
                activeKey === 'heal'
                  ? '#fde68a'
                  : activeKey === 'shield'
                    ? '#fdba74'
                    : '#6ee7b7'
              "
            >
              {{
                activeKey === 'heal'
                  ? '↻ 仅对该分支精准自愈'
                  : activeKey === 'shield'
                    ? '● 保留报告原始数值'
                    : '● 原页坐标并行定位'
              }}
            </text>
          </g>

          <!-- 节点 3：核验与安全护盾核心（可交互） -->
          <g
            transform="translate(646, 102)"
            class="engine-node"
            :class="{ 'is-focused': selectedNode === 'verify' }"
            role="button"
            tabindex="0"
            aria-label="查看节点详情：核验与安全护盾"
            @mouseenter="selectedNode = 'verify'"
            @focus="selectedNode = 'verify'"
            @click="selectedNode = 'verify'"
            @keydown.enter.prevent="selectedNode = 'verify'"
            @keydown.space.prevent="selectedNode = 'verify'"
          >
            <rect
              v-if="activeKey === 'shield'"
              x="-7"
              y="-7"
              width="180"
              height="110"
              rx="24"
              fill="none"
              stroke="#fb923c"
              stroke-width="2.2"
              class="heal-ring"
            />
            <rect
              v-else-if="selectedNode === 'verify'"
              x="-5"
              y="-5"
              width="176"
              height="106"
              rx="23"
              fill="none"
              :stroke="activeKey === 'heal' ? 'rgba(251, 191, 36, 0.55)' : 'rgba(52, 211, 153, 0.55)'"
              stroke-width="1.8"
            />
            <rect
              width="166"
              height="96"
              rx="20"
              fill="rgba(15, 23, 42, 0.96)"
              :stroke="
                activeKey === 'shield'
                  ? '#fb923c'
                  : activeKey === 'heal'
                    ? '#fbbf24'
                    : '#34d399'
              "
              :stroke-width="selectedNode === 'verify' ? 2.6 : 2.1"
            />
            <text x="83" y="42" text-anchor="middle" class="n-title-lg">
              {{
                activeKey === 'shield'
                  ? '冲突安全护盾'
                  : activeKey === 'heal'
                    ? '结果复核通过'
                    : '跨源交叉核验'
              }}
            </text>
            <text
              x="83"
              y="70"
              text-anchor="middle"
              class="n-state"
              :fill="
                activeKey === 'shield'
                  ? '#fdba74'
                  : activeKey === 'heal'
                    ? '#fde68a'
                    : '#6ee7b7'
              "
            >
              {{
                activeKey === 'shield'
                  ? '已暂停盲猜 · 并陈呈现'
                  : activeKey === 'heal'
                    ? '零误改 · 全程留痕'
                    : '输出可信证据结论'
              }}
            </text>
          </g>
        </svg>

        <!-- 实时节点透视条：随悬停/点击节点同步更新 -->
        <div class="node-inspector">
          <div class="ni-head">
            <strong>{{ activeNodeInfo.title }}</strong>
            <span class="ni-badge">{{ activeNodeInfo.status }}</span>
          </div>
          <p class="ni-desc">{{ activeNodeInfo.detail }}</p>
        </div>

        <p class="stage-caption">{{ scene.summary }}</p>
      </div>

      <!-- 3 条高管一眼看懂的底层保障标签 -->
      <div class="engine-badges">
        <div class="eb-item">
          <strong>0 误改</strong>
          <span>精准局部自愈，不碰已核对正确的业务数据</span>
        </div>
        <div class="eb-item">
          <strong>双源并行</strong>
          <span>业务库与非结构化文档同步加速，无需漫长等待</span>
        </div>
        <div class="eb-item">
          <strong>只读护航</strong>
          <span>严守数据安全红线，绝不对生产数据库写入或篡改</span>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.engine-band {
  position: relative;
  background: linear-gradient(180deg, #060b16 0%, #0d1528 55%, #060b16 100%);
  color: #f8fafc;
  overflow: hidden;
  padding: 108px 0;
  scroll-margin-top: 68px;
}

.engine-aura {
  position: absolute;
  inset: -15%;
  pointer-events: none;
  transition: background 0.8s ease;
  background:
    radial-gradient(circle at 22% 20%, rgba(52, 211, 153, 0.16), transparent 45%),
    radial-gradient(circle at 80% 78%, rgba(56, 189, 248, 0.16), transparent 45%);
}

.engine-grid-bg {
  position: absolute;
  inset: 0;
  pointer-events: none;
  opacity: 0.36;
  background-image: radial-gradient(rgba(148, 163, 184, 0.24) 1px, transparent 1px);
  background-size: 26px 26px;
  mask-image: radial-gradient(circle at 50% 45%, black 35%, transparent 82%);
}

.engine-band.tone-amber .engine-aura {
  background:
    radial-gradient(circle at 24% 25%, rgba(251, 191, 36, 0.17), transparent 46%),
    radial-gradient(circle at 78% 72%, rgba(56, 189, 248, 0.16), transparent 46%);
}

.engine-band.tone-orange .engine-aura {
  background:
    radial-gradient(circle at 24% 25%, rgba(251, 146, 60, 0.19), transparent 46%),
    radial-gradient(circle at 78% 72%, rgba(234, 88, 12, 0.15), transparent 46%);
}

.engine-wrap {
  position: relative;
  max-width: 1200px;
  margin: 0 auto;
  padding: 0 36px;
}

.engine-head {
  text-align: center;
  max-width: 920px;
  margin: 0 auto 42px;
}

.e-pill {
  display: inline-block;
  padding: 6px 15px;
  border-radius: 999px;
  background: rgba(59, 130, 246, 0.16);
  border: 1px solid rgba(96, 165, 250, 0.36);
  color: #93c5fd;
  font-size: 14px;
  font-weight: 600;
  margin-bottom: 16px;
}

.e-title {
  margin: 0;
  font-size: clamp(1.95rem, 3.4vw, 2.9rem);
  font-weight: 800;
  line-height: 1.22;
  letter-spacing: -0.028em;
  color: #ffffff;
  text-wrap: balance;
}

.e-accent {
  white-space: nowrap;
  background: linear-gradient(120deg, #93c5fd 0%, #38bdf8 60%, #6ee7b7 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}

.e-sub {
  margin: 15px auto 0;
  max-width: 760px;
  font-size: 16px;
  line-height: 1.75;
  color: #cbd5e1;
  text-wrap: balance;
}

/* ── 场景切换 ── */
.scene-tabs {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 22px;
}

.stab {
  position: relative;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 5px;
  padding: 17px 20px 19px;
  border-radius: 16px;
  border: 1px solid rgba(148, 163, 184, 0.2);
  background: rgba(255, 255, 255, 0.04);
  color: #cbd5e1;
  text-align: left;
  font-family: inherit;
  cursor: pointer;
  transition: border-color 0.2s, background 0.2s, transform 0.2s;
}

.stab:hover {
  border-color: rgba(148, 163, 184, 0.45);
  background: rgba(255, 255, 255, 0.07);
}

.stab.is-active {
  background: rgba(59, 130, 246, 0.17);
  border-color: rgba(96, 165, 250, 0.72);
  color: #ffffff;
  transform: translateY(-2px);
}

.stab strong {
  font-size: 16px;
  font-weight: 700;
}

.stab span {
  font-size: 13.5px;
  color: #94a3b8;
}

.stab.is-active span {
  color: #dbeafe;
}

.stab-bar {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 2.5px;
  background: rgba(148, 163, 184, 0.12);
}

.stab-fill {
  display: block;
  height: 100%;
  background: linear-gradient(90deg, #34d399, #38bdf8);
}

.engine-band.tone-amber .stab-fill {
  background: linear-gradient(90deg, #fbbf24, #38bdf8);
}

.engine-band.tone-orange .stab-fill {
  background: linear-gradient(90deg, #fb923c, #fbbf24);
}

/* ── 动画主舞台 ── */
.engine-stage {
  border-radius: 24px;
  padding: 22px 26px 24px;
  background: rgba(15, 23, 42, 0.78);
  border: 1px solid rgba(148, 163, 184, 0.22);
  box-shadow: 0 24px 64px -20px rgba(0, 0, 0, 0.55);
  margin-bottom: 24px;
}

.stage-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 8px;
}

.stage-status {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 5px 13px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.06);
  border: 1px solid rgba(148, 163, 184, 0.22);
}

.stage-controls {
  display: inline-flex;
  align-items: center;
  gap: 10px;
}

.stage-tip {
  font-size: 13px;
  color: #94a3b8;
}

.stage-pause {
  width: 34px;
  height: 34px;
  border-radius: 9px;
  border: 1px solid rgba(148, 163, 184, 0.28);
  background: rgba(255, 255, 255, 0.06);
  color: #e2e8f0;
  display: grid;
  place-items: center;
  cursor: pointer;
  transition: background 0.16s, border-color 0.16s;
}

.stage-pause:hover {
  background: rgba(255, 255, 255, 0.14);
  border-color: rgba(255, 255, 255, 0.45);
}

.ss-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #34d399;
}

.engine-band.tone-amber .ss-dot {
  background: #fbbf24;
}

.engine-band.tone-orange .ss-dot {
  background: #fb923c;
}

.ss-text {
  font-size: 13.5px;
  font-weight: 600;
  color: #e2e8f0;
}

.engine-svg {
  width: 100%;
  height: auto;
  display: block;
}

.engine-node {
  cursor: pointer;
  outline: none;
}

.engine-node rect {
  transition: stroke 0.2s, stroke-width 0.2s, filter 0.2s;
}

.engine-node.is-focused rect {
  filter: drop-shadow(0 0 12px rgba(56, 189, 248, 0.22));
}

.flow-pulse {
  animation: engineFlow 1.7s linear infinite;
}

.dim-line {
  opacity: 0.35;
}

@keyframes engineFlow {
  from {
    stroke-dashoffset: 162;
  }
  to {
    stroke-dashoffset: 0;
  }
}

.heal-ring {
  animation: ringGlow 1.9s ease-in-out infinite;
}

@keyframes ringGlow {
  0%,
  100% {
    opacity: 0.25;
  }
  50% {
    opacity: 0.92;
  }
}

.n-title {
  font-family: var(--font-sans);
  font-size: 16px;
  font-weight: 700;
  fill: #ffffff;
}

.n-title-lg {
  font-family: var(--font-sans);
  font-size: 17px;
  font-weight: 800;
  fill: #ffffff;
}

.n-sub {
  font-family: var(--font-sans);
  font-size: 13.5px;
  fill: #94a3b8;
}

.n-state {
  font-family: var(--font-sans);
  font-size: 13.5px;
  font-weight: 600;
}

/* ── 节点实时透视栏 ── */
.node-inspector {
  margin-top: 12px;
  padding: 13px 16px;
  border-radius: 14px;
  background: rgba(255, 255, 255, 0.05);
  border: 1px solid rgba(148, 163, 184, 0.2);
}

.ni-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 12px;
  margin-bottom: 5px;
}

.ni-head strong {
  font-size: 14.5px;
  color: #ffffff;
}

.ni-badge {
  font-size: 12px;
  font-weight: 600;
  padding: 2px 10px;
  border-radius: 999px;
  background: rgba(56, 189, 248, 0.16);
  color: #7dd3fc;
}

.engine-band.tone-amber .ni-badge {
  background: rgba(251, 191, 36, 0.18);
  color: #fde68a;
}

.engine-band.tone-orange .ni-badge {
  background: rgba(251, 146, 60, 0.18);
  color: #fdba74;
}

.ni-desc {
  margin: 0;
  font-size: 14px;
  line-height: 1.6;
  color: #cbd5e1;
}

.stage-caption {
  margin: 14px 0 0;
  text-align: center;
  font-size: 14.5px;
  line-height: 1.65;
  color: #94a3b8;
}

/* ── 底部三大保障 ── */
.engine-badges {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
}

.eb-item {
  padding: 20px 22px;
  border-radius: 16px;
  background: rgba(255, 255, 255, 0.045);
  border: 1px solid rgba(148, 163, 184, 0.18);
  display: flex;
  flex-direction: column;
  gap: 6px;
  transition: border-color 0.2s, background 0.2s;
}

.eb-item:hover {
  border-color: rgba(110, 231, 183, 0.42);
  background: rgba(255, 255, 255, 0.07);
}

.eb-item strong {
  font-size: 20px;
  font-weight: 800;
  color: #6ee7b7;
}

.eb-item span {
  font-size: 14px;
  line-height: 1.6;
  color: #cbd5e1;
}

@media (max-width: 900px) {
  .engine-band {
    padding: 76px 0;
  }
  .engine-wrap {
    padding: 0 20px;
  }
  .scene-tabs,
  .engine-badges {
    grid-template-columns: minmax(0, 1fr);
  }
  .stage-tip {
    display: none;
  }
}

@media (prefers-reduced-motion: reduce) {
  .flow-pulse,
  .heal-ring {
    animation: none;
  }
}
</style>
