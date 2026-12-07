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

const NAV_SECTIONS = [
  { id: 'top', label: '动态演示' },
  { id: 'value', label: '核心价值' },
  { id: 'engine', label: '智能引擎' },
  { id: 'scenarios', label: '多模态场景' },
  { id: 'proof', label: '产品实力' },
] as const

const activeSection = ref<string>('top')

function scrollTo(id: string): void {
  activeSection.value = id
  document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

function openHistory(): void {
  void router.push({ path: '/app', query: { panel: 'history' } })
}

function launchQuestion(question: string, mode: string): void {
  const q = question.trim()
  if (!q) {
    void router.push('/app')
    return
  }
  void router.push({ path: '/app', query: { q, mode } })
}

function onCinemaLaunch(act: CinemaAct): void {
  launchQuestion(act.question, act.mode)
}

/** 底部自由提问直达工作台 */
const quickQuestion = ref('')

function submitQuickQuestion(): void {
  launchQuestion(quickQuestion.value, 'auto')
}

/** 顶栏滚动态、阅读进度线与返回顶部按钮 */
const isScrolled = ref(false)
const showBackTop = ref(false)
const scrollProgress = ref(0)

/** 收口卡鼠标微光 */
const closingEl = ref<HTMLElement | null>(null)
const closingSpotX = ref(50)
const closingSpotY = ref(30)
const closingSpotOn = ref(false)

function onClosingPointerMove(event: PointerEvent): void {
  if (reducedMotion || event.pointerType !== 'mouse' || !closingEl.value) return
  const rect = closingEl.value.getBoundingClientRect()
  if (!rect.width || !rect.height) return
  closingSpotX.value = Math.round(((event.clientX - rect.left) / rect.width) * 100)
  closingSpotY.value = Math.round(((event.clientY - rect.top) / rect.height) * 100)
  closingSpotOn.value = true
}

/** 发布会数字区滚动递增显示值（无突兀回跳：仅在需要动画且尚未滚动进入时从 0 起算） */
const statValues = ref<number[]>(KEYNOTE_STATS.map((s) => s.target))
const statsEl = ref<HTMLElement | null>(null)
const heroEl = ref<HTMLElement | null>(null)

let rafId: number | null = null
let statsObserver: IntersectionObserver | null = null
let statsAnimated = false
let gsapCtx: gsap.Context | null = null
let reducedMotion = false

function updateScroll(): void {
  rafId = null
  const y = window.scrollY || 0
  isScrolled.value = y > 16
  showBackTop.value = y > 640
  const max = Math.max(1, document.documentElement.scrollHeight - window.innerHeight)
  scrollProgress.value = Math.min(100, Math.max(0, (y / max) * 100))

  // 精确同步顶栏滚动定位指示（以视口上方 35% 为当前阅读锚点）
  const anchorY = y + Math.min(260, window.innerHeight * 0.35)
  let current = 'top'
  for (const item of NAV_SECTIONS) {
    const el = document.getElementById(item.id)
    if (el && el.offsetTop <= anchorY) {
      current = item.id
    }
  }
  activeSection.value = current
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
      duration: 0.85,
      delay: idx * 0.06,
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

  reducedMotion = Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches)
  if (reducedMotion) return

  if (heroEl.value) {
    gsapCtx = gsap.context(() => {
      gsap.from('.hero-anim', {
        y: 20,
        opacity: 0,
        duration: 0.78,
        stagger: 0.08,
        ease: 'power3.out',
        clearProps: 'transform,opacity',
      })
    }, heroEl.value)
  }

  if (statsEl.value && typeof IntersectionObserver !== 'undefined') {
    const rect = statsEl.value.getBoundingClientRect()
    // 只有数字区还在首屏视口下方时才从 0 开始滚动递增，避免已在视口中突然清零闪烁
    if (rect.top > window.innerHeight * 0.9) {
      statValues.value = KEYNOTE_STATS.map(() => 0)
      statsObserver = new IntersectionObserver(
        (entries) => {
          if (entries.some((e) => e.isIntersecting)) {
            animateStats()
            statsObserver?.disconnect()
            statsObserver = null
          }
        },
        { threshold: 0.2 },
      )
      statsObserver.observe(statsEl.value)
    }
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
    <!-- 极简悬浮毛玻璃导航（带实时滚动高亮指示与进度细线） -->
    <header class="nav" :class="{ 'is-scrolled': isScrolled }">
      <div class="nav-inner">
        <a href="#top" class="brand" @click.prevent="scrollTo('top')">
          <BrandMark :size="28" />
          <strong>DataMind Agent</strong>
        </a>

        <nav class="links" aria-label="页面导航">
          <a
            v-for="item in NAV_SECTIONS"
            :key="item.id"
            :href="`#${item.id}`"
            :class="{ 'is-active': activeSection === item.id }"
            :aria-current="activeSection === item.id ? 'location' : undefined"
            @click.prevent="scrollTo(item.id)"
          >
            {{ item.label }}
          </a>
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

    <!-- Chapter 1 · 发布会级首屏 + 瑞士精密点阵背景 + 可交互三源融合剧场 -->
    <section id="top" ref="heroEl" class="hero">
      <div class="hero-grid-bg" aria-hidden="true" />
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

        <!-- 首屏大画幅可交互动态演示剧场 -->
        <div class="hero-stage-wrap hero-anim">
          <HeroCinema @launch="onCinemaLaunch" />
        </div>
      </div>
    </section>

    <!-- Chapter 2 · 黑箱 AI vs DataMind 可交互场景对照 -->
    <ContrastSection />

    <!-- Chapter 3 · 深墨黑沉浸剧场：可点击节点透视的智能自愈编排大脑 -->
    <SmartEngineStage />

    <!-- Chapter 4 · 三大可交互多模态场景展厅 -->
    <ScenarioGallery />

    <!-- Chapter 5 · 发布会级数字秀 + 自由提问与深蓝极光收口体验卡 -->
    <section id="proof" ref="statsEl" class="proof-sec">
      <div class="proof-wrap">
        <div class="proof-head">
          <span class="p-kicker">经得起严苛检验的工程底气</span>
          <h2 class="p-title">不止好看，更能稳稳撑起真实业务</h2>
        </div>

        <div class="stats-grid">
          <article v-for="(s, idx) in KEYNOTE_STATS" :key="s.label" class="stat-card">
            <span class="stat-ico" aria-hidden="true">
              <AppIcon :name="s.icon" :size="18" />
            </span>
            <div class="stat-num tabular-mono">
              <span>{{ formatStat(statValues[idx]) }}</span>
              <span class="stat-suffix">{{ s.suffix }}</span>
            </div>
            <h3 class="stat-label">{{ s.label }}</h3>
            <p class="stat-sub">{{ s.sub }}</p>
          </article>
        </div>

        <!-- 深蓝极光收口体验卡（带鼠标追踪微光与直接输入提问入口） -->
        <div
          ref="closingEl"
          class="closing-card"
          :style="{
            '--c-spot-x': `${closingSpotX}%`,
            '--c-spot-y': `${closingSpotY}%`,
            '--c-spot-on': closingSpotOn ? 1 : 0,
          }"
          @pointermove="onClosingPointerMove"
          @mouseleave="closingSpotOn = false"
        >
          <div class="closing-glow" aria-hidden="true" />
          <div class="closing-spot" aria-hidden="true" />
          <div class="closing-inner">
            <BrandMark :size="44" />
            <h2 class="closing-title">准备好让企业数据开口说话了吗？</h2>
            <p class="closing-sub">
              直接输入你的业务问题，或点选下方任意场景，立刻进入真实工作台见证答案与证据一步步点亮。
            </p>

            <!-- 自由提问直通车 -->
            <form class="quick-ask" @submit.prevent="submitQuickQuestion">
              <span class="qa-ico" aria-hidden="true">
                <AppIcon name="sparkles" :size="16" />
              </span>
              <input
                v-model="quickQuestion"
                type="text"
                class="qa-input"
                maxlength="200"
                placeholder="输入问题，例如：2024 年每个大区的销售额是多少？"
                aria-label="输入问题直达工作台"
              />
              <button type="submit" class="qa-submit">
                <span>开始问数</span>
                <AppIcon name="chevron-right" :size="15" />
              </button>
            </form>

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
        <div class="foot-brand">
          <BrandMark :size="22" />
          <span>DataMind Agent · 可解释多模态企业问数与问答智能体</span>
        </div>
        <div class="foot-links">
          <RouterLink to="/app">问数工作台</RouterLink>
          <RouterLink :to="{ path: '/app', query: { panel: 'wiki' } }">知识图谱</RouterLink>
          <RouterLink to="/files">文件中心</RouterLink>
          <RouterLink to="/governance">数据治理</RouterLink>
          <RouterLink to="/runs">运行记录</RouterLink>
        </div>
        <span class="foot-note">演示环境数据仅供产品体验</span>
      </div>
    </footer>

    <!-- 返回顶部悬浮按钮 -->
    <Transition name="fade-up">
      <button
        v-if="showBackTop"
        type="button"
        class="back-top"
        aria-label="返回页面顶部"
        title="返回顶部"
        @click="scrollTo('top')"
      >
        <AppIcon name="arrow-up" :size="16" />
      </button>
    </Transition>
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
  background: rgba(255, 255, 255, 0.84);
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
  padding: 12px 36px;
  display: flex;
  align-items: center;
  gap: 20px;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  text-decoration: none;
  color: inherit;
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
  gap: 6px;
  margin-left: auto;
}

