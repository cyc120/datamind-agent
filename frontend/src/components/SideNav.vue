<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { me } from '../api/client'
import type { AuthUser } from '../api/types'
import { useModelAccess } from '../composables/useModelAccess'
import { useSessions } from '../composables/useSessions'
import { sessionRoute } from './chat/sessionUrl'
import {
  currentPlatformBlob,
  newChatShortcutLabel,
  toggleSidebarShortcutLabel,
} from './chat/shortcut'
import AppIcon from './ui/AppIcon.vue'
import BrandMark from './ui/BrandMark.vue'
import type { AppIconName } from './ui/appIcons'

const emit = defineEmits<{ (e: 'new-chat'): void }>()

const router = useRouter()
const route = useRoute()

/* ── 本地身份（GET /v1/auth/me 如实展示）──────────────────────────────── */

const identity = ref<AuthUser | null>(null)
const identityState = ref<'loading' | 'ok' | 'error'>('loading')
const identityError = ref('')
const identityErrorRaw = ref('')

const ROLE_LABELS: Record<string, string> = {
  viewer: '浏览',
  reviewer: '复核',
  approver: '审批',
  admin: '管理',
}

const identityText = computed(() => {
  if (identityState.value === 'loading') return '读取身份…'
  if (identityState.value === 'error') return '身份读取失败'
  return identity.value?.display_name || '未登录'
})

const identityDetail = computed(() => {
  if (identityState.value === 'error') return identityError.value || '请稍后重试'
  const user = identity.value
  if (!user) return '匿名 · 只读浏览'
  const roles = (user.roles || []).map((r) => ROLE_LABELS[r] || r)
  return roles.length ? roles.join(' · ') : '未声明角色'
})

const identityTitle = computed(() => {
  const detail = identityState.value === 'error' ? (identityErrorRaw.value || identityDetail.value) : identityDetail.value
  return `${identityText.value}（${detail}）`
})

async function loadIdentity(): Promise<void> {
  try {
    const result = await me()
    identity.value = result?.user ?? null
    identityState.value = 'ok'
    identityError.value = ''
    identityErrorRaw.value = ''
  } catch (e: any) {
    identity.value = null
    identityState.value = 'error'
    const raw = e?.message || '请求失败'
    identityErrorRaw.value = raw
    if (e?.errorCode === 'LOGIN_REQUIRED') identityError.value = '未登录'
    else if (e?.status >= 500 || /HTTP 5\d\d/.test(raw)) identityError.value = '服务暂不可用'
    else identityError.value = e?.errorCode || '连接失败'
  }
}

/* ── 路由高亮与目标 ───────────────────────────────────────────────────── */

function isActive(to: string): boolean {
  if (route.path === '/app' && route.query.panel === 'wiki') return to === '/wiki'
  return route.path === to
}

function navTarget(to: string) {
  const session = activeId.value || undefined
  if (to === '/wiki') return { path: '/app', query: { panel: 'wiki', session } }
  if (to === '/app') return sessionRoute(activeId.value)
  return to
}

/* ── 模型配置入口（仅呈现服务端可观察异常事实，不做连通性断言）────────── */

const { serviceState, configState, config, bootstrap } = useModelAccess()

const modelAlert = computed(() => {
  if (serviceState.value === 'down') return '服务离线'
  if (configState.value === 'error') return '配置读取失败'
  if (configState.value !== 'checking' && config.value && !config.value.has_key) return '未配置密钥'
  return ''
})

const modelAlertTone = computed<'warn' | 'danger' | ''>(() => {
  if (serviceState.value === 'down' || configState.value === 'error') return 'danger'
  if (modelAlert.value) return 'warn'
  return ''
})

const modelEntryTitle = computed(() =>
  modelAlert.value
    ? `模型配置（${modelAlert.value}）`
    : '模型配置：接入模型与密钥，并可测试连通性',
)

/* ── 会话列表（与主区共用模块级单例）──────────────────────────────────── */

const {
  rows: sessionRows,
  groupedRows: sessionGroups,
  query: sessionQuery,
  loading: sessionLoading,
  error: sessionError,
  hasMore: sessionHasMore,
  removingId: sessionRemovingId,
  creating: sessionCreating,
  isEmpty: sessionsEmpty,
  noResults: sessionsNoResults,
  activeId,
  historyCollapsed,
  historyFocusSeq,
  bootstrap: bootstrapSessionList,
  refresh: refreshSessions,
  loadMore: loadMoreSessions,
  select: selectSession,
  rename: renameSession,
  remove: removeSession,
  clearError: clearSessionError,
  isBusy,
  notifyBusy,
  requestNewChat,
  toggleHistoryCollapsed,
  revealHistory,
} = useSessions()

const sessionCountLabel = computed(() => {
  const n = sessionRows.value.length
  if (!n) return ''
  return sessionHasMore.value ? `${n}+` : String(n)
})

/* ── 统一导航分组（合并零散单条目分组，拉开层级）──────────────────────── */

interface NavItem {
  key: string
  label: string
  icon: AppIconName
  to: string
}

const GROUPS: { title: string; items: NavItem[] }[] = [
  {
    title: '工作台',
    items: [
      { key: 'chat', label: '问数与问答', icon: 'chat', to: '/app' },
      { key: 'wiki', label: '知识图谱', icon: 'wiki', to: '/wiki' },
      { key: 'files', label: '我的文件', icon: 'files', to: '/files' },
      { key: 'governance', label: '数据治理', icon: 'governance', to: '/governance' },
      { key: 'runs', label: '运行记录', icon: 'runs', to: '/runs' },
    ],
  },
]

/* ── 侧栏布局状态：桌面收起态（64px 窄轨）+ 窄屏抽屉（≤768px）─────────── */

const navOpen = ref(false)
const compact = ref(false)
try {
  compact.value = localStorage.getItem('datamind.nav.compact') === '1'
} catch {}

function setCompact(value: boolean): void {
  compact.value = value
  hideTip()
  try {
    localStorage.setItem('datamind.nav.compact', value ? '1' : '0')
  } catch {}
}

function toggleCompact(): void {
  setCompact(!compact.value)
}

function onBackdropClick(): void {
  navOpen.value = false
}

/* ── 收起态即时悬浮提示（Teleport 到 body，避免被 overflow-x:hidden 裁切） */

interface RailTooltip {
  label: string
  sub?: string
  kbd?: string
  tone?: 'warn' | 'danger' | ''
  top: number
  left: number
}

const railTip = ref<RailTooltip | null>(null)

function showTip(
  event: MouseEvent | FocusEvent,
  label: string,
  extra?: { sub?: string; kbd?: string; tone?: 'warn' | 'danger' | '' },
): void {
  if (!compact.value || typeof window === 'undefined' || window.innerWidth <= 768) return
  const el = event.currentTarget as HTMLElement | null
  if (!el) return
  const rect = el.getBoundingClientRect()
  railTip.value = {
    label,
    sub: extra?.sub,
    kbd: extra?.kbd,
    tone: extra?.tone,
    top: Math.round(rect.top + rect.height / 2),
    left: Math.round(rect.right + 10),
  }
}

