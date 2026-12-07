<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import AppIcon from '../ui/AppIcon.vue'
import {
  CONTRAST_SCENARIOS,
  VALUE_PILLARS,
  type ContrastScenario,
  type ContrastScenarioKey,
} from './landingPitchData'

const router = useRouter()

const activeKey = ref<ContrastScenarioKey>('metric')
const proofExpanded = ref(false)

const scenario = computed<ContrastScenario>(
  () => CONTRAST_SCENARIOS.find((s) => s.key === activeKey.value) ?? CONTRAST_SCENARIOS[0],
)

function selectScenario(key: ContrastScenarioKey): void {
  activeKey.value = key
  proofExpanded.value = false
}

function onScenarioKeydown(event: KeyboardEvent, idx: number): void {
  const len = CONTRAST_SCENARIOS.length
  let next: number | null = null
  if (event.key === 'ArrowRight') next = (idx + 1) % len
  else if (event.key === 'ArrowLeft') next = (idx - 1 + len) % len
  else if (event.key === 'Home') next = 0
  else if (event.key === 'End') next = len - 1
  if (next === null) return
  event.preventDefault()
  selectScenario(CONTRAST_SCENARIOS[next].key)
}
</script>

<template>
  <section id="value" class="contrast-sec">
    <div class="sec-wrap">
      <div class="sec-head">
        <span class="kicker">为什么企业敢把决策交给 DataMind</span>
        <h2 class="heading">
          告别“黑箱盲猜”，让每一句回答<span class="hl">清晰可见</span>
        </h2>
        <p class="sec-sub">
          切换下方典型业务场景，直观对比普通黑箱大模型与 DataMind 可解释证据闭环的真实差距。
        </p>
      </div>

      <!-- 交互场景切换药丸 -->
      <div class="scenario-bar" role="tablist" aria-label="选择对照业务场景">
        <button
          v-for="(item, idx) in CONTRAST_SCENARIOS"
          :key="item.key"
          type="button"
          role="tab"
          class="sc-tab"
          :class="{ 'is-active': activeKey === item.key }"
          :aria-selected="activeKey === item.key"
          :tabindex="activeKey === item.key ? 0 : -1"
          @click="selectScenario(item.key)"
          @keydown="onScenarioKeydown($event, idx)"
        >
          <AppIcon :name="item.icon" :size="15" />
          <span>{{ item.tabLabel }}</span>
        </button>
      </div>

      <!-- 当前对比问题提示条 -->
      <div class="question-strip">
        <span class="qs-tag">同一提问</span>
        <span class="qs-text">{{ scenario.question }}</span>
      </div>

      <!-- 直观对比舞台 -->
      <div :key="scenario.key" class="versus-grid">
        <!-- 左：普通黑箱 AI -->
        <div class="v-card v-old">
          <div class="v-top">
            <span class="v-badge old">普通大模型问答</span>
            <span class="v-mood">看不见过程，不敢直接用</span>
          </div>

          <div class="v-visual old-vis">
            <div class="fog-box" aria-hidden="true">
              <div class="fog-bar b1" />
              <div class="fog-bar b2" />
              <span class="fog-q">?</span>
            </div>
            <div class="fog-arrow" aria-hidden="true">→</div>
            <div class="fog-ans">
              <span class="fog-bubble">{{ scenario.oldBubble }}</span>
            </div>
          </div>

          <ul class="v-points old-pts">
            <li v-for="pt in scenario.oldPoints" :key="pt">{{ pt }}</li>
          </ul>
        </div>

        <!-- 中间过渡光箭 -->
        <div class="v-bridge" aria-hidden="true">
          <span class="bridge-orb">
            <AppIcon name="chevron-right" :size="20" />
          </span>
        </div>

        <!-- 右：DataMind Agent（含可点击 [1] 角标原位展开证据快照） -->
        <div class="v-card v-new">
          <div class="v-top">
            <span class="v-badge new">DataMind Agent</span>
            <span class="v-mood ok">每条结论，都有据可查</span>
          </div>

          <div class="v-visual new-vis">
            <div class="lit-sources" aria-hidden="true">
              <span class="ls-pill">业务库</span>
              <span class="ls-pill">原文档</span>
              <span class="ls-pill">工程图</span>
            </div>
            <div class="lit-beam" aria-hidden="true" />
            <div class="lit-ans">
              <span class="lit-check" aria-hidden="true"><AppIcon name="check" :size="15" /></span>
              <div class="lit-copy">
                <strong class="lit-summary">
                  {{ scenario.newSummary }}
                  <button
                    type="button"
                    class="cite-marker-btn tabular-mono"
                    :class="{ 'is-open': proofExpanded }"
                    :aria-expanded="proofExpanded"
                    :title="proofExpanded ? '收起证据来源预览' : '点击预览证据来源快照'"
                    @click="proofExpanded = !proofExpanded"
                  >
                    [1]
                  </button>
                </strong>
                <span>{{ scenario.newHint }}</span>
              </div>
            </div>
          </div>

          <!-- 点击 [1] 角标展开的交互证据透视抽屉 -->
          <div v-if="proofExpanded" class="proof-drawer">
            <div class="pd-head">
              <AppIcon name="locate" :size="14" />
              <strong>{{ scenario.citationTitle }}</strong>
              <span class="pd-src">{{ scenario.citationSource }}</span>
            </div>
            <p class="pd-excerpt">{{ scenario.citationExcerpt }}</p>
          </div>

          <ul class="v-points new-pts">
            <li v-for="pt in scenario.newPoints" :key="pt">{{ pt }}</li>
          </ul>
        </div>
      </div>

      <!-- 三大核心价值大卡（带直达对应功能入口） -->
      <div class="pillars-row">
        <article v-for="p in VALUE_PILLARS" :key="p.title" class="vp-card">
          <span class="vp-icon"><AppIcon :name="p.icon" :size="20" /></span>
          <h3 class="vp-title">{{ p.title }}</h3>
          <p class="vp-desc">{{ p.desc }}</p>
          <button type="button" class="vp-link" @click="router.push(p.to)">
            <span>{{ p.actionLabel }}</span>
            <AppIcon name="chevron-right" :size="14" />
          </button>
        </article>
      </div>
    </div>
  </section>