.links a {
  color: var(--color-body);
  text-decoration: none;
  font-size: 14.5px;
  font-weight: 500;
  padding: 6px 12px;
  border-radius: 999px;
  transition: color 0.16s, background 0.16s;
}

.links a:hover {
  color: var(--color-accent);
  background: rgba(29, 78, 216, 0.06);
}

.links a.is-active {
  color: var(--color-accent);
  background: var(--color-accent-soft);
  font-weight: 600;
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
  padding: 82px 0 64px;
  overflow: hidden;
  scroll-margin-top: 68px;
}

.hero-grid-bg {
  position: absolute;
  inset: 0;
  pointer-events: none;
  background-image: radial-gradient(rgba(15, 23, 42, 0.085) 1px, transparent 1px);
  background-size: 24px 24px;
  mask-image: radial-gradient(ellipse 75% 65% at 50% 28%, black 30%, transparent 82%);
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
  filter: blur(82px);
  opacity: 0.42;
}

.orb-1 {
  width: 520px;
  height: 520px;
  top: -170px;
  left: -80px;
  background: radial-gradient(circle, rgba(37, 99, 235, 0.34), transparent 70%);
  animation: orbDrift 14s ease-in-out infinite;
}

.orb-2 {
  width: 480px;
  height: 480px;
  top: -100px;
  right: -100px;
  background: radial-gradient(circle, rgba(6, 182, 212, 0.3), transparent 70%);
  animation: orbDrift 16s ease-in-out infinite reverse;
}

