<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { listWikiEntries } from '../../api/client'
import type { WikiEntry } from '../../api/types'
import AppIcon from '../ui/AppIcon.vue'
import WikiIcon from './WikiIcon.vue'
import {
  buildWikiFollowUpPrompt,
  highlightTextParts,
  updatedSinceIso,
  wikiFollowUpLabel,
  type UpdatedWindow,
} from './wikiFollowUp'
import { ENTRY_TYPE_OPTIONS, PUBLICATION_STATUS_OPTIONS } from './wikiOptions'
import { useWikiRequests } from './wikiRequests'
import { exceptionMarks, nodeIcon, nodeTypeLabel, nodeTypeTone, statusMarks } from './wikiStatus'

const group = useWikiRequests()

const props = defineProps<{
  query: string
  reloadKey?: number
}>()

const emit = defineEmits<{
  'select-entry': [entry: WikiEntry]
  'ask-about': [prompt: string]
  'clear-search': []
}>()

const entries = ref<WikiEntry[]>([])
const cursor = ref<string | null>(null)
const busy = ref(false)
const error = ref('')
const truncated = ref(false)
const bodySearched = ref<boolean | null>(null)

const typeFilter = ref('')
const statusFilter = ref('')
const updatedWindow = ref<UpdatedWindow>('')
const exceptionFilter = ref<'' | 'conflicted' | 'source_issue'>('')
const prioritizeExceptions = ref(true)

let generation = 0

async function load(more = false): Promise<void> {
  const token = ++generation
  busy.value = true
  error.value = ''
  try {
    const res = await listWikiEntries(
      {
        q: props.query,
        type: typeFilter.value ? [typeFilter.value] : undefined,
        status: statusFilter.value || undefined,
        updated_since: updatedSinceIso(updatedWindow.value),
        limit: 50,
        cursor: more ? cursor.value : null,
      },
      group,
    )
    if (token !== generation) return
    entries.value = more
      ? [...new Map([...entries.value, ...res.data.entries].map((e) => [e.entry_id, e])).values()]
      : res.data.entries
    cursor.value = res.paging?.has_more ? res.paging.next_cursor : null
    truncated.value = !!res.paging?.truncated
    bodySearched.value = res.data.search?.body_searched === true
  } catch (err: any) {
    if (token !== generation) return
    const status = err?.status
    error.value = status === 401 || status === 403 ? '当前身份无权读取知识库词条' : '读取词条列表失败'
  } finally {
    if (token === generation) busy.value = false
  }
}

watch(
  [() => props.query, () => props.reloadKey, typeFilter, statusFilter, updatedWindow],
  ([q], [prevQ], onCleanup) => {
    ++generation
    entries.value = []
    cursor.value = null
    error.value = ''
    busy.value = true
    truncated.value = false
    bodySearched.value = null
    const delay = q !== prevQ && q ? 200 : 0
    const timer = setTimeout(() => void load(), delay)
    onCleanup(() => clearTimeout(timer))
  },
  { immediate: true },
)

onBeforeUnmount(() => ++generation)

const searching = computed(() => Boolean(props.query.trim()))

const stats = computed(() => {
  let draftOrReview = 0
  let conflicted = 0
  let staleOrUnavailable = 0
  for (const e of entries.value) {
    if (e.status?.publication === 'draft' || e.status?.publication === 'in_review') draftOrReview += 1
    if (e.status?.assertion === 'conflicted') conflicted += 1
    if (e.status?.source_validity === 'stale' || e.status?.source_validity === 'unavailable') staleOrUnavailable += 1
  }
  return {
    loaded: entries.value.length,
    draftOrReview,
    conflicted,
    staleOrUnavailable,
  }
})

const displayRows = computed(() => {
  const mapped = entries.value
    .filter((entry) => {
      if (exceptionFilter.value === 'conflicted') {
        return entry.status?.assertion === 'conflicted'
      }
      if (exceptionFilter.value === 'source_issue') {
        return entry.status?.source_validity === 'stale' || entry.status?.source_validity === 'unavailable'
      }
      return true
    })
    .map((entry) => {
      const subject = { node_kind: 'entry', entry }
      const exceptions = exceptionMarks(subject)
      return {
        entry,
        icon: nodeIcon(subject),
        typeLabel: nodeTypeLabel(subject),
        typeTone: nodeTypeTone(subject),
        statuses: statusMarks(subject),
        exceptions,
        hasConflict: entry.status?.assertion === 'conflicted',
        followUpLabel: wikiFollowUpLabel(entry),
      }
    })
  if (!prioritizeExceptions.value) return mapped
  return mapped.sort((a, b) => (b.exceptions.length > 0 ? 1 : 0) - (a.exceptions.length > 0 ? 1 : 0))
})