function hideTip(): void {
  railTip.value = null
}

/* ── 平台快捷键文案 ───────────────────────────────────────────────────── */

const newChatKey = newChatShortcutLabel(currentPlatformBlob())
const toggleSidebarKey = toggleSidebarShortcutLabel(currentPlatformBlob())

/* ── 品牌 Logo：回到「问数与问答」工作台（避免误触跳出到营销落地页）────── */

function goWorkspace(): void {
  navOpen.value = false
  hideTip()
  if (route.path !== '/app' || route.query.panel === 'wiki') {
    void router.push(navTarget('/app'))
  }
}

/* ── 新对话（全站任意页均可真正新建会话，运行中给出清晰反馈）──────────── */

function newChat(): void {
  hideTip()
  if (isBusy()) {
    notifyBusy()
    if (compact.value) setCompact(false)
    return
  }
  sessionQuery.value = ''
  armedId.value = null
  cancelRename()
  navOpen.value = false
  if (route.path !== '/app') {
    requestNewChat()
  }
  emit('new-chat')
}

/* ── 内嵌历史区：搜索、聚焦、行内重命名、两步安全删除 ─────────────────── */

const searchEl = ref<HTMLInputElement | null>(null)
const listEl = ref<HTMLElement | null>(null)

const editingId = ref<string | null>(null)
const editTitle = ref('')
let editOriginal = ''

const armedId = ref<string | null>(null)

/** 从收起态点历史图标，或落地页 ?panel=history 进入：自动展开侧栏并聚焦搜索框 */
function expandAndFocusHistory(): void {
  if (compact.value) setCompact(false)
  revealHistory()
}

watch(historyFocusSeq, async () => {
  if (compact.value) setCompact(false)
  await nextTick()
  searchEl.value?.focus()
})

let searchTimer: number | null = null
watch(sessionQuery, () => {
  if (searchTimer !== null) window.clearTimeout(searchTimer)
  searchTimer = window.setTimeout(() => {
    searchTimer = null
    void refreshSessions()
  }, 220)
})

function clearSearch(): void {
  sessionQuery.value = ''
  if (searchTimer !== null) {
    window.clearTimeout(searchTimer)
    searchTimer = null
  }
  void refreshSessions()
  void nextTick(() => searchEl.value?.focus())
}

function onSearchKeydown(e: KeyboardEvent): void {
  if (e.key === 'Escape') {
    if (sessionQuery.value) {
      e.preventDefault()
      e.stopPropagation()
      clearSearch()
    } else {
      searchEl.value?.blur()
    }
  }
}

function retrySessions(): void {
  void refreshSessions()
}

async function startRename(id: string, title: string): Promise<void> {
  armedId.value = null
  editingId.value = id
  editTitle.value = title
  editOriginal = title
  await nextTick()
  const input = listEl.value?.querySelector<HTMLInputElement>('.sess-edit') ?? null
  input?.focus()
  input?.select()
}

function cancelRename(): void {
  editingId.value = null
  editTitle.value = ''
  editOriginal = ''
}

async function commitRename(): Promise<void> {
  const id = editingId.value
  if (!id) return
  const next = editTitle.value
  editingId.value = null
  editTitle.value = ''
  if (next.trim() === editOriginal.trim()) return
  await renameSession(id, next)
}

function onEditKeydown(e: KeyboardEvent): void {
  if (e.key === 'Enter') {
    e.preventDefault()
    void commitRename()
    return
  }
  if (e.key === 'Escape') {
    e.preventDefault()
    e.stopPropagation()
    cancelRename()
  }
}

function armRow(id: string): void {
  cancelRename()
  armedId.value = id
}

function disarmRow(): void {
  armedId.value = null
}

async function confirmDelete(id: string): Promise<void> {
  armedId.value = null
  await removeSession(id)
}

/**
 * 点击历史会话行：
 * 1. 先检查并切换 activeId（若正在流式生成，返回 false 并保留错误提示，不关抽屉不跳转）；
 * 2. 若当前位于非对话页（/runs、/files、/governance、/model）或知识图谱面板，立即跳回 /app?session=id。
 */
async function onRowClick(id: string): Promise<void> {
  if (armedId.value === id || editingId.value === id) return
  const ok = await selectSession(id)
  if (!ok) return
  navOpen.value = false
  if (route.path !== '/app' || route.query.panel === 'wiki') {
    void router.push(sessionRoute(id))
  }
}

function onDocClick(e: MouseEvent): void {
  if (!armedId.value) return
  const armed = listEl.value?.querySelector('.sess-row[data-armed="true"]') ?? null
  if (armed && e.target instanceof Node && armed.contains(e.target)) return
  armedId.value = null
}

function onKeydown(e: KeyboardEvent): void {
  if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.key === 'k' || e.key === 'K')) {
    e.preventDefault()
    newChat()
    return
  }
  if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key === '\\') {
    e.preventDefault()
    if (typeof window !== 'undefined' && window.innerWidth > 768) {
      toggleCompact()
    } else {
      navOpen.value = !navOpen.value
    }
    return
  }
  if (e.key !== 'Escape') return
  if (editingId.value) cancelRename()
  else if (armedId.value) armedId.value = null
  else if (navOpen.value) navOpen.value = false
}

onMounted(() => {
  window.addEventListener('keydown', onKeydown)
  document.addEventListener('click', onDocClick, true)
  void bootstrap()
  void bootstrapSessionList()
  void loadIdentity()
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
  document.removeEventListener('click', onDocClick, true)
  if (searchTimer !== null) window.clearTimeout(searchTimer)
})
</script>

