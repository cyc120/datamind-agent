<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { gsap } from 'gsap'
import AppIcon from '../components/ui/AppIcon.vue'
import BrandMark from '../components/ui/BrandMark.vue'
import HeroCinema from '../components/landing/HeroCinema.vue'
import ContrastSection from '../components/landing/ContrastSection.vue'
import SmartEngineStage from '../components/landing/SmartEngineStage.vue'
import ScenarioGallery from '../components/landing/ScenarioGallery.vue'
import {
  CLOSING_PROMPTS,
  KEYNOTE_STATS,
  type CinemaAct,
} from '../components/landing/landingPitchData'

const router = useRouter()

function scrollTo(id: string): void {
  document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

function openHistory(): void {
  void router.push({ path: '/app', query: { panel: 'history' } })
}

function launchQuestion(question: string, mode: string): void {
  void router.push({ path: '/app', query: { q: question, mode } })
}

function onCinemaLaunch(act: CinemaAct): void {
  launchQuestion(act.question, act.mode)
}

/** 顶栏滚动态与阅读进度线 */
const isScrolled = ref(false)
const scrollProgress = ref(0)

/** 发布会数字区滚动递增显示值 */
const statValues = ref<number[]>(KEYNOTE_STATS.map((s) => s.target))
const statsEl = ref<HTMLElement | null>(null)
const heroEl = ref<HTMLElement | null>(null)

let rafId: number | null = null
let statsObserver: IntersectionObserver | null = null
let statsAnimated = false
let gsapCtx: gsap.Context | null = null

function updateScroll(): void {
  rafId = null
  const y = window.scrollY || 0
  isScrolled.value = y > 16
  const max = Math.max(1, document.documentElement.scrollHeight - window.innerHeight)
  scrollProgress.value = Math.min(100, Math.max(0, (y / max) * 100))
}

function onScroll(): void {
  if (rafId !== null) return
  rafId = window.requestAnimationFrame(updateScroll)
}

function animateStats(): void {
  if (statsAnimated) return
  statsAnimated = true
  KEYNOTE_STATS.forEach((stat, idx) => {
    if (stat.target === 0) {
      statValues.value[idx] = 0
      return
    }
    const proxy = { val: 0 }
    gsap.to(proxy, {
      val: stat.target,
      duration: 1.35,
      delay: idx * 0.1,
      ease: 'power3.out',
      onUpdate: () => {
        statValues.value[idx] = Math.round(proxy.val)
      },
    })
  })
}

function formatStat(val: number): string {
  return val.toLocaleString('en-US')
}

onMounted(() => {
  updateScroll()
  window.addEventListener('scroll', onScroll, { passive: true })

  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches
  if (reduced) return

  if (heroEl.value) {
    gsapCtx = gsap.context(() => {
      gsap.from('.hero-anim', {
        y: 24,
        opacity: 0,
        duration: 0.85,
        stagger: 0.1,
        ease: 'power3.out',
        clearProps: 'transform,opacity',
      })
    }, heroEl.value)
  }

  if (statsEl.value && typeof IntersectionObserver !== 'undefined') {
    statsObserver = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          animateStats()
          statsObserver?.disconnect()
          statsObserver = null
        }
      },
      { threshold: 0.25 },
    )
    statsObserver.observe(statsEl.value)
  }
})

onBeforeUnmount(() => {
  window.removeEventListener('scroll', onScroll)
  if (rafId !== null) window.cancelAnimationFrame(rafId)
  statsObserver?.disconnect()
  gsapCtx?.revert()
})
</script>