function toggleExceptionFilter(target: 'conflicted' | 'source_issue'): void {
  exceptionFilter.value = exceptionFilter.value === target ? '' : target
}

function clearQuickKpi(): void {
  statusFilter.value = ''
  exceptionFilter.value = ''
}

function whenText(iso?: string | null): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function askForEntry(entry: WikiEntry): void {
  emit('ask-about', buildWikiFollowUpPrompt({ entry }))
}

function resetFilters(): void {
  typeFilter.value = ''
  statusFilter.value = ''
  updatedWindow.value = ''
  exceptionFilter.value = ''
}
</script>

<template>
  <section class="wov-shell" data-testid="wiki-overview" aria-label="知识库概览与治理台">
    <header class="wov-hero">
      <div class="wov-hero-head">
        <div class="wov-title-row">
          <span class="wov-module-ico" aria-hidden="true"><AppIcon name="wiki" :size="18" /></span>
          <h2>知识库概览</h2>
          <span class="wov-role-tag">治理总览</span>
        </div>
        <p class="wov-sub">
          统计口径：当前授权范围已加载词条（共 {{ stats.loaded }} 条<template v-if="cursor">，还有后续可加载</template>）。
          点击下方态势卡片或任意词条，直达正文、原页溯源、三列关系脉络与在线编审。
        </p>
      </div>
      <div class="wov-kpis" role="region" aria-label="已加载词条状态概览">
        <button
          type="button"
          class="wov-kpi is-info"
          :aria-pressed="!statusFilter && !exceptionFilter"
          @click="clearQuickKpi"
        >
          <span class="wov-kpi-top">
            <span class="wov-kpi-ico" aria-hidden="true"><WikiIcon name="kind-entry" :size="16" /></span>
            <span class="wov-kpi-label">已加载词条</span>
          </span>
          <span class="wov-kpi-num tabular-mono">{{ stats.loaded }}</span>
        </button>
        <button
          type="button"
          class="wov-kpi is-review"
          :aria-pressed="statusFilter === 'draft'"
          @click="statusFilter = statusFilter === 'draft' ? '' : 'draft'"
        >
          <span class="wov-kpi-top">
            <span class="wov-kpi-ico" aria-hidden="true"><WikiIcon name="publication-draft" :size="16" /></span>
            <span class="wov-kpi-label">草稿 / 待复核</span>
          </span>
          <span class="wov-kpi-num tabular-mono">{{ stats.draftOrReview }}</span>
        </button>
        <button
          type="button"
          class="wov-kpi is-danger"
          data-testid="kpi-filter-conflicted"
          :aria-pressed="exceptionFilter === 'conflicted'"
          @click="toggleExceptionFilter('conflicted')"
        >
          <span class="wov-kpi-top">
            <span class="wov-kpi-ico" aria-hidden="true"><WikiIcon name="assertion-conflicted" :size="16" /></span>
            <span class="wov-kpi-label">存在未裁决冲突</span>
          </span>
          <span class="wov-kpi-num tabular-mono">{{ stats.conflicted }}</span>
        </button>
        <button
          type="button"
          class="wov-kpi is-warn"
          data-testid="kpi-filter-source"
          :aria-pressed="exceptionFilter === 'source_issue'"
          @click="toggleExceptionFilter('source_issue')"
        >
          <span class="wov-kpi-top">
            <span class="wov-kpi-ico" aria-hidden="true"><WikiIcon name="source-stale" :size="16" /></span>
            <span class="wov-kpi-label">来源换版 / 不可用</span>
          </span>
          <span class="wov-kpi-num tabular-mono">{{ stats.staleOrUnavailable }}</span>
        </button>
      </div>
    </header>

    <div class="wov-bar" role="group" aria-label="词条筛选">
      <div class="wov-bar-group">
        <span class="wov-bar-label">发布状态</span>
        <div class="wov-tabs" role="tablist" aria-label="按发布状态筛选">
          <button type="button" class="wov-tab" :aria-pressed="statusFilter === ''" @click="statusFilter = ''">全部</button>
          <button
            v-for="opt in PUBLICATION_STATUS_OPTIONS"
            :key="opt.value"
            type="button"
            class="wov-tab"
            :aria-pressed="statusFilter === opt.value"
            @click="statusFilter = opt.value"
          >{{ opt.label }}</button>
        </div>
      </div>
      <div class="wov-selects">
        <select v-model="typeFilter" class="wov-select" aria-label="按词条类型筛选">
          <option value="">全部类型</option>
          <option v-for="opt in ENTRY_TYPE_OPTIONS" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
        </select>
        <select v-model="updatedWindow" class="wov-select" aria-label="按更新时间筛选">
          <option value="">不限更新窗口</option>
          <option value="24h">近 24 小时</option>
          <option value="7d">近 7 天</option>
          <option value="30d">近 30 天</option>
        </select>
        <label class="wov-check">
          <input v-model="prioritizeExceptions" type="checkbox" />
          <span>异常词条优先置顶</span>
        </label>
        <button
          v-if="typeFilter || statusFilter || updatedWindow || exceptionFilter"
          type="button"
          class="wov-link-btn"
          @click="resetFilters"
        >重置筛选</button>
      </div>
    </div>

    <p v-if="exceptionFilter" class="wov-filter-banner" role="status">
      当前已按态势卡本地筛选：<strong>{{ exceptionFilter === 'conflicted' ? '仅看存在未裁决冲突词条' : '仅看来源换版或不可用词条' }}</strong>
      （匹配 {{ displayRows.length }} / 已加载 {{ stats.loaded }} 条）
      <button type="button" class="wov-link-btn" @click="exceptionFilter = ''">取消快筛</button>
    </p>

    <p v-if="searching" class="wov-search-note">
      当前搜索「<strong>{{ query }}</strong>」
      <template v-if="bodySearched !== null">（{{ bodySearched ? '已搜索正文' : '仅搜索标题、别名与分类，未搜索正文' }}）</template>
      <button type="button" class="wov-link-btn" @click="emit('clear-search')">清除搜索</button>
    </p>

    <p v-if="error" class="wov-state is-error" role="alert">
      {{ error }} <button type="button" class="wov-link-btn" @click="load(!!cursor)">重试</button>
    </p>
    <p v-else-if="busy && !displayRows.length" class="wov-state" role="status">正在读取知识库词条…</p>
    <div v-else-if="!displayRows.length" class="wov-state" role="status">
      <p>{{ searching || typeFilter || statusFilter || updatedWindow || exceptionFilter ? '没有符合当前筛选条件的词条。' : '当前授权空间尚无可见词条；可在对话回答下方点击「整理为知识词条」生成草稿。' }}</p>
    </div>

    <ul v-else class="wov-grid">
      <li
        v-for="row in displayRows"
        :key="row.entry.entry_id"
        class="wov-card"
        :class="{ 'has-exception': row.exceptions.length > 0, 'has-conflict': row.hasConflict }"
      >
        <div class="wov-card-top">
          <div class="wov-card-badges">
            <span class="wov-type-badge" :class="`type-${row.typeTone}`">
              <WikiIcon :name="row.icon" :size="14" />{{ row.typeLabel }}
            </span>
            <span v-if="row.entry.category" class="wov-cat-chip">{{ row.entry.category }}</span>
          </div>
          <span v-if="row.entry.updated_at" class="wov-time tabular-mono">{{ whenText(row.entry.updated_at) }}</span>
        </div>

        <button
          type="button"
          class="wov-card-title"
          @click="emit('select-entry', row.entry)"
        >
          <template v-if="searching">
            <template v-for="(part, idx) in highlightTextParts(row.entry.title, query)" :key="idx">
              <mark v-if="part.match" class="wov-mark">{{ part.text }}</mark>
              <template v-else>{{ part.text }}</template>
            </template>
          </template>
          <template v-else>{{ row.entry.title }}</template>
        </button>

        <p v-if="row.entry.summary" class="wov-summary">{{ row.entry.summary }}</p>

        <ul class="wov-statuses" aria-label="三套独立状态">
          <li v-for="mark in row.statuses" :key="mark.field" :class="`tone-${mark.tone}`">
            <WikiIcon :name="mark.icon" :size="14" />{{ mark.text }}
          </li>
        </ul>

        <footer class="wov-card-foot">
          <span class="wov-counts">
            版本 {{ row.entry.revision_count ?? 0 }} · 证据 {{ row.entry.evidence_ref_count ?? 0 }}
          </span>
          <div class="wov-card-actions">
            <button
              type="button"
              class="wov-btn-secondary"
              @click="askForEntry(row.entry)"
            ><WikiIcon name="ask" :size="14" />{{ row.followUpLabel }}</button>
            <button
              type="button"
              class="wov-btn-primary"
              @click="emit('select-entry', row.entry)"
            >打开词条</button>
          </div>
        </footer>
      </li>
    </ul>

    <div v-if="cursor && !error" class="wov-more">
      <button type="button" class="wov-btn-secondary" :disabled="busy" @click="load(true)">
        {{ busy ? '正在加载…' : '加载更多词条' }}
      </button>
    </div>
    <p v-if="truncated" class="wov-sub">已达到本次列表返回上限，请通过搜索或筛选缩小范围。</p>
  </section>