<template>
  <button
    class="nav-toggle"
    type="button"
    data-testid="nav-toggle"
    aria-label="打开导航与会话列表"
    title="打开导航与会话列表"
    :aria-expanded="navOpen"
    @click="navOpen = true"
  >
    <AppIcon name="menu" :size="18" />
  </button>

  <div
    v-if="navOpen"
    class="nav-backdrop"
    data-testid="nav-backdrop"
    @click="onBackdropClick"
  ></div>

  <aside
    class="sidenav"
    :class="{ 'is-compact': compact, 'is-open': navOpen }"
    aria-label="主侧边栏"
    @scroll="hideTip"
  >
    <!-- 顶部：桌面折叠按钮锁定左上角（展开/收起零跳位）+ 品牌回到工作台 + 移动端关闭 -->
    <div class="side-head">
      <button
        class="nav-fold"
        type="button"
        data-testid="nav-fold"
        :aria-expanded="!compact"
        :aria-label="compact ? '展开侧边栏' : '收起侧边栏'"
        :title="compact ? `展开侧边栏 (${toggleSidebarKey})` : `收起侧边栏 (${toggleSidebarKey})`"
        @click="toggleCompact"
        @mouseenter="showTip($event, compact ? '展开侧边栏' : '收起侧边栏', { kbd: toggleSidebarKey })"
        @focus="showTip($event, compact ? '展开侧边栏' : '收起侧边栏', { kbd: toggleSidebarKey })"
        @mouseleave="hideTip"
        @blur="hideTip"
      >
        <AppIcon :name="compact ? 'panel-left-open' : 'panel-left-close'" :size="18" />
      </button>

      <button
        class="logo-btn"
        type="button"
        data-testid="brand-home"
        aria-label="回到问数与问答工作台"
        title="回到问数与问答工作台"
        @click="goWorkspace"
      >
        <BrandMark :size="26" />
        <span class="brand-wordmark">Data<strong>Mind</strong></span>
      </button>

      <button
        class="nav-close"
        type="button"
        data-testid="nav-close"
        aria-label="关闭侧边栏"
        title="关闭侧边栏"
        @click="navOpen = false"
      >
        <AppIcon name="close" :size="16" />
      </button>
    </div>

    <!-- 主操作：新对话（视觉优先级最高） -->
    <div class="side-actions">
      <button
        class="new-chat"
        type="button"
        data-testid="new-session"
        aria-label="新对话"
        :title="`新对话 (${newChatKey})`"
        :disabled="sessionCreating"
        @click="newChat"
        @mouseenter="showTip($event, '新对话', { kbd: newChatKey })"
        @focus="showTip($event, '新对话', { kbd: newChatKey })"
        @mouseleave="hideTip"
        @blur="hideTip"
      >
        <span class="nc-plus" aria-hidden="true"><AppIcon name="plus" :size="16" /></span>
        <span class="nc-label">{{ sessionCreating ? '正在新建…' : '新对话' }}</span>
        <span class="nc-kbd">{{ newChatKey }}</span>
      </button>

      <!-- 仅在收起态出现的「搜索会话历史」快捷图标：点一下展开侧栏并直达搜索 -->
      <button
        class="rail-history-btn"
        type="button"
        data-testid="rail-history"
        aria-label="展开并搜索会话历史"
        title="展开并搜索会话历史"
        @click="expandAndFocusHistory"
        @mouseenter="showTip($event, '搜索会话历史', { sub: sessionCountLabel ? `最近 ${sessionCountLabel} 条会话` : '展开历史列表' })"
        @focus="showTip($event, '搜索会话历史', { sub: sessionCountLabel ? `最近 ${sessionCountLabel} 条会话` : '展开历史列表' })"
        @mouseleave="hideTip"
        @blur="hideTip"
      >
        <AppIcon name="search" :size="18" />
      </button>
    </div>

    <!-- 主导航：统一收拢在一个紧凑工作台组，不再被历史列表顶掉 -->
    <nav class="nav" aria-label="主导航">
      <template v-for="g in GROUPS" :key="g.title">
        <div class="group-title">{{ g.title }}</div>
        <RouterLink
          v-for="it in g.items"
          :key="it.key"
          class="nav-item"
          :class="{ active: isActive(it.to) }"
          :to="navTarget(it.to)"
          :aria-label="it.label"
          :aria-current="isActive(it.to) ? 'page' : undefined"
          :title="it.label"
          :data-nav="it.key"
          data-testid="nav-link"
          @click="navOpen = false; hideTip()"
          @mouseenter="showTip($event, it.label)"
          @focus="showTip($event, it.label)"
          @mouseleave="hideTip"
          @blur="hideTip"
        >
          <span class="ico" aria-hidden="true"><AppIcon :name="it.icon" :size="16" /></span>
          <span class="txt">{{ it.label }}</span>
        </RouterLink>
      </template>
    </nav>

    <!-- 内嵌常驻「会话历史」：默认展开、一键切换，可折叠收回空间 -->
    <section
      id="session-list"
      class="sessions"
      :class="{ 'is-collapsed': historyCollapsed }"
      data-testid="session-list"
      aria-label="会话历史"
    >
      <div class="sess-head">
        <button
          class="sess-toggle"
          type="button"
          data-testid="history-toggle"
          :aria-expanded="!historyCollapsed"
          aria-controls="session-list-body"
          :title="historyCollapsed ? '展开会话历史' : '折叠会话历史'"
          @click="toggleHistoryCollapsed"
        >
          <span class="sess-chevron" :class="{ 'is-collapsed': historyCollapsed }" aria-hidden="true">
            <AppIcon name="chevron-down" :size="14" />
          </span>
          <span class="sess-title">会话历史</span>
          <span v-if="sessionCountLabel" class="sess-count tabular-mono">{{ sessionCountLabel }}</span>
        </button>
      </div>

      <div v-if="sessionError" class="sess-error" data-testid="session-error" role="status">
        <span class="sess-error-txt">{{ sessionError }}</span>
        <span class="sess-error-actions">
          <button
            v-if="!sessionLoading"
            type="button"
            class="sess-retry"
            data-testid="session-retry"
            title="重新加载会话列表"
            @click="retrySessions"
          >
            重试
          </button>
          <span v-else class="sess-retrying">重试中…</span>
          <button
            type="button"
            class="sess-error-close"
            aria-label="关闭错误提示"
            title="关闭提示"
            @click="clearSessionError"
          >
            <AppIcon name="close" :size="14" />
          </button>
        </span>
      </div>

      <template v-if="!historyCollapsed">
        <div class="sess-search">
          <span class="sess-search-ico" aria-hidden="true"><AppIcon name="search" :size="14" /></span>
          <input
            ref="searchEl"
            v-model="sessionQuery"
            class="sess-search-input"
            type="search"
            data-testid="session-search"
            placeholder="搜索历史对话…"
            maxlength="200"
            autocomplete="off"
            aria-label="搜索对话"
            @keydown="onSearchKeydown"
          />
          <button
            v-if="sessionQuery"
            type="button"
            class="sess-search-clear"
            data-testid="session-search-clear"
            aria-label="清空搜索词"
            title="清空搜索"
            @click="clearSearch"
          >
            <AppIcon name="close" :size="14" />
          </button>
        </div>

        <div id="session-list-body" ref="listEl" class="sess-body">
          <div v-if="sessionRows.length" class="sess-rows">
            <template v-for="group in sessionGroups" :key="group.title || 'all'">
              <div v-if="group.title" class="sess-group" role="presentation">{{ group.title }}</div>
              <div
                v-for="row in group.rows"
                :key="row.id"
                class="sess-row"
                :class="{
                  'is-active': row.active,
                  'is-armed': armedId === row.id,
                  'is-editing': editingId === row.id,
                }"
                data-testid="session-row"
                :data-armed="armedId === row.id ? 'true' : 'false'"
                :title="armedId === row.id || editingId === row.id ? undefined : row.tip"
                role="button"
                tabindex="0"
                @click="onRowClick(row.id)"
                @keydown.enter.prevent="onRowClick(row.id)"
                @keydown.space.prevent="onRowClick(row.id)"
              >
                <!-- 删除二次确认：整行转为双行清晰确认态，绝不把标题压成 3 个字 -->
                <div v-if="armedId === row.id" class="sess-confirm-card" @click.stop>
                  <div class="sess-confirm-msg">删除「{{ row.title }}」？</div>
                  <div class="sess-confirm-bar">
                    <button
                      class="sess-confirm-no"
                      type="button"
                      @click.stop="disarmRow"
                    >
                      取消
                    </button>
                    <button
                      class="sess-confirm-yes"
                      type="button"
                      data-testid="session-delete-confirm"
                      :disabled="sessionRemovingId === row.id"
                      @click.stop="confirmDelete(row.id)"
                    >
                      {{ sessionRemovingId === row.id ? '删除中…' : '确认删除' }}
                    </button>
                  </div>
                </div>

                <!-- 行内重命名：带明确 ✓ 保存 / ✕ 取消按钮，Esc 取消绝不触发失焦保存 -->
                <div v-else-if="editingId === row.id" class="sess-edit-wrap" @click.stop>
                  <input
                    v-model="editTitle"
                    class="sess-edit"
                    data-testid="session-rename-input"
                    maxlength="200"
                    aria-label="会话标题"
                    @click.stop
                    @keydown="onEditKeydown"
                    @blur="commitRename"
                  />
                  <button
                    class="sess-edit-btn is-save"
                    type="button"
                    aria-label="保存标题"
                    title="保存 (Enter)"
                    @mousedown.prevent
                    @click.stop="commitRename"
                  >
                    <AppIcon name="check" :size="14" />
                  </button>
                  <button
                    class="sess-edit-btn"
                    type="button"
                    aria-label="取消重命名"
                    title="取消 (Esc)"
                    @mousedown.prevent
                    @click.stop="cancelRename"
                  >
                    <AppIcon name="close" :size="14" />
                  </button>
                </div>

                <!-- 常态会话行：左文本 + 悬停直显重命名/删除图标 -->
                <template v-else>
                  <span class="sess-row-txt" @dblclick.stop="startRename(row.id, row.title)">
                    <span class="sess-row-title">{{ row.title }}</span>
                    <span class="sess-row-meta">
                      <span class="sess-row-time">{{ row.whenText }}</span>
                      <span v-if="row.runCount" class="sess-row-count">{{ row.runCount }} 轮</span>
                    </span>
                  </span>

                  <span class="sess-actions" @click.stop>
                    <button
                      class="sess-act-btn"
                      type="button"
                      data-testid="session-rename"
                      aria-label="重命名会话"
                      title="重命名"
                      @click.stop="startRename(row.id, row.title)"
                    >
                      <AppIcon name="edit" :size="14" />
                    </button>
                    <button
                      class="sess-act-btn is-danger"
                      type="button"
                      data-testid="session-delete"
                      aria-label="删除会话"
                      title="删除"
                      :disabled="sessionRemovingId === row.id"
                      @click.stop="armRow(row.id)"
                    >
                      <AppIcon name="trash" :size="14" />
                    </button>
                  </span>
                </template>
              </div>
            </template>

            <button
              v-if="sessionHasMore"
              class="sess-more"
              type="button"
              :disabled="sessionLoading"
              @click="loadMoreSessions"
            >
              {{ sessionLoading ? '加载中…' : '加载更多' }}
            </button>
          </div>

          <div v-else-if="sessionLoading" class="sess-skeleton" aria-label="会话加载中">
            <span class="sk-row"></span>
            <span class="sk-row is-short"></span>
            <span class="sk-row"></span>
          </div>

          <div v-else-if="sessionsNoResults" class="sess-empty-box" data-testid="session-no-results">
            <p class="sess-hint">没有匹配的对话</p>
            <p class="sess-subhint">按最近活动排序，不是相关度</p>
            <button type="button" class="sess-clear-link" @click="clearSearch">清空搜索</button>
          </div>

          <p v-else-if="sessionsEmpty" class="sess-hint is-empty" data-testid="session-empty">
            还没有历史对话，点上方「新对话」开始
          </p>
        </div>
      </template>
    </section>

    <!-- 底部工具区：精简模型配置入口 + 本地身份纯展示 -->
    <div class="side-foot">
      <RouterLink
        class="model-btn"
        :class="{ 'has-alert': !!modelAlert, [`tone-${modelAlertTone}`]: !!modelAlertTone }"
        to="/model"
        data-testid="model-config-entry"
        aria-label="模型配置"
        :title="modelEntryTitle"
        @click="navOpen = false; hideTip()"
        @mouseenter="showTip($event, '模型配置', { sub: modelAlert || '管理模型与密钥', tone: modelAlertTone })"
        @focus="showTip($event, '模型配置', { sub: modelAlert || '管理模型与密钥', tone: modelAlertTone })"
        @mouseleave="hideTip"
        @blur="hideTip"
      >
        <span class="mb-ico" aria-hidden="true">
          <AppIcon name="settings" :size="16" />
          <span
            v-if="modelAlert"
            class="mb-dot"
            :class="`tone-${modelAlertTone}`"
            data-testid="model-alert-dot"
          ></span>
        </span>
        <span class="mb-label">模型配置</span>
        <span v-if="modelAlert" class="mb-alert" :class="`tone-${modelAlertTone}`">{{ modelAlert }}</span>
        <span class="mb-arrow" aria-hidden="true"><AppIcon name="chevron-right" :size="14" /></span>
      </RouterLink>

      <div class="user"
        :title="identityTitle"
        tabindex="0"
        @mouseenter="showTip($event, identityText, { sub: identityDetail })"
        @focus="showTip($event, identityText, { sub: identityDetail })"
        @mouseleave="hideTip"
        @blur="hideTip"
      >
        <span class="avatar" aria-hidden="true">{{ (identityText || 'DM').slice(0, 1).toUpperCase() }}</span>
        <span class="who">
          <strong>{{ identityText }}</strong>
          <small>{{ identityDetail }}</small>
        </span>
      </div>
    </div>
  </aside>

  <!-- 收起态悬浮提示：挂载至 body，永不被侧栏裁切 -->
  <Teleport to="body">
    <div
      v-if="railTip && compact"
      class="rail-tip"
      role="tooltip"
      :style="{ top: `${railTip.top}px`, left: `${railTip.left}px` }"
    >
      <div class="rail-tip-main">
        <span class="rail-tip-label">{{ railTip.label }}</span>
        <span v-if="railTip.kbd" class="rail-tip-kbd">{{ railTip.kbd }}</span>
      </div>
      <div v-if="railTip.sub" class="rail-tip-sub" :class="railTip.tone ? `tone-${railTip.tone}` : ''">
        {{ railTip.sub }}
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
/* 窄屏抽屉开关与遮罩：宽屏完全隐藏 */
.nav-toggle {
  display: none;
}
.nav-backdrop {
  display: none;
}
.nav-close {
  display: none;
}
.rail-history-btn {
  display: none;
}