<template>
  <div class="landing">
    <!-- 极简悬浮毛玻璃导航 -->
    <header class="nav" :class="{ 'is-scrolled': isScrolled }">
      <div class="nav-inner">
        <div class="brand">
          <BrandMark :size="28" />
          <strong>DataMind Agent</strong>
        </div>

        <nav class="links" aria-label="页面导航">
          <a href="#top" @click.prevent="scrollTo('top')">动态演示</a>
          <a href="#value" @click.prevent="scrollTo('value')">核心价值</a>
          <a href="#engine" @click.prevent="scrollTo('engine')">智能引擎</a>
          <a href="#scenarios" @click.prevent="scrollTo('scenarios')">多模态场景</a>
          <a href="#proof" @click.prevent="scrollTo('proof')">产品实力</a>
        </nav>

        <div class="nav-actions">
          <button
            class="ghost-cta"
            type="button"
            data-testid="landing-history"
            @click="openHistory"
          >
            <AppIcon name="history" :size="15" />
            <span>会话历史</span>
          </button>
          <button class="cta" type="button" @click="router.push('/app')">
            立即体验
          </button>
        </div>
      </div>
      <div class="nav-progress" aria-hidden="true">
        <div class="nav-progress-fill" :style="{ width: `${scrollProgress}%` }" />
      </div>
    </header>

    <!-- Chapter 1 · 发布会级首屏 + 全自动三源融合动态剧场 -->
    <section id="top" ref="heroEl" class="hero">
      <!-- 动态漂浮环境极光 -->
      <div class="hero-orbs" aria-hidden="true">
        <span class="orb orb-1" />
        <span class="orb orb-2" />
        <span class="orb orb-3" />
      </div>

      <div class="hero-wrap">
        <div class="hero-center">
          <div class="hero-badge hero-anim">
            <span class="hb-dot" aria-hidden="true" />
            <span>新一代可解释企业级 AI 问数与问答引擎</span>
          </div>

          <h1 class="hero-title hero-anim">
            <span>让每一次 AI 回答</span>
            <span class="title-glow">都有据可查、一眼看懂</span>
          </h1>

          <p class="hero-sub hero-anim">
            打通业务数据库、企业制度文档与 CAD 工程图纸，告别黑箱盲猜，让团队真正敢把决策交给 AI。
          </p>

          <div class="hero-cta hero-anim">
            <button class="btn-primary" type="button" @click="router.push('/app')">
              <span>立即进入工作台</span>
              <AppIcon name="chevron-right" :size="16" />
            </button>
            <a class="btn-secondary" href="#engine" @click.prevent="scrollTo('engine')">
              <span>探索智能引擎</span>
            </a>
          </div>
        </div>

        <!-- 首屏大画幅全自动动态演示剧场 -->
        <div class="hero-stage-wrap hero-anim">
          <HeroCinema @launch="onCinemaLaunch" />
        </div>
      </div>
    </section>

    <!-- Chapter 2 · 黑箱 AI vs DataMind 直观价值对照 -->
    <ContrastSection />

    <!-- Chapter 3 · 深墨黑沉浸剧场：会自我体检的智能编排大脑 -->
    <SmartEngineStage />

    <!-- Chapter 4 · 三大动态场景展厅（多格式流 + CAD 激光 + 发光知识星图） -->
    <ScenarioGallery />

    <!-- Chapter 5 · 发布会级滚动数字秀 + 深蓝光晕收口邀请卡 -->
    <section id="proof" ref="statsEl" class="proof-sec">
      <div class="proof-wrap">
        <div class="proof-head">
          <span class="p-kicker">经得起严苛检验的工程底气</span>
          <h2 class="p-title">不止好看，更能稳稳撑起真实业务</h2>
        </div>

        <div class="stats-grid">
          <article v-for="(s, idx) in KEYNOTE_STATS" :key="s.label" class="stat-card">
            <div class="stat-num tabular-mono">
              <span>{{ formatStat(statValues[idx]) }}</span>
              <span class="stat-suffix">{{ s.suffix }}</span>
            </div>
            <h3 class="stat-label">{{ s.label }}</h3>
            <p class="stat-sub">{{ s.sub }}</p>
          </article>
        </div>

        <!-- 深蓝极光收口体验卡 -->
        <div class="closing-card">
          <div class="closing-glow" aria-hidden="true" />
          <div class="closing-inner">
            <BrandMark :size="44" />
            <h2 class="closing-title">准备好让企业数据开口说话了吗？</h2>
            <p class="closing-sub">
              点选下方任意业务场景，立刻进入真实工作台，亲眼见证答案与证据如何一步步点亮。
            </p>

            <div class="closing-prompts" aria-label="快捷业务体验场景">
              <button
                v-for="item in CLOSING_PROMPTS"
                :key="item.tag"
                type="button"
                class="cp-card"
                @click="launchQuestion(item.question, item.mode)"
              >
                <span class="cp-icon"><AppIcon :name="item.icon" :size="18" /></span>
                <div class="cp-copy">
                  <span class="cp-tag">{{ item.tag }}</span>
                  <strong>{{ item.title }}</strong>
                </div>
                <span class="cp-arrow" aria-hidden="true">
                  <AppIcon name="chevron-right" :size="16" />
                </span>
              </button>
            </div>

            <div class="closing-actions">
              <button class="btn-white" type="button" @click="router.push('/app')">
                <span>立即进入工作台</span>
                <AppIcon name="chevron-right" :size="16" />
              </button>
              <button
                class="btn-glass"
                type="button"
                @click="router.push({ path: '/app', query: { panel: 'wiki' } })"
              >
                <span>浏览知识图谱</span>
              </button>
            </div>
          </div>
        </div>
      </div>
    </section>

    <footer class="foot">
      <div class="foot-inner">
        <span>DataMind Agent · 可解释多模态企业问数与问答智能体</span>
        <span>演示环境数据仅供产品体验</span>
      </div>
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
  z-index: 60;
  background: rgba(255, 255, 255, 0.82);
  backdrop-filter: blur(18px);
  border-bottom: 1px solid rgba(15, 23, 42, 0.06);
  transition: background 0.2s, box-shadow 0.2s;
}