</template>

<style scoped>
.wov-shell {
  max-width: 1140px;
  margin: 0 auto;
  padding: 22px 24px 36px;
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.wov-hero {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.wov-title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.wov-module-ico {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border-radius: 9px;
  border: 0;
  background: var(--color-info-soft);
  color: var(--color-info);
  flex-shrink: 0;
}
.wov-hero h2 {
  margin: 0;
  font-size: 18px;
  font-weight: 650;
  color: var(--color-text);
  letter-spacing: -0.015em;
}
.wov-role-tag {
  padding: 1px 9px;
  border-radius: 999px;
  border: 1px solid var(--color-line);
  background: var(--color-panel);
  color: var(--color-muted);
  font-size: 13.5px;
  font-weight: 500;
}
.wov-sub {
  margin: 6px 0 0;
  font-size: 13.5px;
  color: var(--color-muted);
  line-height: 1.6;
}
.wov-kpis {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(185px, 1fr));
  gap: 12px;
}
.wov-kpi {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
  padding: 14px 16px;
  border: 1px solid var(--color-line);
  border-radius: 12px;
  background: var(--color-panel);
  text-align: left;
  font: inherit;
  color: var(--color-text);
  box-shadow: var(--shadow-card);
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s, box-shadow 0.15s;
}
.wov-kpi:hover {
  border-color: var(--color-line-strong);
  box-shadow: var(--shadow-float);
}
.wov-kpi[aria-pressed='true'] {
  border-color: var(--color-line-strong);
  background: var(--color-panel);
  box-shadow: var(--shadow-float);
}
.wov-kpi[aria-pressed='true'] .wov-kpi-label {
  color: var(--color-text);
  font-weight: 650;
}
.wov-kpi-top {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
}
.wov-kpi-ico {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 7px;
  border: 0;
  background: var(--color-surface-subtle);
  color: var(--color-body);
  flex-shrink: 0;
}
.wov-kpi.is-info .wov-kpi-ico,
.wov-kpi.is-review .wov-kpi-ico {
  background: var(--color-info-soft);
  color: var(--color-info);
}
.wov-kpi.is-danger .wov-kpi-ico {
  background: var(--color-danger-soft);
  color: var(--color-danger);
}
.wov-kpi.is-warn .wov-kpi-ico {
  background: var(--color-warn-soft);
  color: var(--color-warn);
}
.wov-kpi-num {
  font-size: 24px;
  font-weight: 700;
  line-height: 1.15;
  font-variant-numeric: tabular-nums;
}
.wov-kpi.is-danger .wov-kpi-num { color: var(--color-danger); }
.wov-kpi.is-warn .wov-kpi-num { color: var(--color-warn); }
.wov-kpi-label {
  font-size: 13.5px;
  font-weight: 500;
  color: var(--color-body);
}
.wov-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 16px;
  padding: 11px 14px;
  border: 1px solid var(--color-line);
  border-radius: 12px;
  background: var(--color-panel);
  box-shadow: var(--shadow-xs);
}
.wov-bar-group {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.wov-bar-label {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--color-muted);
}
.wov-tabs {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 3px;
  padding: 2px;
  border: 1px solid var(--color-line);
  border-radius: 9px;
  background: var(--color-surface-subtle);
}
.wov-tab {
  padding: 4px 11px;
  border: 1px solid transparent;
  border-radius: 7px;
  background: transparent;
  color: var(--color-body);
  font: inherit;
  font-size: 13.5px;
  cursor: pointer;
}
.wov-tab:hover {
  background: rgba(255, 255, 255, 0.7);
}
.wov-tab[aria-pressed='true'] {
  border-color: var(--color-line);
  background: var(--color-panel);
  color: var(--color-accent);
  font-weight: 600;
  box-shadow: var(--shadow-xs);
}
.wov-selects {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 10px;
}
.wov-select {
  padding: 5px 10px;
  border: 1px solid var(--color-line-strong);
  border-radius: 8px;
  background: var(--color-panel);
  color: var(--color-body);
  font: inherit;
  font-size: 13.5px;
}
.wov-check {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13.5px;
  color: var(--color-body);
  cursor: pointer;
}
.wov-link-btn {
  padding: 3px 8px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--color-accent);
  font: inherit;
  font-size: 13.5px;
  font-weight: 500;
  cursor: pointer;
}
.wov-link-btn:hover {
  background: var(--color-info-soft);
  text-decoration: underline;
}
.wov-filter-banner,
.wov-search-note {
  margin: 0;
  padding: 8px 12px;
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-panel);
  font-size: 13.5px;
  color: var(--color-body);
}
.wov-state {
  padding: 28px 18px;
  border: 1px solid var(--color-line);
  border-radius: 12px;
  background: var(--color-panel);
  text-align: center;
  font-size: 13.5px;
  color: var(--color-muted);
}
.wov-state.is-error {
  color: var(--color-danger);
}
.wov-grid {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(330px, 1fr));
  gap: 14px;
}
.wov-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 15px 17px;
  border: 1px solid var(--color-line);
  border-radius: 14px;
  background: var(--color-panel);
  box-shadow: var(--shadow-card);
  transition: border-color 0.15s, box-shadow 0.15s;
}
.wov-card:hover {
  border-color: var(--color-line-strong);
  box-shadow: var(--shadow-float);
}
.wov-card-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 13.5px;
  color: var(--color-muted);
}
.wov-card-badges {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.wov-type-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 9px;
  border: 0;
  border-radius: 6px;
  font-size: 13.5px;
  font-weight: 600;
  line-height: 1.45;
}
.wov-type-badge.type-info {
  background: var(--color-info-soft);
  color: var(--color-info);
}
.wov-type-badge.type-ok {
  background: var(--color-ok-soft);
  color: var(--color-ok);
}
.wov-type-badge.type-warn {
  background: var(--color-warn-soft);
  color: var(--color-warn);
}
.wov-type-badge.type-conflict {
  background: var(--color-conflict-soft);
  color: var(--color-conflict);
}
.wov-type-badge.type-muted {
  background: var(--color-surface-sunken);
  color: var(--color-body);
}
.wov-cat-chip {
  padding: 2px 8px;
  border-radius: 6px;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-line);
  color: var(--color-muted);
  font-size: 13.5px;
}
.wov-time {
  font-size: 13.5px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.wov-card-title {
  padding: 0;
  border: 0;
  background: transparent;
  text-align: left;
  font: inherit;
  font-size: 15.5px;
  font-weight: 650;
  color: var(--color-text);
  line-height: 1.45;
  cursor: pointer;
}
.wov-card-title:hover {
  color: var(--color-accent);
  text-decoration: underline;
}
.wov-mark {
  background: rgba(29, 78, 216, 0.14);
  color: inherit;
  border-radius: 3px;
}
.wov-summary {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--color-body);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.wov-statuses {
  list-style: none;
  margin: 2px 0 0;
  padding: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 13.5px;
}
.wov-statuses li {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 10px;
  border-radius: 999px;
  border: 0;
  font-size: 13.5px;
  font-weight: 500;
  line-height: 1.45;
}
.wov-statuses li.tone-ok {
  background: var(--color-ok-soft);
  color: var(--color-ok);
}
.wov-statuses li.tone-info {
  background: var(--color-info-soft);
  color: var(--color-info);
}
.wov-statuses li.tone-warn {
  background: var(--color-warn-soft);
  color: var(--color-warn);
}
.wov-statuses li.tone-danger {
  background: var(--color-danger-soft);
  color: var(--color-danger);
}
.wov-statuses li.tone-muted {
  background: var(--color-surface-sunken);
  color: var(--color-body);
}
.wov-card-foot {
  margin-top: auto;
  padding-top: 10px;
  border-top: 1px solid var(--color-line);
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}
.wov-counts {
  font-size: 13.5px;
  color: var(--color-muted);
  font-variant-numeric: tabular-nums;
}
.wov-card-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}
.wov-btn-secondary {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 11px;
  border: 1px solid var(--color-line-strong);
  border-radius: 8px;
  background: var(--color-panel);
  color: var(--color-body);
  font: inherit;
  font-size: 13.5px;
  cursor: pointer;
}
.wov-btn-secondary:hover {
  border-color: var(--color-line-strong);
  color: var(--color-accent);
  background: var(--color-surface-subtle);
}
.wov-btn-primary {
  padding: 5px 13px;
  border: 0;
  border-radius: 8px;
  background: var(--color-accent);
  color: #ffffff;
  font: inherit;
  font-size: 13.5px;
  font-weight: 600;
  cursor: pointer;
}
.wov-btn-primary:hover {
  background: var(--color-accent-hover);
}
.wov-more {
  display: flex;
  justify-content: center;
}
</style>