.orb-3 {
  width: 420px;
  height: 420px;
  top: 240px;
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
    transform: translate(30px, 20px) scale(1.06);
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
  margin: 0 auto 24px;
}

.hero-badge {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  padding: 6px 16px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.94);
  border: 1px solid rgba(29, 78, 216, 0.2);
  box-shadow: 0 6px 20px -6px rgba(29, 78, 216, 0.16);
  font-size: 13.5px;
  font-weight: 600;
  color: var(--color-accent);
  margin-bottom: 14px;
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
  gap: 2px;
  font-size: clamp(2.45rem, 4.9vw, 4.15rem);
  font-weight: 850;
  line-height: 1.12;
  letter-spacing: -0.036em;
  color: var(--color-text);
  text-wrap: balance;
}

.title-glow {
  background: linear-gradient(120deg, #1d4ed8 0%, #0284c7 52%, #0891b2 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}

.hero-sub {
  margin: 13px auto 0;
  max-width: 720px;
  font-size: clamp(1rem, 1.3vw, 1.13rem);
  line-height: 1.7;
  color: var(--color-body);
  text-wrap: balance;
}

.hero-cta {
  margin-top: 20px;
  display: flex;
  justify-content: center;
  flex-wrap: wrap;
  gap: 12px;
}

.btn-primary {
  position: relative;
  overflow: hidden;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 13px 28px;
  border-radius: 13px;
  border: none;
  background: linear-gradient(135deg, #1d4ed8 0%, #2563eb 100%);
  color: #ffffff;
  font-family: inherit;
  font-size: 15.5px;
  font-weight: 700;
  cursor: pointer;
  box-shadow: 0 14px 32px -10px rgba(29, 78, 216, 0.52);
  transition: transform 0.18s, box-shadow 0.18s;
}

.btn-primary:hover {
  transform: translateY(-2px);
  box-shadow: 0 18px 36px -10px rgba(29, 78, 216, 0.64);
}

.btn-secondary {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 13px 26px;
  border-radius: 13px;
  border: 1px solid var(--color-line-strong);
  background: #ffffff;
  color: var(--color-text);
  text-decoration: none;
  font-family: inherit;
  font-size: 15.5px;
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
  margin-top: 4px;
}

/* ── Chapter 5 · 发布会级数字秀与收口 ── */
.proof-sec {
  padding: 108px 0 92px;
  background: #ffffff;
  scroll-margin-top: 68px;
}

.proof-wrap {
  max-width: 1200px;
  margin: 0 auto;
  padding: 0 36px;
}

.proof-head {
  text-align: center;
  max-width: 720px;
  margin: 0 auto 48px;
}

.p-kicker {
  display: inline-block;
  font-size: 14px;
  font-weight: 600;
  color: var(--color-accent);
  padding: 5px 14px;
  border-radius: 999px;
  background: var(--color-accent-soft);
  margin-bottom: 14px;
}

.p-title {
  margin: 0;
  font-size: clamp(2rem, 3.5vw, 2.95rem);
  font-weight: 800;
  line-height: 1.18;
  letter-spacing: -0.03em;
  color: var(--color-text);
  text-wrap: balance;
}

.stats-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 20px;
  margin-bottom: 60px;
}

.stat-card {
  padding: 26px 22px;
  border-radius: 22px;
  border: 1px solid var(--color-line);
  background: linear-gradient(180deg, #ffffff 0%, #f8fafc 100%);
  box-shadow: var(--shadow-card);
  text-align: center;
  display: flex;
  flex-direction: column;
  align-items: center;
  transition: transform 0.2s, box-shadow 0.2s, border-color 0.2s;
}

.stat-card:hover {
  transform: translateY(-4px);
  border-color: rgba(29, 78, 216, 0.3);
  box-shadow: var(--shadow-float);
}

.stat-ico {
  width: 38px;
  height: 38px;
  border-radius: 11px;
  background: var(--color-accent-soft);
  color: var(--color-accent);
  display: grid;
  place-items: center;
  margin-bottom: 14px;
}

.stat-num {
  font-size: clamp(2.1rem, 3vw, 2.8rem);
  font-weight: 850;
  letter-spacing: -0.03em;
  line-height: 1.15;
  background: linear-gradient(125deg, #0f172a 0%, #1d4ed8 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}

.stat-suffix {
  font-size: clamp(1.1rem, 1.45vw, 1.3rem);
  font-weight: 800;
}

.stat-label {
  margin: 10px 0 6px;
  font-size: 16.5px;
  font-weight: 700;
  color: var(--color-text);
}

.stat-sub {
  margin: 0;
  font-size: 13.5px;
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

.closing-spot {
  position: absolute;
  inset: 0;
  pointer-events: none;
  opacity: var(--c-spot-on, 0);
  transition: opacity 0.3s ease;
  background: radial-gradient(
    420px circle at var(--c-spot-x, 50%) var(--c-spot-y, 30%),
    rgba(147, 197, 253, 0.14),
    transparent 65%
  );
}

.closing-inner {
  position: relative;
  padding: 56px 36px;
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
}

.closing-title {
  margin: 20px 0 10px;
  font-size: clamp(1.85rem, 3.2vw, 2.7rem);
  font-weight: 850;
  letter-spacing: -0.03em;
  color: #ffffff;
  text-wrap: balance;
}

.closing-sub {
  margin: 0 0 26px;
  max-width: 660px;
  font-size: 16px;
  line-height: 1.7;
  color: #cbd5e1;
  text-wrap: balance;
}

/* 自由提问直通车 */
.quick-ask {
  width: 100%;
  max-width: 720px;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 7px 7px 7px 16px;
  border-radius: 16px;
  background: rgba(255, 255, 255, 0.1);
  border: 1px solid rgba(147, 197, 253, 0.34);
  backdrop-filter: blur(10px);
  margin-bottom: 20px;
  transition: border-color 0.18s, background 0.18s;
}

.quick-ask:focus-within {
  border-color: rgba(147, 197, 253, 0.78);
  background: rgba(255, 255, 255, 0.14);
}

.qa-ico {
  color: #93c5fd;
  display: inline-flex;
  flex-shrink: 0;
}

.qa-input {
  flex: 1;
  min-width: 0;
  border: none;
  background: transparent;
  color: #ffffff;
  font-family: inherit;
  font-size: 14.5px;
  outline: none;
}

.qa-input::placeholder {
  color: #cbd5e1;
  opacity: 0.78;
}

.qa-submit {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 10px 18px;
  border-radius: 11px;
  border: none;
  background: #ffffff;
  color: #0f172a;
  font-family: inherit;
  font-size: 14px;
  font-weight: 700;
  white-space: nowrap;
  cursor: pointer;
  transition: background 0.16s, transform 0.16s;
}

.qa-submit:hover {
  background: #eff6ff;
  transform: translateY(-1px);
}

.closing-prompts {
  width: 100%;
  max-width: 920px;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 30px;
}

.cp-card {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 15px 17px;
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
  font-size: 12.5px;
  color: #93c5fd;
  font-weight: 600;
}

.cp-copy strong {
  font-size: 14.5px;
  font-weight: 700;
  color: #ffffff;
}

.cp-arrow {
  color: #94a3b8;
  flex-shrink: 0;
  transition: color 0.16s, transform 0.16s;
}

.cp-card:hover .cp-arrow {
  color: #ffffff;
  transform: translateX(2px);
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
  padding: 13px 28px;
  border-radius: 13px;
  border: none;
  background: #ffffff;
  color: #0f172a;
  font-family: inherit;
  font-size: 15.5px;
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
  padding: 13px 25px;
  border-radius: 13px;
  border: 1px solid rgba(255, 255, 255, 0.28);
  background: rgba(255, 255, 255, 0.08);
  color: #ffffff;
  font-family: inherit;
  font-size: 15.5px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.16s, border-color 0.16s;
}

.btn-glass:hover {
  background: rgba(255, 255, 255, 0.16);
  border-color: rgba(255, 255, 255, 0.5);
}

/* ── 产品级页脚 ── */
.foot {
  border-top: 1px solid var(--color-line);
  background: var(--color-surface-subtle);
}

.foot-inner {
  max-width: 1200px;
  margin: 0 auto;
  padding: 26px 36px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px 28px;
  justify-content: space-between;
  color: var(--color-muted);
  font-size: 13.5px;
}

.foot-brand {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  color: var(--color-body);
  font-weight: 500;
}

.foot-links {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 16px;
}

.foot-links a {
  color: var(--color-body);
  text-decoration: none;
  font-weight: 500;
  transition: color 0.15s;
}

.foot-links a:hover {
  color: var(--color-accent);
}

.foot-note {
  color: var(--color-muted);
}

/* ── 返回顶部悬浮按钮 ── */
.back-top {
  position: fixed;
  right: 24px;
  bottom: 24px;
  z-index: 55;
  width: 42px;
  height: 42px;
  border-radius: 12px;
  border: 1px solid var(--color-line-strong);
  background: rgba(255, 255, 255, 0.94);
  backdrop-filter: blur(12px);
  color: var(--color-text);
  box-shadow: var(--shadow-float);
  display: grid;
  place-items: center;
  cursor: pointer;
  transition: transform 0.18s, border-color 0.18s, color 0.18s;
}

.back-top:hover {
  transform: translateY(-2px);
  border-color: var(--color-accent);
  color: var(--color-accent);
}

.fade-up-enter-active,
.fade-up-leave-active {
  transition: opacity 0.2s ease, transform 0.2s ease;
}
.fade-up-enter-from,
.fade-up-leave-to {
  opacity: 0;
  transform: translateY(8px);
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
    padding: 86px 0 52px;
  }
  .hero-wrap,
  .proof-wrap,
  .foot-inner {
    padding-left: 20px;
    padding-right: 20px;
  }
  .proof-sec {
    padding: 72px 0 60px;
  }
  .closing-inner {
    padding: 40px 20px;
  }
  .quick-ask {
    flex-direction: column;
    align-items: stretch;
    padding: 10px 12px;
  }
  .qa-input {
    padding: 4px 2px;
    font-size: 13.5px;
  }
  .qa-ico {
    display: none;
  }
  .qa-submit {
    justify-content: center;
  }
  .foot-inner {
    flex-direction: column;
    align-items: flex-start;
    gap: 12px;
    padding-bottom: 72px;
  }
  .back-top {
    right: 16px;
    bottom: 16px;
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
  .closing-spot {
    display: none;
  }
}
</style>