.sidenav {
  width: 248px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px 10px 10px;
  background: #f8fafc;
  border-right: 1px solid var(--color-line);
  overflow-y: auto;
  overflow-x: hidden;
  box-sizing: border-box;
  transition: width 0.2s cubic-bezier(0.2, 0, 0, 1);
}

/* ── 顶部品牌与折叠按钮（展开态品牌居左、折叠键轻巧居右；收起态折叠键居中） */
.side-head {
  display: flex;
  align-items: center;
  gap: 6px;
  height: 36px;
  padding: 0 2px;
  flex-shrink: 0;
}

.logo-btn {
  order: 1;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  height: 34px;
  border: none;
  background: transparent;
  padding: 0 6px;
  border-radius: 8px;
  cursor: pointer;
  line-height: 1;
  color: var(--color-text);
  transition: background 0.14s;
}
.logo-btn:hover {
  background: rgba(15, 23, 42, 0.045);
}
.logo-btn:focus-visible {
  outline: 2px solid var(--color-ring);
  outline-offset: 1px;
}

.brand-wordmark {
  font-size: 15px;
  font-weight: 500;
  letter-spacing: -0.02em;
  color: var(--color-text);
  white-space: nowrap;
}
.brand-wordmark strong {
  font-weight: 700;
  color: var(--color-accent);
}