</template>

<style scoped>
.contrast-sec {
  padding: 104px 0;
  background: var(--color-void);
  scroll-margin-top: 68px;
}

.sec-wrap {
  max-width: 1200px;
  margin: 0 auto;
  padding: 0 36px;
}

.sec-head {
  text-align: center;
  max-width: 860px;
  margin: 0 auto 30px;
}

.kicker {
  display: inline-block;
  font-size: 14px;
  font-weight: 600;
  color: var(--color-accent);
  padding: 5px 14px;
  border-radius: 999px;
  background: var(--color-accent-soft);
  margin-bottom: 14px;
}

.heading {
  margin: 0;
  font-size: clamp(2rem, 3.5vw, 2.95rem);
  font-weight: 800;
  line-height: 1.18;
  letter-spacing: -0.03em;
  color: var(--color-text);
  text-wrap: balance;
}

.hl {
  white-space: nowrap;
  background: linear-gradient(120deg, #1d4ed8 0%, #0284c7 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}

.sec-sub {
  margin: 14px auto 0;
  max-width: 620px;
  font-size: 15.5px;
  line-height: 1.7;
  color: var(--color-muted);
  text-wrap: balance;
}

/* ── 场景切换药丸 ── */
.scenario-bar {
  display: flex;
  justify-content: center;
  flex-wrap: wrap;
  gap: 10px;
  margin: 0 auto 18px;
}

.sc-tab {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 9px 18px;
  border-radius: 999px;
  border: 1px solid var(--color-line-strong);
  background: #ffffff;
  color: var(--color-body);
  font-family: inherit;
  font-size: 14.5px;
  font-weight: 600;
  cursor: pointer;
  box-shadow: var(--shadow-xs);
  transition: border-color 0.16s, background 0.16s, color 0.16s, transform 0.16s, box-shadow 0.16s;
}

.sc-tab:hover {
  border-color: var(--color-accent);
  color: var(--color-accent);
}

.sc-tab.is-active {
  background: var(--color-accent);
  border-color: var(--color-accent);
  color: #ffffff;
  box-shadow: 0 10px 24px -10px rgba(29, 78, 216, 0.55);
  transform: translateY(-1px);
}

.question-strip {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: 10px;
  margin: 0 auto 24px;
  padding: 10px 18px;
  max-width: 780px;
  border-radius: 14px;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-line);
}

.qs-tag {
  font-size: 12.5px;
  font-weight: 700;
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--color-accent-soft);
  color: var(--color-accent);
}

.qs-text {
  font-size: 15px;
  font-weight: 600;
  color: var(--color-text);
}

