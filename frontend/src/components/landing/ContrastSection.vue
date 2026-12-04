<script setup lang="ts">
import AppIcon from '../ui/AppIcon.vue'
import { VALUE_PILLARS } from './landingPitchData'
</script>

<template>
  <section id="value" class="contrast-sec">
    <div class="sec-wrap">
      <div class="sec-head">
        <span class="kicker">为什么企业敢把决策交给 DataMind</span>
        <h2 class="heading">
          告别“黑箱盲猜”，让每一句回答<span class="hl">清晰可见</span>
        </h2>
      </div>

      <!-- 直观对比舞台 -->
      <div class="versus-grid">
        <!-- 左：普通黑箱 AI -->
        <div class="v-card v-old">
          <div class="v-top">
            <span class="v-badge old">普通大模型问答</span>
            <span class="v-mood">看不见过程，不敢直接用</span>
          </div>

          <div class="v-visual old-vis" aria-hidden="true">
            <div class="fog-box">
              <div class="fog-bar b1" />
              <div class="fog-bar b2" />
              <span class="fog-q">?</span>
            </div>
            <div class="fog-arrow">→</div>
            <div class="fog-ans">
              <span class="fog-bubble">“根据推测，大约应该是……”</span>
            </div>
          </div>

          <ul class="v-points old-pts">
            <li>数字怎么算的，无从核对</li>
            <li>制度条款常靠“猜”，甚至凭空编造</li>
            <li>两边数据打架时，悄悄替你瞎选一边</li>
          </ul>
        </div>

        <!-- 中间过渡光箭 -->
        <div class="v-bridge" aria-hidden="true">
          <span class="bridge-orb">
            <AppIcon name="chevron-right" :size="20" />
          </span>
        </div>

        <!-- 右：DataMind Agent -->
        <div class="v-card v-new">
          <div class="v-top">
            <span class="v-badge new">DataMind Agent</span>
            <span class="v-mood ok">每条结论，都有据可查</span>
          </div>

          <div class="v-visual new-vis" aria-hidden="true">
            <div class="lit-sources">
              <span class="ls-pill">业务库</span>
              <span class="ls-pill">原文档</span>
              <span class="ls-pill">工程图</span>
            </div>
            <div class="lit-beam" />
            <div class="lit-ans">
              <span class="lit-check"><AppIcon name="check" :size="15" /></span>
              <div class="lit-copy">
                <strong>答案 + 完整证据链</strong>
                <span>点角标直达原页与数据行</span>
              </div>
            </div>
          </div>

          <ul class="v-points new-pts">
            <li>直连只读业务库，口径透明、结果可复现</li>
            <li>引用精准锁到原页区域，没依据直接拒答</li>
            <li>遇到跨源冲突原值并陈，把决定权留给专家</li>
          </ul>
        </div>
      </div>

      <!-- 三大核心价值大卡 -->
      <div class="pillars-row">
        <article v-for="p in VALUE_PILLARS" :key="p.title" class="vp-card">
          <span class="vp-icon"><AppIcon :name="p.icon" :size="20" /></span>
          <h3 class="vp-title">{{ p.title }}</h3>
          <p class="vp-desc">{{ p.desc }}</p>
        </article>
      </div>
    </div>
  </section>
</template>

<style scoped>
.contrast-sec {
  padding: 108px 0;
  background: var(--color-void);
}

.sec-wrap {
  max-width: 1200px;
  margin: 0 auto;
  padding: 0 36px;
}

.sec-head {
  text-align: center;
  max-width: 880px;
  margin: 0 auto 52px;
}

.kicker {
  display: inline-block;
  font-size: 14px;
  font-weight: 600;
  color: var(--color-accent);
  padding: 5px 14px;
  border-radius: 999px;
  background: var(--color-accent-soft);
  margin-bottom: 16px;
}

.heading {
  margin: 0;
  font-size: clamp(2rem, 3.6vw, 3rem);
  font-weight: 800;
  line-height: 1.18;
  letter-spacing: -0.03em;
  color: var(--color-text);
}

