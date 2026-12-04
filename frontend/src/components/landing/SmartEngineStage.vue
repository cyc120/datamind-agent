<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ENGINE_SCENES, type EngineScene, type EngineSceneKey } from './landingPitchData'

const activeKey = ref<EngineSceneKey>('heal')
const isHovering = ref(false)
let autoTimer: number | null = null

const scene = computed<EngineScene>(
  () => ENGINE_SCENES.find((s) => s.key === activeKey.value) ?? ENGINE_SCENES[0],
)

onMounted(() => {
  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches
  if (reduced) return
  autoTimer = window.setInterval(() => {
    if (isHovering.value) return
    const idx = ENGINE_SCENES.findIndex((s) => s.key === activeKey.value)
    activeKey.value = ENGINE_SCENES[(idx + 1) % ENGINE_SCENES.length].key
  }, 5200)
})

onBeforeUnmount(() => {
  if (autoTimer !== null) window.clearInterval(autoTimer)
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

    <div class="engine-wrap">
      <div class="engine-head">
        <span class="e-pill">独创智能自愈调度引擎</span>
        <h2 class="e-title">
          多源并行加速，遇错精准自愈，<span class="e-accent">遇冲突即刻护航</span>
        </h2>
        <p class="e-sub">
          像高精度自动驾驶系统一样编排每一次复杂提问——快而不乱，错不连累，绝不盲目覆盖正确事实。
        </p>
      </div>

      <!-- 3 个通俗直观的动态场景按钮 -->
      <div class="scene-tabs" role="tablist" aria-label="切换智能引擎工作动画">
        <button
          v-for="item in ENGINE_SCENES"
          :key="item.key"
          type="button"
          role="tab"
          class="stab"
          :class="{ 'is-active': activeKey === item.key }"
          :aria-selected="activeKey === item.key"
          @click="activeKey = item.key"
        >
          <strong>{{ item.label }}</strong>
          <span>{{ item.tagline }}</span>
        </button>
      </div>

      <!-- 巨幅全动效可视化舞台（零日志、零代码、纯直观光流动画） -->
      <div class="engine-stage">
        <div class="stage-status">
          <span class="ss-dot" aria-hidden="true" />
          <span class="ss-text">{{ scene.badge }}</span>
        </div>

        <svg
          class="engine-svg"
          viewBox="0 0 920 300"
          role="img"
          :aria-label="`智能调度动画：${scene.label}`"
        >
          <!-- 背景轻轨道线 -->
          <g fill="none" stroke="rgba(148, 163, 184, 0.2)" stroke-width="2.5">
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

          <!-- 节点 1：自然语言提问 -->
          <g transform="translate(24, 108)">
            <rect
              width="172"
              height="84"
              rx="18"
              fill="rgba(15, 23, 42, 0.92)"
              stroke="rgba(148, 163, 184, 0.36)"
              stroke-width="1.6"
            />
            <circle cx="28" cy="34" r="6" fill="#60a5fa" />
            <text x="44" y="39" class="n-title">企业自然提问</text>
            <text x="22" y="64" class="n-sub">自动识别多路数据源</text>
          </g>

          <!-- 节点 2A（上）：业务数据库分支 -->
          <g transform="translate(332, 34)">
            <rect
              width="194"
              height="88"
              rx="18"
              fill="rgba(15, 23, 42, 0.92)"
              :stroke="activeKey === 'heal' ? '#38bdf8' : '#34d399'"
              stroke-width="2"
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

          <!-- 节点 2B（下）：企业文档分支 -->
          <g transform="translate(332, 178)">
            <!-- 自愈模式下的柔光修复环 -->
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
              width="194"
              height="88"
              rx="18"
              fill="rgba(15, 23, 42, 0.92)"
              :stroke="
                activeKey === 'heal'
                  ? '#fbbf24'
                  : activeKey === 'shield'
                    ? '#fb923c'
                    : '#34d399'
              "
              stroke-width="2"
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

          <!-- 节点 3：核验与安全护盾核心 -->
          <g transform="translate(646, 102)">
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
              stroke-width="2.2"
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
  background: linear-gradient(180deg, #070c18 0%, #0d1528 55%, #070c18 100%);
  color: #f8fafc;
  overflow: hidden;
  padding: 112px 0;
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

.engine-band.tone-amber .engine-aura {
  background:
    radial-gradient(circle at 24% 25%, rgba(251, 191, 36, 0.16), transparent 46%),
    radial-gradient(circle at 78% 72%, rgba(56, 189, 248, 0.16), transparent 46%);
}

.engine-band.tone-orange .engine-aura {
  background:
    radial-gradient(circle at 24% 25%, rgba(251, 146, 60, 0.18), transparent 46%),
    radial-gradient(circle at 78% 72%, rgba(234, 88, 12, 0.14), transparent 46%);
}

.engine-wrap {
  position: relative;
  max-width: 1200px;
  margin: 0 auto;
  padding: 0 36px;
}

.engine-head {
  text-align: center;
  max-width: 960px;
  margin: 0 auto 44px;
}

.e-pill {
  display: inline-block;
  padding: 6px 15px;
  border-radius: 999px;
  background: rgba(59, 130, 246, 0.16);
  border: 1px solid rgba(96, 165, 250, 0.34);
  color: #93c5fd;
  font-size: 14px;
  font-weight: 600;
  margin-bottom: 18px;
}

.e-title {
  margin: 0;
  font-size: clamp(2rem, 3.6vw, 3rem);
  font-weight: 800;
  line-height: 1.2;
  letter-spacing: -0.028em;
  color: #ffffff;
}

.e-accent {
  white-space: nowrap;
  background: linear-gradient(120deg, #93c5fd 0%, #38bdf8 60%, #6ee7b7 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}

.e-sub {
  margin: 16px 0 0;
  font-size: 17px;
  line-height: 1.75;
  color: #cbd5e1;
}

/* ── 场景切换 ── */
.scene-tabs {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 24px;
}

.stab {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 5px;
  padding: 18px 20px;
  border-radius: 16px;
  border: 1px solid rgba(148, 163, 184, 0.18);
  background: rgba(255, 255, 255, 0.035);
  color: #cbd5e1;
  text-align: left;
  font-family: inherit;
  cursor: pointer;
  transition: border-color 0.2s, background 0.2s, transform 0.2s;
}

.stab:hover {
  border-color: rgba(148, 163, 184, 0.42);
  background: rgba(255, 255, 255, 0.06);
}

.stab.is-active {
  background: rgba(59, 130, 246, 0.16);
  border-color: rgba(96, 165, 250, 0.7);
  color: #ffffff;
  transform: translateY(-2px);
}

.stab strong {
  font-size: 16.5px;
  font-weight: 700;
}

.stab span {
  font-size: 14px;
  color: #94a3b8;
}

.stab.is-active span {
  color: #dbeafe;
}

/* ── 动画主舞台 ── */
.engine-stage {
  border-radius: 24px;
  padding: 24px 28px 26px;
  background: rgba(15, 23, 42, 0.72);
  border: 1px solid rgba(148, 163, 184, 0.2);
  box-shadow: 0 24px 64px -20px rgba(0, 0, 0, 0.55);
  margin-bottom: 26px;
}

.stage-status {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 5px 13px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.06);
  border: 1px solid rgba(148, 163, 184, 0.2);
  margin-bottom: 10px;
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

.stage-caption {
  margin: 14px 0 0;
  text-align: center;
  font-size: 15.5px;
  line-height: 1.65;
  color: #e2e8f0;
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
  background: rgba(255, 255, 255, 0.04);
  border: 1px solid rgba(148, 163, 184, 0.16);
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.eb-item strong {
  font-size: 20px;
  font-weight: 800;
  color: #6ee7b7;
}

.eb-item span {
  font-size: 14.5px;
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
}

@media (prefers-reduced-motion: reduce) {
  .flow-pulse,
  .heal-ring {
    animation: none;
  }
}
</style>
