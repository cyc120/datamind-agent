<script setup lang="ts">
/**
 * 数据治理：把侧栏原先那 4 条（字段复核 / 来源权威规则 / 图纸与实体 / 尺寸核验）
 * 收成 1 个入口，页内用分栏切换。
 *
 * WHY 合并：这四屏本来就是同一件事的四个环节（抽取保真 → 来源裁决 → 图纸关联 → 尺寸比对），
 * 在侧栏各占一行只让导航变长，没有多给任何信息。合并后侧栏只剩 1 条「数据治理」，
 * 四个板块在这里用标签页切换 —— 每屏原来的能力一条都不少。
 *
 * 三条实现约定（都属于「不撒谎」的一部分）：
 *
 *   (a) **不重写四个板块**。这里只提供外壳与切换，四个板块仍然是 FieldsPage /
 *       AuthorityPage / CadPage / DimensionsPage 自己 —— 标题、说明、刷新按钮、诚实声明
 *       都留在它们自己手里（这也意味着本页不需要、也不应该重复它们的内容）。
 *       代价是：子页面自己也渲染一份外壳（`100vh` 两栏 + 一个 SideNav）。所以这里用
 *       `:deep()` 让位：隐藏子页面的侧栏（同一份会话状态、同一个模块级单例，渲染两次
 *       只会让侧栏出现两条）、把它的高度交还给 flex。**子页面文件一个字都不改**。
 *
 *   (b) 地址栏如实反映当前板块（`?tab=fields|authority|cad|dimensions`）：刷新、收藏、
 *       分享链接都会停在同一个分栏。缺失或非法的 tab 回落到「字段复核」，并且**把地址栏
 *       改写成实际显示的那个分栏** —— 显示的是 A、地址栏写着 B，就是界面在撒谎。
 *
 *   (c) 旧的 4 条路由（/fields、/authority、/cad、/dimensions）原样保留：它们是深链，
 *       可能被书签、docs/ 或测试引用。合并入口不该以让旧链接失效为代价（见 router/index.ts）。
 */
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import type { Component } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import SideNav from '../components/SideNav.vue'
import AppIcon from '../components/ui/AppIcon.vue'
import type { AppIconName } from '../components/ui/appIcons'
import FieldsPage from './FieldsPage.vue'
import AuthorityPage from './AuthorityPage.vue'
import CadPage from './CadPage.vue'
import DimensionsPage from './DimensionsPage.vue'
import ImpactPage from './ImpactPage.vue'

interface GovTab {
  /** 同时是 `?tab=` 的取值：沿用旧路由的名字，深链含义不变 */
  key: string
  step: string
  label: string
  icon: AppIconName
  /** 只作分栏上的副标题；板块自己的完整说明仍由子页面渲染 */
  note: string
  component: Component
}

/**
 * 四个板块。`key` 与旧路由同名（/fields → ?tab=fields），
 * `component` 必须指向现有页面组件本身 —— 这里不是复制品，就是那一屏。
 */
const TABS: GovTab[] = [
  { key: 'fields', step: '01', label: '字段复核', icon: 'doc', note: '抽取保真与逐条核对', component: FieldsPage },
  { key: 'authority', step: '02', label: '来源权威规则', icon: 'shield', note: '数值冲突的显式裁决', component: AuthorityPage },
  { key: 'cad', step: '03', label: '图纸与实体', icon: 'locate', note: '图纸版本与关联复核', component: CadPage },
  { key: 'dimensions', step: '04', label: '尺寸核验', icon: 'sql', note: '测量绑定与批准比对', component: DimensionsPage },
  { key: 'impact', step: '05', label: '影响雷达', icon: 'alert', note: '变更爆炸半径与反事实重放', component: ImpactPage },
]

const TAB_KEYS = TABS.map((tab) => tab.key)
/** 默认分栏：进 `/governance` 不带 tab 时显示这一屏（第一个板块） */
const DEFAULT_TAB = TABS[0].key

const route = useRoute()
const router = useRouter()

/** `?tab=` 只接受已知的四个值；数组（`?tab=a&tab=b`）取第一个，其余一律回落默认值。 */
function normalizeTab(value: unknown): string {
  const raw = Array.isArray(value) ? value[0] : value
  return typeof raw === 'string' && TAB_KEYS.includes(raw) ? raw : DEFAULT_TAB
}