.hl {
  white-space: nowrap;
  background: linear-gradient(120deg, #1d4ed8 0%, #0284c7 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}

/* ── 黑箱 vs 透明双卡 ── */
.versus-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 48px minmax(0, 1fr);
  gap: 16px;
  align-items: center;
  margin-bottom: 32px;
}

.v-card {
  padding: 28px;
  border-radius: 22px;
  display: flex;
  flex-direction: column;
  gap: 22px;
  height: 100%;
}

.v-old {
  background: #f8fafc;
  border: 1px solid var(--color-line);
}

.v-new {
  background:
    radial-gradient(circle at 92% 8%, rgba(29, 78, 216, 0.08), transparent 55%),
    #ffffff;
  border: 1.5px solid rgba(29, 78, 216, 0.28);
  box-shadow: 0 20px 50px -22px rgba(29, 78, 216, 0.2);
}

.v-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.v-badge {
  font-size: 14px;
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
  font-size: 14px;
  color: var(--color-muted);
  font-weight: 500;
}

.v-mood.ok {
  color: var(--color-accent);
  font-weight: 600;
}

/* 视觉图块 */
.v-visual {
  padding: 20px 18px;
  border-radius: 16px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-height: 108px;
}

.old-vis {
  background: #f1f5f9;
  border: 1px dashed rgba(100, 116, 139, 0.28);
}

.fog-box {
  position: relative;
  width: 96px;
  height: 62px;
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
  top: 14px;
  left: 14px;
}

.fog-bar.b2 {
  width: 42%;
  bottom: 14px;
  right: 14px;
}

.fog-q {
  font-size: 26px;
  font-weight: 800;
  color: #94a3b8;
  animation: gentlePulse 2.4s ease-in-out infinite;
}

.fog-arrow {
  font-size: 20px;
  color: #94a3b8;
}

.fog-ans {
  flex: 1;
  min-width: 0;
}

.fog-bubble {
  display: inline-block;
  padding: 10px 14px;
  border-radius: 12px;
  background: #ffffff;
  border: 1px solid rgba(100, 116, 139, 0.2);
  color: #64748b;
  font-size: 14px;
  font-style: italic;
}

.new-vis {
  background: linear-gradient(135deg, rgba(29, 78, 216, 0.05), rgba(6, 182, 212, 0.06));
  border: 1px solid rgba(29, 78, 216, 0.16);
}

.lit-sources {
  display: flex;
  flex-direction: column;
  gap: 6px;
  flex-shrink: 0;
}

.ls-pill {
  padding: 3px 10px;
  border-radius: 7px;
  background: #ffffff;
  border: 1px solid rgba(29, 78, 216, 0.2);
  font-size: 13px;
  font-weight: 600;
  color: var(--color-accent);
  text-align: center;
}

.lit-beam {
  flex: 0 0 36px;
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
  align-items: center;
  gap: 11px;
  padding: 12px 14px;
  border-radius: 13px;
  background: #ffffff;
  border: 1px solid rgba(29, 78, 216, 0.24);
  box-shadow: var(--shadow-xs);
}

.lit-check {
  width: 32px;
  height: 32px;
  border-radius: 9px;
  background: var(--color-ok-soft);
  color: var(--color-ok);
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.lit-copy {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.lit-copy strong {
  font-size: 14.5px;
  color: var(--color-text);
}

.lit-copy span {
  font-size: 13px;
  color: var(--color-muted);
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
  gap: 11px;
}

.v-points li {
  position: relative;
  padding-left: 20px;
  font-size: 15px;
  line-height: 1.55;
  color: var(--color-body);
}

.v-points li::before {
  content: '';
  position: absolute;
  left: 0;
  top: 0.55em;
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
  padding: 28px 26px;
  border-radius: 20px;
  border: 1px solid var(--color-line);
  background: #ffffff;
  box-shadow: var(--shadow-card);
  transition: transform 0.2s, box-shadow 0.2s, border-color 0.2s;
}

.vp-card:hover {
  transform: translateY(-4px);
  border-color: rgba(29, 78, 216, 0.28);
  box-shadow: var(--shadow-float);
}

.vp-icon {
  width: 44px;
  height: 44px;
  border-radius: 13px;
  display: grid;
  place-items: center;
  background: var(--color-accent-soft);
  color: var(--color-accent);
  margin-bottom: 18px;
}

.vp-title {
  margin: 0 0 10px;
  font-size: 20px;
  font-weight: 750;
  color: var(--color-text);
  letter-spacing: -0.02em;
}

.vp-desc {
  margin: 0;
  font-size: 15px;
  line-height: 1.7;
  color: var(--color-body);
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
  .lit-beam::after {
    animation: none;
  }
}
</style>