.nav.is-scrolled {
  background: rgba(255, 255, 255, 0.94);
  box-shadow: 0 8px 28px -12px rgba(15, 23, 42, 0.14);
}

.nav-inner {
  max-width: 1200px;
  margin: 0 auto;
  padding: 13px 36px;
  display: flex;
  align-items: center;
  gap: 24px;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.brand strong {
  font-size: 16.5px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--color-text);
  white-space: nowrap;
}

.links {
  display: flex;
  align-items: center;
  gap: 28px;
  margin-left: auto;
}

.links a {
  color: var(--color-body);
  text-decoration: none;
  font-size: 15px;
  font-weight: 500;
  transition: color 0.16s;
}

.links a:hover {
  color: var(--color-accent);
}

.nav-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.ghost-cta {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 14px;
  border-radius: 10px;
  border: 1px solid var(--color-line-strong);
  background: #ffffff;
  color: var(--color-body);
  font-family: inherit;
  font-size: 14px;
  font-weight: 500;
  white-space: nowrap;
  cursor: pointer;
  transition: border-color 0.16s, color 0.16s, background 0.16s;
}

.ghost-cta:hover {
  border-color: var(--color-accent);
  color: var(--color-accent);
  background: var(--color-accent-soft);
}

.cta {
  padding: 8px 18px;
  border-radius: 10px;
  border: none;
  background: var(--color-accent);
  color: #ffffff;
  font-family: inherit;
  font-size: 14px;
  font-weight: 600;
  white-space: nowrap;
  cursor: pointer;
  transition: background 0.16s, transform 0.16s;
}

.cta:hover {
  background: var(--color-accent-hover);
  transform: translateY(-1px);
}

.nav-progress {
  height: 2px;
  background: transparent;
}

.nav-progress-fill {
  height: 100%;
  background: linear-gradient(90deg, #1d4ed8 0%, #0ea5e9 100%);
}

/* ── Chapter 1 · 首屏 ── */
.hero {
  position: relative;
  padding: 92px 0 72px;
  overflow: hidden;
}

.hero-orbs {
  position: absolute;
  inset: 0;
  pointer-events: none;
  overflow: hidden;
}

.orb {
  position: absolute;
  border-radius: 50%;
  filter: blur(78px);
  opacity: 0.42;
}

.orb-1 {
  width: 520px;
  height: 520px;
  top: -160px;
  left: -80px;
  background: radial-gradient(circle, rgba(37, 99, 235, 0.34), transparent 70%);
  animation: orbDrift 14s ease-in-out infinite;
}

.orb-2 {
  width: 480px;
  height: 480px;
  top: -90px;
  right: -100px;
  background: radial-gradient(circle, rgba(6, 182, 212, 0.3), transparent 70%);
  animation: orbDrift 16s ease-in-out infinite reverse;
}

.orb-3 {
  width: 420px;
  height: 420px;
  top: 260px;
  left: 50%;
  transform: translateX(-50%);
  background: radial-gradient(circle, rgba(99, 102, 241, 0.16), transparent 70%);
}

@keyframes orbDrift {
  0%,
  100% {
    transform: translate(0, 0) scale(1);
  }
  50% {
    transform: translate(32px, 22px) scale(1.06);
  }
}

.hero-wrap {
  position: relative;
  max-width: 1160px;
  margin: 0 auto;
  padding: 0 36px;
}

.hero-center {
  text-align: center;
  max-width: 820px;
  margin: 0 auto 32px;
}

.hero-badge {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  padding: 6px 16px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.9);
  border: 1px solid rgba(29, 78, 216, 0.18);
  box-shadow: 0 6px 20px -6px rgba(29, 78, 216, 0.16);
  font-size: 14px;
  font-weight: 600;
  color: var(--color-accent);
  margin-bottom: 16px;
}