const activeTab = ref(normalizeTab(route.query.tab))
const active = computed<GovTab>(() => TABS.find((tab) => tab.key === activeTab.value) ?? TABS[0])

const tabsEl = ref<HTMLElement | null>(null)

/**
 * 切换分栏。先改本地状态（点击立刻有反馈，不必等一次路由往返），再把地址栏同步过去。
 * 用 push 而不是 replace：浏览器后退键能退回上一个分栏，符合「分栏也是位置」的直觉。
 */
function selectTab(key: string): void {
  if (!TAB_KEYS.includes(key) || key === activeTab.value) return
  activeTab.value = key
  void router.push({ path: '/governance', query: { tab: key } })
}

function focusTabAt(index: number): void {
  void nextTick(() => {
    const buttons = tabsEl.value?.querySelectorAll<HTMLButtonElement>('[data-testid="gov-tab"]')
    buttons?.[index]?.focus()
  })
}

/** ARIA tabs 的键盘约定：←/→ 循环、Home/End 跳首尾，焦点跟着选中项走（roving tabindex）。 */
function onTabKeydown(event: KeyboardEvent, index: number): void {
  const last = TABS.length - 1
  let target: number | null = null
  if (event.key === 'ArrowRight') target = index === last ? 0 : index + 1
  else if (event.key === 'ArrowLeft') target = index === 0 ? last : index - 1
  else if (event.key === 'Home') target = 0
  else if (event.key === 'End') target = last
  if (target === null) return
  event.preventDefault()
  selectTab(TABS[target].key)
  focusTabAt(target)
}

/** 外部改动地址栏（手输、前进/后退、别的页面跳进来）时，分栏跟着走。 */
watch(
  () => route.query.tab,
  (value) => {
    activeTab.value = normalizeTab(value)
  },
)

onMounted(() => {
  // 首屏就把地址栏对齐到实际显示的分栏：`/governance` 会变成 `/governance?tab=fields`。
  if (route.query.tab !== activeTab.value) {
    void router.replace({ path: '/governance', query: { tab: activeTab.value } })
  }
})

function backToChat(): void {
  void router.push('/app')
}
</script>

<template>
  <div class="gov-shell">
    <SideNav @new-chat="backToChat" />

    <div class="gov-center">
      <!-- 页面上方只给一句总说明：每个板块的标题与完整说明由子页面自己提供（见文件头 (a)） -->
      <header class="gov-topbar">
        <div class="gov-tb-left">
          <h1 class="gov-title">数据治理</h1>
          <p class="gov-sub">
            五个环节：<b>抽取保真</b> → <b>来源裁决</b> → <b>图纸关联</b> → <b>尺寸比对</b> → <b>影响雷达</b>，用下面的分栏切换。
          </p>
        </div>
        <!-- 外壳怎么实现、旧入口还在不在，属于**规则**而不是当前状态：收成按钮 + 浮层，
             不占布局高度，四个环节这条主信息常驻。 -->
        <details class="gov-help">
          <summary>治理入口说明</summary>
          <ul class="gov-note" data-testid="gov-note">
            <li>每个板块的标题、说明与刷新按钮由它自己的页面提供，这里只负责切换。</li>
            <li class="is-tech">
              旧入口继续可用：<code>#/fields</code>、<code>#/authority</code>、<code>#/cad</code>、<code>#/dimensions</code>、<code>#/impact</code>
            </li>
          </ul>
        </details>
      </header>

      <!-- 页面级四步治理管线导航：编号 + 线描图标 + 环节名 + 角色说明，当前板块由 ?tab= 决定 -->
      <nav ref="tabsEl" class="gov-tabs" role="tablist" aria-label="数据治理板块">
        <button
          v-for="(tab, index) in TABS"
          :id="`gov-tab-${tab.key}`"
          :key="tab.key"
          class="gov-tab"
          :class="{ 'is-active': tab.key === activeTab }"
          type="button"
          role="tab"
          data-testid="gov-tab"
          :data-tab="tab.key"
          :title="tab.note"
          :aria-selected="tab.key === activeTab"
          :aria-controls="`gov-panel-${tab.key}`"
          :tabindex="tab.key === activeTab ? 0 : -1"
          @click="selectTab(tab.key)"
          @keydown="onTabKeydown($event, index)"
        >
          <span class="gov-tab-step tabular-mono" aria-hidden="true">{{ tab.step }}</span>
          <span class="gov-tab-ico" aria-hidden="true"><AppIcon :name="tab.icon" :size="15" /></span>
          <span class="gov-tab-body">
            <span class="gov-tab-label">{{ tab.label }}</span>
            <span class="gov-tab-note">{{ tab.note }}</span>
          </span>
        </button>
      </nav>

      <!-- 面板：里面就是那一屏页面组件本身（KeepAlive：来回切分栏不重新拉一遍数据，
           每屏顶栏都有自己的「刷新」，要新数据随时刷） -->
      <div
        :id="`gov-panel-${activeTab}`"
        class="gov-panel"
        role="tabpanel"
        :aria-labelledby="`gov-tab-${activeTab}`"
        :data-testid="`gov-panel-${activeTab}`"
      >
        <KeepAlive>
          <component :is="active.component" embedded />
        </KeepAlive>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 类名统一 gov- 前缀。WHY：Tailwind v4 的 @layer utilities 会生成同名工具类，
   撞上就会出现「只声明了部分属性、其余被工具类接管」的怪象 —— 本仓库已经出过两次
   （.collapse → visibility:collapse、.result-caption/table-caption）。gov- 前缀不落在
   任何工具类的名字空间里，构建产物里也没有同名规则。 */