.nav-fold {
  display: none;
}

/* ── 顶部操作区：克制抬升白底「新对话」按钮，避免厚重色块压迫侧栏 ────────── */
.side-actions {
  display: flex;
  flex-direction: column;
  gap: 6px;
  flex-shrink: 0;
  margin-bottom: 2px;
}

.new-chat {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  height: 36px;
  flex-shrink: 0;
  padding: 0 9px;
  border-radius: 9px;
  border: 1px solid var(--color-line);
  background: var(--color-panel);
  color: var(--color-text);
  font-size: 13.5px;
  font-weight: 500;
  font-family: inherit;
  cursor: pointer;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
  transition: background 0.15s, border-color 0.15s, color 0.15s, box-shadow 0.15s, transform 0.1s;
}
.new-chat:hover:not(:disabled) {
  background: #f8faff;
  border-color: rgba(29, 78, 216, 0.3);
  color: var(--color-accent);
  box-shadow: 0 2px 6px rgba(29, 78, 216, 0.08);
}
.new-chat:hover:not(:disabled) .nc-plus {
  background: var(--color-accent);
  color: #ffffff;
}
.new-chat:active:not(:disabled) {
  transform: translateY(0.5px);
}
.new-chat:focus-visible {
  outline: 2px solid var(--color-ring);
  outline-offset: 2px;
}
.new-chat:disabled {
  cursor: not-allowed;
  opacity: 0.6;
}
.nc-plus {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  border-radius: 6px;
  background: rgba(29, 78, 216, 0.09);
  color: var(--color-accent);
  flex-shrink: 0;
  transition: background 0.15s, color 0.15s;
}
.nc-plus :deep(svg) {
  width: 13px;
  height: 13px;
}
.nc-label {
  flex: 1;
  text-align: left;
  white-space: nowrap;
}
.nc-kbd {
  font-family: var(--font-mono);
  font-size: 11.5px;
  font-weight: 500;
  color: var(--color-muted);
  border: 1px solid var(--color-line);
  border-radius: 5px;
  padding: 1px 5px;
  background: var(--color-surface-subtle);
  white-space: nowrap;
}

/* ── 主导航（轻盈无框高亮，彻底消除层层套盒感）─────────────────────────── */
.nav {
  display: flex;
  flex-direction: column;
  gap: 2px;
  flex-shrink: 0;
}

.group-title {
  font-size: 11.5px;
  font-weight: 500;
  letter-spacing: 0.04em;
  color: #94a3b8;
  padding: 2px 10px 4px;
  user-select: none;
}