.hb-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--color-ok);
  box-shadow: 0 0 0 4px rgba(21, 128, 61, 0.18);
}

.hero-title {
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: clamp(2.65rem, 5.4vw, 4.5rem);
  font-weight: 850;
  line-height: 1.12;
  letter-spacing: -0.036em;
  color: var(--color-text);
}

.title-glow {
  background: linear-gradient(120deg, #1d4ed8 0%, #0284c7 52%, #0891b2 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}

.hero-sub {
  margin: 16px auto 0;
  max-width: 680px;
  font-size: clamp(1.05rem, 1.4vw, 1.18rem);
  line-height: 1.72;
  color: var(--color-body);
}

.hero-cta {
  margin-top: 24px;
  display: flex;
  justify-content: center;
  flex-wrap: wrap;
  gap: 14px;
}

.btn-primary {
  position: relative;
  overflow: hidden;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 14px 30px;
  border-radius: 13px;
  border: none;
  background: linear-gradient(135deg, #1d4ed8 0%, #2563eb 100%);
  color: #ffffff;
  font-family: inherit;
  font-size: 16px;
  font-weight: 700;
  cursor: pointer;
  box-shadow: 0 14px 32px -10px rgba(29, 78, 216, 0.52);
  transition: transform 0.18s, box-shadow 0.18s;
}

.btn-primary:hover {
  transform: translateY(-2px);
  box-shadow: 0 18px 36px -10px rgba(29, 78, 216, 0.62);
}

.btn-secondary {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 14px 28px;
  border-radius: 13px;
  border: 1px solid var(--color-line-strong);
  background: #ffffff;
  color: var(--color-text);
  text-decoration: none;
  font-family: inherit;
  font-size: 16px;
  font-weight: 600;
  box-shadow: var(--shadow-xs);
  transition: border-color 0.18s, color 0.18s, background 0.18s;
}

.btn-secondary:hover {
  border-color: var(--color-accent);
  color: var(--color-accent);
  background: var(--color-accent-soft);
}

.hero-stage-wrap {
  margin-top: 8px;
}

/* ── Chapter 5 · 发布会级数字秀与收口 ── */
.proof-sec {
  padding: 112px 0 96px;
  background: #ffffff;
}

.proof-wrap {
  max-width: 1200px;
  margin: 0 auto;
  padding: 0 36px;
}

.proof-head {
  text-align: center;
  max-width: 720px;
  margin: 0 auto 52px;
}

.p-kicker {
  display: inline-block;
  font-size: 14px;
  font-weight: 600;
  color: var(--color-accent);
  padding: 5px 14px;
  border-radius: 999px;
  background: var(--color-accent-soft);
  margin-bottom: 16px;
}

.p-title {
  margin: 0;
  font-size: clamp(2rem, 3.6vw, 3rem);
  font-weight: 800;
  line-height: 1.18;
  letter-spacing: -0.03em;
  color: var(--color-text);
}

.stats-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 20px;
  margin-bottom: 64px;
}

.stat-card {
  padding: 28px 24px;
  border-radius: 22px;
  border: 1px solid var(--color-line);
  background: linear-gradient(180deg, #ffffff 0%, #f8fafc 100%);
  box-shadow: var(--shadow-card);
  text-align: center;
  transition: transform 0.2s, box-shadow 0.2s, border-color 0.2s;
}

.stat-card:hover {
  transform: translateY(-4px);
  border-color: rgba(29, 78, 216, 0.28);
  box-shadow: var(--shadow-float);
}

.stat-num {
  font-size: clamp(2.2rem, 3.2vw, 2.9rem);
  font-weight: 850;
  letter-spacing: -0.03em;
  line-height: 1.15;
  background: linear-gradient(125deg, #0f172a 0%, #1d4ed8 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}

.stat-suffix {
  font-size: clamp(1.15rem, 1.5vw, 1.35rem);
  font-weight: 800;
}

.stat-label {
  margin: 12px 0 6px;
  font-size: 17px;
  font-weight: 700;
  color: var(--color-text);
}

.stat-sub {
  margin: 0;
  font-size: 14px;
  line-height: 1.6;
  color: var(--color-muted);
}

/* ── 深蓝极光收口体验卡 ── */
.closing-card {
  position: relative;
  border-radius: 28px;
  background: linear-gradient(145deg, #0b1530 0%, #132557 52%, #0d1d42 100%);
  color: #ffffff;
  overflow: hidden;
  box-shadow: 0 30px 76px -22px rgba(15, 23, 42, 0.42);
}

.closing-glow {
  position: absolute;
  inset: -20%;
  pointer-events: none;
  background:
    radial-gradient(circle at 18% 20%, rgba(56, 189, 248, 0.26), transparent 48%),
    radial-gradient(circle at 82% 80%, rgba(99, 102, 241, 0.26), transparent 48%);
}

.closing-inner {
  position: relative;
  padding: 60px 36px;
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
}

.closing-title {
  margin: 22px 0 12px;
  font-size: clamp(1.85rem, 3.2vw, 2.75rem);
  font-weight: 850;
  letter-spacing: -0.03em;
  color: #ffffff;
}

.closing-sub {
  margin: 0 0 32px;
  max-width: 660px;
  font-size: 16.5px;
  line-height: 1.7;
  color: #cbd5e1;
}

.closing-prompts {
  width: 100%;
  max-width: 920px;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 34px;
}

.cp-card {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 16px 18px;
  border-radius: 16px;
  border: 1px solid rgba(255, 255, 255, 0.16);
  background: rgba(255, 255, 255, 0.07);
  backdrop-filter: blur(8px);
  color: #ffffff;
  text-align: left;
  font-family: inherit;
  cursor: pointer;
  transition: background 0.18s, border-color 0.18s, transform 0.18s;
}

.cp-card:hover {
  background: rgba(255, 255, 255, 0.14);
  border-color: rgba(147, 197, 253, 0.55);
  transform: translateY(-2px);
}

.cp-icon {
  width: 38px;
  height: 38px;
  border-radius: 11px;
  background: rgba(59, 130, 246, 0.28);
  color: #93c5fd;
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.cp-copy {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
  flex: 1;
}

.cp-tag {
  font-size: 13px;
  color: #93c5fd;
  font-weight: 600;
}

.cp-copy strong {
  font-size: 15px;
  font-weight: 700;
  color: #ffffff;
}

.cp-arrow {
  color: #94a3b8;
  flex-shrink: 0;
}

.cp-card:hover .cp-arrow {
  color: #ffffff;
}

.closing-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 14px;
}

.btn-white {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 14px 30px;
  border-radius: 13px;
  border: none;
  background: #ffffff;
  color: #0f172a;
  font-family: inherit;
  font-size: 16px;
  font-weight: 700;
  cursor: pointer;
  box-shadow: 0 12px 30px rgba(0, 0, 0, 0.25);
  transition: transform 0.16s, background 0.16s;
}

.btn-white:hover {
  background: #eff6ff;
  transform: translateY(-2px);
}

.btn-glass {
  padding: 14px 26px;
  border-radius: 13px;
  border: 1px solid rgba(255, 255, 255, 0.28);
  background: rgba(255, 255, 255, 0.08);
  color: #ffffff;
  font-family: inherit;
  font-size: 16px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.16s, border-color 0.16s;
}

.btn-glass:hover {
  background: rgba(255, 255, 255, 0.16);
  border-color: rgba(255, 255, 255, 0.5);
}

/* ── 极简页脚 ── */
.foot {
  border-top: 1px solid var(--color-line);
  background: #ffffff;
}

.foot-inner {
  max-width: 1200px;
  margin: 0 auto;
  padding: 24px 36px;
  display: flex;
  flex-wrap: wrap;
  gap: 8px 24px;
  justify-content: space-between;
  color: var(--color-muted);
  font-size: 14px;
}

@media (max-width: 1024px) {
  .stats-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .closing-prompts {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 900px) {
  .nav-inner {
    padding: 10px 14px;
    gap: 10px;
  }
  .brand strong {
    font-size: 14.5px;
  }
  .links {
    display: none;
  }
  .nav-actions {
    margin-left: auto;
    gap: 6px;
  }
  .ghost-cta,
  .cta {
    padding: 6px 11px;
    font-size: 13px;
  }
  .hero {
    padding: 96px 0 56px;
  }
  .hero-wrap,
  .proof-wrap,
  .foot-inner {
    padding-left: 20px;
    padding-right: 20px;
  }
  .proof-sec {
    padding: 76px 0 64px;
  }
  .closing-inner {
    padding: 44px 20px;
  }
}

@media (max-width: 560px) {
  .stats-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (prefers-reduced-motion: reduce) {
  .orb-1,
  .orb-2 {
    animation: none;
  }
}
</style>