/* ── 黑箱 vs 透明双卡 ── */
.versus-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 48px minmax(0, 1fr);
  gap: 16px;
  align-items: stretch;
  margin-bottom: 32px;
  animation: fadeCard 0.34s cubic-bezier(0.22, 1, 0.36, 1) both;
}

@keyframes fadeCard {
  from {
    opacity: 0;
    transform: translateY(8px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

.v-card {
  padding: 26px;
  border-radius: 22px;
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.v-old {
  background: #f8fafc;
  border: 1px solid var(--color-line);
}

.v-new {
  background:
    radial-gradient(circle at 92% 8%, rgba(29, 78, 216, 0.08), transparent 55%),
    #ffffff;
  border: 1.5px solid rgba(29, 78, 216, 0.3);
  box-shadow: 0 20px 50px -22px rgba(29, 78, 216, 0.22);
}

.v-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.v-badge {
  font-size: 13.5px;
  font-weight: 700;
  padding: 5px 13px;
  border-radius: 999px;
}

.v-badge.old {
  background: #e2e8f0;
  color: #475569;
}

.v-badge.new {
  background: var(--color-accent);
  color: #ffffff;
}

.v-mood {
  font-size: 13.5px;
  color: var(--color-muted);
  font-weight: 500;
}

.v-mood.ok {
  color: var(--color-accent);
  font-weight: 600;
}

/* 视觉图块 */
.v-visual {
  padding: 18px 16px;
  border-radius: 16px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-height: 110px;
}

.old-vis {
  background: #f1f5f9;
  border: 1px dashed rgba(100, 116, 139, 0.32);
}

.fog-box {
  position: relative;
  width: 88px;
  height: 60px;
  border-radius: 12px;
  background: #1e293b;
  display: grid;
  place-items: center;
  flex-shrink: 0;
  overflow: hidden;
}

.fog-bar {
  position: absolute;
  height: 6px;
  border-radius: 999px;
  background: rgba(148, 163, 184, 0.2);
}

.fog-bar.b1 {
  width: 58%;
  top: 13px;
  left: 13px;
}

.fog-bar.b2 {
  width: 42%;
  bottom: 13px;
  right: 13px;
}

.fog-q {
  font-size: 24px;
  font-weight: 800;
  color: #94a3b8;
  animation: gentlePulse 2.4s ease-in-out infinite;
}

.fog-arrow {
  font-size: 19px;
  color: #94a3b8;
}

.fog-ans {
  flex: 1;
  min-width: 0;
}

.fog-bubble {
  display: inline-block;
  padding: 10px 13px;
  border-radius: 12px;
  background: #ffffff;
  border: 1px solid rgba(100, 116, 139, 0.22);
  color: #64748b;
  font-size: 13.5px;
  line-height: 1.55;
  font-style: italic;
}

.new-vis {
  background: linear-gradient(135deg, rgba(29, 78, 216, 0.055), rgba(6, 182, 212, 0.065));
  border: 1px solid rgba(29, 78, 216, 0.18);
}

.lit-sources {
  display: flex;
  flex-direction: column;
  gap: 5px;
  flex-shrink: 0;
}

.ls-pill {
  padding: 3px 9px;
  border-radius: 7px;
  background: #ffffff;
  border: 1px solid rgba(29, 78, 216, 0.22);
  font-size: 12.5px;
  font-weight: 600;
  color: var(--color-accent);
  text-align: center;
}

.lit-beam {
  flex: 0 0 28px;
  height: 3px;
  border-radius: 999px;
  background: linear-gradient(90deg, #1d4ed8, #06b6d4);
  position: relative;
  overflow: hidden;
}

.lit-beam::after {
  content: '';
  position: absolute;
  inset: 0;
  background: linear-gradient(90deg, transparent, #ffffff, transparent);
  animation: beamSlide 1.8s linear infinite;
}

@keyframes beamSlide {
  from {
    transform: translateX(-100%);
  }
  to {
    transform: translateX(100%);
  }
}

.lit-ans {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 11px 13px;
  border-radius: 13px;
  background: #ffffff;
  border: 1px solid rgba(29, 78, 216, 0.24);
  box-shadow: var(--shadow-xs);
}

.lit-check {
  width: 30px;
  height: 30px;
  border-radius: 9px;
  background: var(--color-ok-soft);
  color: var(--color-ok);
  display: grid;
  place-items: center;
  flex-shrink: 0;
  margin-top: 1px;
}

.lit-copy {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.lit-summary {
  font-size: 14px;
  line-height: 1.5;
  color: var(--color-text);
}

.cite-marker-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  margin-left: 4px;
  padding: 1px 6px;
  border-radius: 6px;
  border: 1px solid rgba(29, 78, 216, 0.35);
  background: var(--color-accent-soft);
  color: var(--color-accent);
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
  vertical-align: 1px;
  transition: background 0.15s, color 0.15s, transform 0.15s;
}

.cite-marker-btn:hover,
.cite-marker-btn.is-open {
  background: var(--color-accent);
  color: #ffffff;
  transform: scale(1.05);
}

.lit-copy > span {
  font-size: 12.5px;
  color: var(--color-muted);
}

/* 展开的证据快照抽屉 */
.proof-drawer {
  padding: 12px 14px;
  border-radius: 13px;
  background: #f8fbff;
  border: 1px solid rgba(29, 78, 216, 0.24);
  display: flex;
  flex-direction: column;
  gap: 6px;
  animation: fadeCard 0.22s ease both;
}

.pd-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 8px;
  color: var(--color-accent);
  font-size: 13px;
}

.pd-head strong {
  color: var(--color-text);
}

.pd-src {
  margin-left: auto;
  font-size: 12px;
  color: var(--color-muted);
}

.pd-excerpt {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--color-body);
}

.v-bridge {
  display: grid;
  place-items: center;
}

.bridge-orb {
  width: 44px;
  height: 44px;
  border-radius: 50%;
  background: linear-gradient(135deg, #1d4ed8, #0ea5e9);
  color: #ffffff;
  display: grid;
  place-items: center;
  box-shadow: 0 8px 24px rgba(29, 78, 216, 0.32);
}

.v-points {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.v-points li {
  position: relative;
  padding-left: 20px;
  font-size: 14.5px;
  line-height: 1.58;
  color: var(--color-body);
}

.v-points li::before {
  content: '';
  position: absolute;
  left: 0;
  top: 0.56em;
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.old-pts li::before {
  background: #cbd5e1;
}

.new-pts li {
  color: var(--color-text);
  font-weight: 500;
}

.new-pts li::before {
  background: var(--color-accent);
}

/* ── 三大核心价值大卡 ── */
.pillars-row {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 20px;
}

.vp-card {
  position: relative;
  padding: 26px 24px 24px;
  border-radius: 20px;
  border: 1px solid var(--color-line);
  background: #ffffff;
  box-shadow: var(--shadow-card);
  display: flex;
  flex-direction: column;
  transition: transform 0.22s, box-shadow 0.22s, border-color 0.22s;
}

.vp-card:hover {
  transform: translateY(-4px);
  border-color: rgba(29, 78, 216, 0.3);
  box-shadow: var(--shadow-float);
}

.vp-icon {
  width: 44px;
  height: 44px;
  border-radius: 13px;
  display: grid;
  place-items: center;
  background: linear-gradient(135deg, rgba(29, 78, 216, 0.1), rgba(14, 165, 233, 0.12));
  color: var(--color-accent);
  margin-bottom: 16px;
}

.vp-title {
  margin: 0 0 9px;
  font-size: 19px;
  font-weight: 750;
  color: var(--color-text);
  letter-spacing: -0.02em;
}

.vp-desc {
  margin: 0 0 18px;
  font-size: 14.5px;
  line-height: 1.7;
  color: var(--color-body);
  flex: 1;
}

.vp-link {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  align-self: flex-start;
  padding: 0;
  border: none;
  background: transparent;
  color: var(--color-accent);
  font-family: inherit;
  font-size: 14px;
  font-weight: 650;
  cursor: pointer;
  transition: gap 0.16s, color 0.16s;
}

.vp-link:hover {
  color: var(--color-accent-hover);
  gap: 8px;
}

@keyframes gentlePulse {
  0%,
  100% {
    opacity: 0.45;
  }
  50% {
    opacity: 1;
  }
}

@media (max-width: 960px) {
  .versus-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .v-bridge {
    transform: rotate(90deg);
  }
  .pillars-row {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 720px) {
  .contrast-sec {
    padding: 72px 0;
  }
  .sec-wrap {
    padding: 0 20px;
  }
  .v-visual {
    flex-direction: column;
    align-items: stretch;
  }
  .lit-beam {
    flex: 0 0 3px;
    width: 100%;
  }
  .fog-arrow {
    text-align: center;
    transform: rotate(90deg);
  }
}

@media (prefers-reduced-motion: reduce) {
  .fog-q,
  .lit-beam::after,
  .versus-grid,
  .proof-drawer {
    animation: none;
  }
}
</style>