.nav-item {
  display: flex;
  align-items: center;
  gap: 9px;
  width: 100%;
  height: 33px;
  padding: 0 10px;
  border: none;
  border-radius: 8px;
  background: transparent;
  color: #334155;
  font-size: 13.5px;
  font-weight: 500;
  font-family: inherit;
  text-align: left;
  text-decoration: none;
  cursor: pointer;
  box-sizing: border-box;
  transition: background 0.14s, color 0.14s;
}
.nav-item:hover {
  background: rgba(15, 23, 42, 0.045);
  color: var(--color-text);
}
.nav-item:hover .ico {
  color: #475569;
}
.nav-item:focus-visible {
  outline: 2px solid var(--color-ring);
  outline-offset: 1px;
}
.nav-item.active {
  background: rgba(29, 78, 216, 0.085);
  color: var(--color-accent);
  font-weight: 600;
}
.nav-item.active .ico {
  color: var(--color-accent);
}
.ico {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  flex-shrink: 0;
  color: #64748b;
  transition: color 0.14s;
}
.txt {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* ── 内嵌常驻会话历史（占满剩余空间，可折叠真实归还高度）──────────────── */
.sessions {
  flex: 1 1 auto;
  min-height: 216px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 2px;
  padding-top: 8px;
  border-top: 1px solid rgba(15, 23, 42, 0.07);
  overflow: hidden;
}
.sessions.is-collapsed {
  flex: 0 0 auto;
  min-height: 0;
}

.sess-head,
.sess-search,
.sess-error {
  flex: 0 0 auto;
}

.sess-head {
  display: flex;
  align-items: center;
  padding: 0 1px;
}

.sess-toggle {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  width: 100%;
  padding: 3px 8px;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: #64748b;
  font-family: inherit;
  cursor: pointer;
  transition: background 0.14s, color 0.14s;
}
.sess-toggle:hover {
  background: rgba(15, 23, 42, 0.04);
  color: var(--color-text);
}
.sess-toggle:focus-visible {
  outline: 2px solid var(--color-ring);
  outline-offset: 1px;
}

.sess-chevron {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #94a3b8;
  transition: transform 0.16s ease;
}
.sess-chevron.is-collapsed {
  transform: rotate(-90deg);
}

.sess-title {
  font-size: 12px;
  font-weight: 500;
  letter-spacing: 0.03em;
  color: inherit;
}

.sess-count {
  margin-left: auto;
  font-size: 12px;
  line-height: 1.2;
  color: #94a3b8;
}

/* 搜索框：常态沉入冷灰底无外框，聚焦时抬升为白底蓝环 */
.sess-search {
  display: flex;
  align-items: center;
  gap: 6px;
  height: 30px;
  padding: 0 9px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: rgba(15, 23, 42, 0.045);
  transition: background 0.14s, border-color 0.14s, box-shadow 0.14s;
}
.sess-search:hover {
  background: rgba(15, 23, 42, 0.065);
}
.sess-search:focus-within {
  background: var(--color-panel);
  border-color: rgba(29, 78, 216, 0.45);
  box-shadow: 0 0 0 3px var(--color-accent-soft);
}
.sess-search-ico {
  display: inline-flex;
  align-items: center;
  color: #94a3b8;
  flex-shrink: 0;
}
.sess-search-input {
  flex: 1;
  min-width: 0;
  border: none;
  outline: none;
  background: transparent;
  font-family: inherit;
  font-size: 12.5px;
  color: var(--color-text);
}
.sess-search-input::placeholder {
  color: #94a3b8;
}
.sess-search-input::-webkit-search-cancel-button {
  -webkit-appearance: none;
  appearance: none;
}
.sess-search-clear {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  border: none;
  border-radius: 5px;
  background: transparent;
  color: var(--color-muted);
  cursor: pointer;
  flex-shrink: 0;
  transition: background 0.12s, color 0.12s;
}
.sess-search-clear:hover {
  background: rgba(15, 23, 42, 0.07);
  color: var(--color-text);
}

/* 错误/运行中守卫提示条（独立于折叠态，永不被悄悄藏住） */
.sess-error {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 6px;
  padding: 7px 9px;
  border-radius: 9px;
  border: 1px solid rgba(190, 18, 60, 0.22);
  background: var(--color-danger-soft);
  color: var(--color-danger);
  font-size: 12px;
  line-height: 1.45;
}
.sess-error-txt {
  flex: 1;
  min-width: 0;
  word-break: break-word;
}
.sess-error-actions {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}
.sess-retry {
  font: inherit;
  font-size: 11.5px;
  font-weight: 600;
  padding: 1px 8px;
  border-radius: 999px;
  border: 1px solid currentColor;
  background: transparent;
  color: inherit;
  cursor: pointer;
}
.sess-retry:hover {
  background: rgba(190, 18, 60, 0.1);
}
.sess-retrying {
  font-size: 11.5px;
  opacity: 0.75;
}
.sess-error-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  border: none;
  border-radius: 5px;
  background: transparent;
  color: inherit;
  opacity: 0.7;
  cursor: pointer;
}
.sess-error-close:hover {
  opacity: 1;
  background: rgba(190, 18, 60, 0.12);
}