.gov-shell {
  display: flex;
  height: 100vh;
  width: 100vw;
  overflow: hidden;
  background: var(--color-void);
}
.gov-center {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  height: 100%;
}

/* 标准顶栏：与其它工作台页同一套（56px、左右 28px、深色 16px 标题 + muted 说明）。 */
.gov-topbar {
  position: relative;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 16px;
  min-height: var(--topbar-h);
  padding: 0 var(--page-pad-x);
  background: rgba(255, 255, 255, 0.94);
  border-bottom: 1px solid var(--color-line);
}
.gov-tb-left {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  min-width: 0;
  flex: 1;
}
.gov-title {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  color: var(--color-text);
  letter-spacing: 0.01em;
}
.gov-sub {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.5;
  color: var(--color-muted);
}
.gov-sub b {
  font-weight: 600;
  color: var(--color-text);
}
/* 折叠说明：小号描边按钮，展开后向下浮出，不占布局高度。 */
.gov-help {
  position: relative;
  flex-shrink: 0;
}
.gov-help > summary {
  padding: 6px 12px;
  border: 1px solid var(--color-line);
  border-radius: 8px;
  background: var(--color-panel);
  font-size: 13.5px;
  font-weight: 500;
  color: var(--color-muted);
  cursor: pointer;
  list-style: none;
  white-space: nowrap;
}
.gov-help > summary::-webkit-details-marker {
  display: none;
}
.gov-help > summary::before {
  content: '▸ ';
  font-size: 13.5px;
}
.gov-help[open] > summary::before {
  content: '▾ ';
}
.gov-help > summary:focus-visible {
  outline: 2px solid var(--color-ring);
  outline-offset: 1px;
}
.gov-help[open] .gov-note {
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  z-index: 20;
  width: min(560px, calc(100vw - 48px));
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-panel);
  box-shadow: 0 10px 30px rgba(15, 23, 42, 0.12);
}
/* 说明按条列出：每行一条、前面一个中性灰点（原来是蓝点，和操作色抢注意力）。 */
.gov-note {
  margin: 0;
  padding: 10px 14px 12px 26px;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 5px;
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--color-body);
}
.gov-note > li {
  position: relative;
  padding-left: 0;
}
.gov-note > li::before {
  content: '';
  position: absolute;
  left: -12px;
  top: 0.62em;
  width: 4px;
  height: 4px;
  border-radius: 50%;
  background: var(--color-muted);
}
.gov-note b {
  font-weight: 600;
  color: var(--color-text);
}
/* 技术细节（旧路由）压小一档，别和主说明抢注意力 */
.gov-note .is-tech {
  font-size: 13.5px;
}
.gov-note code {
  font-family: var(--font-mono);
  font-size: 13.5px;
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--color-surface-sunken);
}

/* 页面级五步管线导航：外层浅雾分段轨道 + 未激活轻描边，激活项纯白抬升 + 钴蓝细框 */
.gov-tabs {
  flex-shrink: 0;
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 8px;
  margin: 10px var(--page-pad-x) 0;
  padding: 5px;
  border: 1px solid var(--color-line);
  border-radius: 14px;
  background: var(--color-surface-subtle);
}
.gov-tab {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 9px 12px;
  border: 1px solid transparent;
  border-radius: 10px;
  background: transparent;
  color: var(--color-body);
  font-family: inherit;
  font-size: 13.5px;
  text-align: left;
  cursor: pointer;
  transition: color 0.15s, background 0.15s, border-color 0.15s, box-shadow 0.15s;
}
.gov-tab:hover {
  background: rgba(255, 255, 255, 0.85);
  border-color: var(--color-line);
  color: var(--color-text);
}
.gov-tab.is-active {
  background: var(--color-panel);
  border-color: rgba(29, 78, 216, 0.36);
  color: var(--color-text);
  box-shadow: var(--shadow-xs);
}
.gov-tab:focus-visible {
  outline: 2px solid var(--color-ring);
  outline-offset: 1px;
}
.gov-tab-step {
  flex-shrink: 0;
  padding: 1px 6px;
  border-radius: 6px;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--color-muted);
  background: var(--color-surface-sunken);
}
.gov-tab.is-active .gov-tab-step {
  color: var(--color-accent);
  background: var(--color-accent-soft);
}
.gov-tab-ico {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  color: var(--color-muted);
}
.gov-tab.is-active .gov-tab-ico {
  color: var(--color-accent);
}
.gov-tab-body {
  display: flex;
  flex-direction: column;
  min-width: 0;
  gap: 1px;
}
.gov-tab-label {
  font-size: 14px;
  font-weight: 600;
  color: inherit;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.gov-tab.is-active .gov-tab-label {
  color: var(--color-accent);
}
.gov-tab-note {
  font-size: 13.5px;
  color: var(--color-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
@media (max-width: 1120px) {
  .gov-tabs {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 640px) {
  .gov-tabs {
    grid-template-columns: minmax(0, 1fr);
    padding: 8px 14px;
  }
  .gov-tab-note {
    display: none;
  }
}

/* ── 面板：让位给子页面自带的外壳 ─────────────────────────────────────
   子页面根元素是 `.mainpage`（`display:flex; height:100vh; width:100vw` + 一个 SideNav）。
   放进分栏容器时只做两件事：高度改由 flex 决定、隐藏它自己那份侧栏。
   `.gov-panel .mainpage` 的特异性高于子页面自己的 `.mainpage[data-v-x]`，不依赖样式顺序。 */
.gov-panel {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.gov-panel :deep(.mainpage) {
  flex: 1 1 auto;
  height: auto;
  width: auto;
  min-width: 0;
  min-height: 0;
}
/* 嵌入态去掉与外壳重复的板块标题，只留「诚实说明 + 刷新」一条细工具条。
   特异性（.gov-panel + .mainpage + .topbar）高于子页 scoped 样式，不依赖样式顺序。 */
.gov-panel :deep(.mainpage .topbar) {
  min-height: 44px;
  padding: 6px var(--page-pad-x);
  border-bottom: 0;
}
.gov-panel :deep(.mainpage .tb-title) {
  display: none;
}
/* 嵌入态刷新按钮收小，让细工具条真的停在 44px（按钮自身高度会撑破 min-height）。 */
.gov-panel :deep(.mainpage .tb-action) {
  padding: 4px 12px;
}

/* 窄窗口：左右留白收窄，四个板块仍要排在一行里点得到（分栏会换行但不裁切） */
@media (max-width: 900px) {
  .gov-topbar {
    padding: 8px 18px;
  }
  /* 窄屏抽屉开关占位：这里重设 padding 会盖掉全局的 52px，所以在本文件里补回。 */
  @media (max-width: 768px) {
    .gov-topbar {
      padding-left: 52px;
    }
  }
  .gov-tabs {
    padding: 0 6px;
  }
  .gov-sub {
    display: none;
  }
}
</style>