/* 列表滚动区：底部柔和羽化，避免分组标题在底边线处被生硬截断 */
.sess-body {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding-right: 2px;
  -webkit-mask-image: linear-gradient(to bottom, #000 calc(100% - 14px), transparent 100%);
  mask-image: linear-gradient(to bottom, #000 calc(100% - 14px), transparent 100%);
}

.sess-rows {
  display: flex;
  flex-direction: column;
  gap: 1px;
  padding-bottom: 14px;
}

.sess-group {
  font-size: 11.5px;
  font-weight: 500;
  letter-spacing: 0.02em;
  color: #94a3b8;
  padding: 8px 9px 2px;
  user-select: none;
}
.sess-group:first-child {
  padding-top: 2px;
}

/* 会话行：紧凑清晰的扁平层级，与导航高亮自然区隔 */
.sess-row {
  position: relative;
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 5px 9px;
  border-radius: 8px;
  border: 1px solid transparent;
  cursor: pointer;
  transition: background 0.13s, border-color 0.13s;
}
.sess-row:hover {
  background: rgba(15, 23, 42, 0.045);
}
.sess-row:focus-visible {
  outline: 2px solid var(--color-ring);
  outline-offset: -2px;
}
.sess-row.is-active {
  background: rgba(15, 23, 42, 0.068);
}
.sess-row.is-active:hover {
  background: rgba(15, 23, 42, 0.085);
}
.sess-row.is-active .sess-row-title {
  color: var(--color-text);
  font-weight: 600;
}
.sess-row.is-armed {
  background: var(--color-panel);
  border-color: rgba(190, 18, 60, 0.28);
  box-shadow: var(--shadow-xs);
  cursor: default;
}
.sess-row.is-editing {
  background: var(--color-panel);
  border-color: rgba(29, 78, 216, 0.25);
  cursor: default;
}

.sess-row-txt {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.sess-row-title {
  font-size: 13px;
  line-height: 1.35;
  color: #334155;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.sess-row-meta {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 11.5px;
  line-height: 1.25;
  color: #94a3b8;
}
.sess-row-count {
  white-space: nowrap;
}
.sess-row-count::before {
  content: '·';
  margin-right: 4px;
  color: #cbd5e1;
}

/* 悬停直显操作组：绝对叠在右侧带平滑渐变底，悬停时不挤压/抖动标题 */
.sess-actions {
  position: absolute;
  right: 4px;
  top: 50%;
  transform: translateY(-50%);
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 2px 2px 2px 14px;
  border-radius: 7px;
  background: linear-gradient(90deg, transparent 0%, #eff2f6 28%, #eff2f6 100%);
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.13s ease;
}
.sess-row.is-active .sess-actions {
  background: linear-gradient(90deg, transparent 0%, #e7ecf2 28%, #e7ecf2 100%);
}
.sess-row:hover .sess-actions,
.sess-row:focus-within .sess-actions {
  opacity: 1;
  pointer-events: auto;
}

.sess-act-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--color-muted);
  cursor: pointer;
  transition: background 0.12s, color 0.12s;
}
.sess-act-btn:hover {
  background: rgba(15, 23, 42, 0.08);
  color: var(--color-text);
}
.sess-act-btn.is-danger:hover {
  background: var(--color-danger-soft);
  color: var(--color-danger);
}
.sess-act-btn:focus-visible {
  outline: 2px solid var(--color-ring);
  outline-offset: 0;
}
.sess-act-btn:disabled {
  cursor: not-allowed;
  opacity: 0.45;
}

/* 行内重命名 */
.sess-edit-wrap {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 4px;
}
.sess-edit {
  flex: 1;
  min-width: 0;
  height: 26px;
  border: 1px solid rgba(29, 78, 216, 0.45);
  border-radius: 6px;
  padding: 0 7px;
  font-family: inherit;
  font-size: 13px;
  color: var(--color-text);
  background: #ffffff;
  outline: none;
}
.sess-edit:focus {
  box-shadow: 0 0 0 2px var(--color-accent-soft);
}
.sess-edit-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  flex-shrink: 0;
  border: 1px solid var(--color-line);
  border-radius: 6px;
  background: var(--color-panel);
  color: var(--color-muted);
  cursor: pointer;
  transition: background 0.12s, color 0.12s, border-color 0.12s;
}
.sess-edit-btn:hover {
  color: var(--color-text);
  border-color: var(--color-line-strong);
}
.sess-edit-btn.is-save {
  border-color: transparent;
  background: var(--color-accent);
  color: #ffffff;
}
.sess-edit-btn.is-save:hover {
  background: var(--color-accent-hover);
  color: #ffffff;
}

/* 删除二次确认：清晰双行卡片，保留完整标题可读 */
.sess-confirm-card {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding: 2px 1px;
}
.sess-confirm-msg {
  font-size: 12.5px;
  font-weight: 500;
  color: var(--color-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.sess-confirm-bar {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 6px;
}
.sess-confirm-yes,
.sess-confirm-no {
  border-radius: 7px;
  padding: 3px 10px;
  font-family: inherit;
  font-size: 12px;
  line-height: 1.4;
  cursor: pointer;
  white-space: nowrap;
  transition: background 0.12s, color 0.12s, border-color 0.12s;
}
.sess-confirm-yes {
  border: 1px solid transparent;
  background: var(--color-danger);
  color: #ffffff;
  font-weight: 600;
}
.sess-confirm-yes:hover:not(:disabled) {
  background: #9f1239;
}
.sess-confirm-yes:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}
.sess-confirm-no {
  border: 1px solid var(--color-line);
  background: var(--color-panel);
  color: var(--color-body);
}
.sess-confirm-no:hover {
  border-color: var(--color-line-strong);
  color: var(--color-text);
}

/* 加载更多 / 空态 / 骨架 */
.sess-more {
  margin-top: 4px;
  padding: 6px 10px;
  border: 1px dashed var(--color-line-strong);
  border-radius: 8px;
  background: transparent;
  color: var(--color-muted);
  font-family: inherit;
  font-size: 12px;
  cursor: pointer;
  transition: color 0.14s, border-color 0.14s, background 0.14s;
}
.sess-more:hover:not(:disabled) {
  color: var(--color-accent);
  border-color: rgba(29, 78, 216, 0.4);
  background: var(--color-accent-soft);
}
.sess-more:disabled {
  cursor: default;
  opacity: 0.65;
}

.sess-skeleton {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 6px 8px;
}
.sk-row {
  display: block;
  height: 14px;
  width: 88%;
  border-radius: 6px;
  background: linear-gradient(90deg, rgba(15, 23, 42, 0.05) 25%, rgba(15, 23, 42, 0.09) 50%, rgba(15, 23, 42, 0.05) 75%);
  background-size: 200% 100%;
  animation: sk-shimmer 1.4s ease-in-out infinite;
}
.sk-row.is-short {
  width: 64%;
}
@keyframes sk-shimmer {
  0% { background-position: 100% 0; }
  100% { background-position: -100% 0; }
}

.sess-empty-box {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
  padding: 8px;
}
.sess-hint {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--color-muted);
}
.sess-hint.is-empty {
  padding: 8px;
}
.sess-subhint {
  margin: 0;
  font-size: 11.5px;
  color: var(--color-muted);
  opacity: 0.85;
}
.sess-clear-link {
  margin-top: 2px;
  padding: 3px 9px;
  border: 1px solid var(--color-line);
  border-radius: 7px;
  background: var(--color-panel);
  color: var(--color-accent);
  font-family: inherit;
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
}
.sess-clear-link:hover {
  border-color: rgba(29, 78, 216, 0.35);
  background: var(--color-accent-soft);
}

/* ── 底部固定工具区：模型配置 + 本地身份（与导航同节奏，收紧纵向占位）── */
.side-foot {
  margin-top: auto;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding-top: 8px;
  border-top: 1px solid rgba(15, 23, 42, 0.07);
}

.model-btn {
  display: flex;
  align-items: center;
  gap: 9px;
  height: 33px;
  padding: 0 10px;
  border: none;
  border-radius: 8px;
  background: transparent;
  color: #334155;
  text-decoration: none;
  box-sizing: border-box;
  transition: background 0.14s, color 0.14s;
}
.model-btn:hover {
  background: rgba(15, 23, 42, 0.045);
  color: var(--color-text);
}
.model-btn:hover .mb-arrow {
  opacity: 0.85;
  transform: translateX(1px);
}
.model-btn:focus-visible {
  outline: 2px solid var(--color-ring);
  outline-offset: 1px;
}
.model-btn.router-link-active {
  background: rgba(29, 78, 216, 0.085);
  color: var(--color-accent);
  font-weight: 600;
}
.model-btn.router-link-active .mb-ico {
  color: var(--color-accent);
}

.mb-ico {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  flex-shrink: 0;
  color: #64748b;
}
.mb-dot {
  display: none;
  position: absolute;
  top: -3px;
  right: -3px;
  width: 8px;
  height: 8px;
  border-radius: 999px;
  border: 1.5px solid #f8fafc;
  background: var(--color-warn);
}
.mb-dot.tone-danger {
  background: var(--color-danger);
}

.mb-label {
  font-size: 13.5px;
  font-weight: 500;
  color: inherit;
  white-space: nowrap;
}
.model-btn.router-link-active .mb-label {
  font-weight: 600;
}

.mb-alert {
  margin-left: auto;
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.2;
  padding: 2px 6px;
  border-radius: 999px;
  background: var(--color-warn-soft);
  color: var(--color-warn);
  white-space: nowrap;
}
.mb-alert.tone-danger {
  background: var(--color-danger-soft);
  color: var(--color-danger);
}

.mb-arrow {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  color: #94a3b8;
  opacity: 0.35;
  transition: opacity 0.14s, transform 0.14s;
}
.model-btn.has-alert .mb-arrow {
  margin-left: 0;
}

/* 身份行（纯展示，单行紧凑排布 + 圆形轻钴蓝头像） */
.user {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 5px 8px;
  border-radius: 8px;
  outline: none;
}
.user:focus-visible {
  outline: 2px solid var(--color-ring);
  outline-offset: 1px;
}
.avatar {
  width: 26px;
  height: 26px;
  flex-shrink: 0;
  border-radius: 999px;
  display: grid;
  place-items: center;
  font-size: 11.5px;
  font-weight: 600;
  color: var(--color-accent);
  background: rgba(29, 78, 216, 0.09);
  border: 1px solid rgba(29, 78, 216, 0.14);
}
.who {
  display: flex;
  flex-direction: row;
  align-items: center;
  justify-content: space-between;
  flex: 1;
  min-width: 0;
  gap: 6px;
}
.who strong {
  font-size: 12.5px;
  font-weight: 500;
  line-height: 1.25;
  color: #1e293b;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.who small {
  font-size: 11.5px;
  line-height: 1.25;
  padding: 1px 7px;
  border-radius: 999px;
  background: rgba(15, 23, 42, 0.055);
  color: #64748b;
  flex-shrink: 0;
  max-width: 92px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 触屏设备与移动端：行操作无需 hover 也可触达 */
@media (hover: none), (max-width: 768px) {
  .sess-actions {
    position: static;
    transform: none;
    padding: 0;
    background: none;
    opacity: 0.78;
    pointer-events: auto;
  }
  .sess-row.is-active .sess-actions {
    background: none;
    opacity: 1;
  }
}

/* ── 窄屏（≤768px）：离屏抽屉 ────────────────────────────────────────── */
@media (max-width: 768px) {
  .nav-toggle {
    display: inline-flex;
    position: fixed;
    top: 10px;
    left: 10px;
    z-index: 58;
    width: 34px;
    height: 34px;
    align-items: center;
    justify-content: center;
    line-height: 1;
    border-radius: 9px;
    border: 1px solid var(--color-line);
    background: var(--color-panel);
    color: var(--color-text);
    box-shadow: var(--shadow-xs);
    cursor: pointer;
  }
  .nav-backdrop {
    display: block;
    position: fixed;
    inset: 0;
    z-index: 59;
    background: rgba(15, 23, 42, 0.36);
  }
  .nav-close {
    order: 3;
    display: inline-flex;
    margin-left: auto;
    align-items: center;
    justify-content: center;
    width: 32px;
    height: 32px;
    border: none;
    border-radius: 8px;
    background: transparent;
    color: var(--color-muted);
    cursor: pointer;
  }
  .nav-close:hover {
    background: rgba(15, 23, 42, 0.06);
    color: var(--color-text);
  }
  .sidenav {
    position: fixed;
    top: 0;
    bottom: 0;
    left: 0;
    width: min(288px, 84vw);
    z-index: 60;
    transform: translateX(-100%);
    transition: transform 0.2s cubic-bezier(0.2, 0, 0, 1);
    box-shadow: var(--shadow-popover);
    overflow-y: auto;
  }
  .sidenav.is-open {
    transform: none;
  }
}

/* ── 宽屏（≥769px）：折叠按钮居右轻巧收纳，收起态为规整 60px 图标轨 ──── */
@media (min-width: 769px) {
  .nav-fold {
    order: 2;
    margin-left: auto;
    display: grid;
    place-items: center;
    width: 30px;
    height: 30px;
    flex-shrink: 0;
    cursor: pointer;
    background: transparent;
    color: #94a3b8;
    border: 1px solid transparent;
    border-radius: 7px;
    transition: background 0.14s, color 0.14s, border-color 0.14s;
  }
  .nav-fold:hover {
    background: rgba(15, 23, 42, 0.06);
    color: var(--color-text);
  }
  .nav-fold:focus-visible {
    outline: 2px solid var(--color-ring);
    outline-offset: 1px;
  }

  .sidenav.is-compact {
    width: 60px;
    padding: 12px 10px 10px;
    align-items: center;
    gap: 8px;
  }

  .sidenav.is-compact .side-head {
    width: 100%;
    height: 38px;
    padding: 0;
    justify-content: center;
  }

  .sidenav.is-compact .logo-btn {
    display: none;
  }

  .sidenav.is-compact .nav-fold {
    order: 0;
    margin-left: 0;
    color: #64748b;
  }

  .sidenav.is-compact .nav-fold,
  .sidenav.is-compact .new-chat,
  .sidenav.is-compact .rail-history-btn,
  .sidenav.is-compact .nav-item,
  .sidenav.is-compact .model-btn {
    width: 38px;
    height: 38px;
    padding: 0;
    border-radius: 9px;
    justify-content: center;
    align-items: center;
  }

  .sidenav.is-compact .nc-plus {
    width: 100%;
    height: 100%;
    background: transparent;
  }
  .sidenav.is-compact .new-chat:hover:not(:disabled) .nc-plus {
    background: transparent;
    color: var(--color-accent);
  }

  .sidenav.is-compact .side-actions {
    width: 100%;
    align-items: center;
    gap: 4px;
    margin-bottom: 0;
    padding-bottom: 8px;
    border-bottom: 1px solid rgba(15, 23, 42, 0.07);
  }

  .sidenav.is-compact .rail-history-btn {
    display: inline-flex;
    border: none;
    background: transparent;
    color: #64748b;
    cursor: pointer;
    transition: color 0.14s, background 0.14s;
  }
  .sidenav.is-compact .rail-history-btn:hover {
    background: rgba(15, 23, 42, 0.055);
    color: var(--color-text);
  }
  .sidenav.is-compact .rail-history-btn:focus-visible {
    outline: 2px solid var(--color-ring);
    outline-offset: 1px;
  }

  .sidenav.is-compact .nav {
    width: 100%;
    align-items: center;
    gap: 3px;
  }

  .sidenav.is-compact .sessions {
    display: none;
  }

  .sidenav.is-compact .side-foot {
    width: 100%;
    align-items: center;
    gap: 6px;
    padding-top: 8px;
  }

  .sidenav.is-compact .user {
    width: 38px;
    height: 38px;
    padding: 0;
    justify-content: center;
  }

  .sidenav.is-compact :is(
    .brand-wordmark,
    .nc-label,
    .nc-kbd,
    .group-title,
    .txt,
    .mb-label,
    .mb-alert,
    .mb-arrow,
    .who
  ) {
    display: none;
  }

  .sidenav.is-compact .mb-dot {
    display: block;
  }

  .sidenav.is-compact :is(.ico, .nc-plus, .mb-ico) :deep(svg) {
    width: 18px;
    height: 18px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .sidenav,
  .sess-chevron,
  .sk-row {
    transition: none;
    animation: none;
  }
}
</style>

<!-- 悬浮提示挂载在 body，独立非 scoped 样式 -->
<style>
.rail-tip {
  position: fixed;
  transform: translateY(-50%);
  z-index: 9999;
  pointer-events: none;
  display: flex;
  flex-direction: column;
  gap: 2px;
  max-width: 220px;
  padding: 6px 10px;
  border-radius: 8px;
  background: #0f172a;
  color: #f8fafc;
  box-shadow: 0 8px 24px rgba(15, 23, 42, 0.22);
  font-family: var(--font-sans);
}
.rail-tip-main {
  display: flex;
  align-items: center;
  gap: 8px;
}
.rail-tip-label {
  font-size: 12.5px;
  font-weight: 600;
  white-space: nowrap;
}
.rail-tip-kbd {
  font-family: var(--font-mono);
  font-size: 10.5px;
  padding: 1px 5px;
  border-radius: 4px;
  background: rgba(255, 255, 255, 0.14);
  color: rgba(248, 250, 252, 0.9);
}
.rail-tip-sub {
  font-size: 12px;
  color: #cbd5e1;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.rail-tip-sub.tone-warn {
  color: #fbbf24;
}
.rail-tip-sub.tone-danger {
  color: #fda4af;
}
</style>
