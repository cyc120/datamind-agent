<script setup lang="ts">
import { useWikiRequests } from './wikiRequests'
import { computed, ref, watch, onBeforeUnmount } from 'vue'
import { listWikiEntries } from '../../api/client'
import type { WikiEntry } from '../../api/types'
import { ENTRY_TYPE_OPTIONS, PUBLICATION_STATUS_OPTIONS } from './wikiOptions'
import WikiIcon from './WikiIcon.vue'
import { highlightTextParts, updatedSinceIso, type UpdatedWindow } from './wikiFollowUp'
import { exceptionMarks, nodeIcon, nodeTypeLabel, nodeTypeTone, type WikiEntryTypeTone } from './wikiStatus'

const group = useWikiRequests()

const props = defineProps<{ query: string; selected: string | null }>()
const emit = defineEmits<{
  pick: [entry: WikiEntry]
  clear: []
}>()

const directory = ref<HTMLElement | null>(null)
const rows = ref<WikiEntry[]>([])
const cursor = ref<string | null>(null)
const busy = ref(false)
const error = ref('')
const truncated = ref(false)
const bodySearched = ref<boolean | null>(null)

const typeFilter = ref('')
const statusFilter = ref('')
const updatedWindow = ref<UpdatedWindow>('')
const collapsedGroups = ref<Set<string>>(new Set())

let generation = 0

async function load(more = false) {
  const token = ++generation
  error.value = ''
  busy.value = true
  try {
    const r = await listWikiEntries({
      q: props.query,
      type: typeFilter.value ? [typeFilter.value] : undefined,
      status: statusFilter.value || undefined,
      updated_since: updatedSinceIso(updatedWindow.value),
      cursor: more ? cursor.value : null,
    }, group)
    if (token !== generation) return
    rows.value = more
      ? [
          ...new Map(
            [...rows.value, ...r.data.entries].map((e) => [e.entry_id, e]),
          ).values(),
        ]
      : r.data.entries
    cursor.value = r.paging?.has_more ? r.paging.next_cursor : null
    truncated.value = !!r.paging?.truncated
    bodySearched.value = r.data.search?.body_searched === true
  } catch (reason) {
    if (token !== generation) return
    const status = (reason as { status?: number } | null)?.status
    error.value = status === 401 || status === 403 ? '当前无法访问词条目录' : '词条读取失败'
  } finally {
    if (token === generation) busy.value = false
  }
}

watch(
  [() => props.query, typeFilter, statusFilter, updatedWindow],
  ([q], [prevQ], onCleanup) => {
    ++generation
    rows.value = []
    cursor.value = null
    error.value = ''
    busy.value = true
    truncated.value = false
    bodySearched.value = null
    const delay = q !== prevQ && q ? 200 : 0
    const timer = setTimeout(() => load(), delay)
    onCleanup(() => clearTimeout(timer))
  },
  { immediate: true },
)
onBeforeUnmount(() => ++generation)

const searching = computed(() => Boolean(props.query.trim()))
const hasActiveFilters = computed(() => Boolean(typeFilter.value || statusFilter.value || updatedWindow.value))

function resetDirectoryFilters(): void {
  typeFilter.value = ''
  statusFilter.value = ''
  updatedWindow.value = ''
}

function toggleGroup(category: string): void {
  const next = new Set(collapsedGroups.value)
  if (next.has(category)) next.delete(category)
  else next.add(category)
  collapsedGroups.value = next
}

const groups = computed(() => {
  const items = new Map<
    string,
    Array<{
      entry: WikiEntry
      icon: ReturnType<typeof nodeIcon>
      type: string
      typeTone: WikiEntryTypeTone
      marks: ReturnType<typeof exceptionMarks>
    }>
  >()
  for (const entry of rows.value) {
    const key = searching.value ? '' : entry.category || '未分类'
    const node = { node_kind: 'entry', entry }
    const row = {
      entry,
      icon: nodeIcon(node),
      type: nodeTypeLabel(node),
      typeTone: nodeTypeTone(node),
      marks: exceptionMarks(node),
    }
    const bucket = items.get(key)
    if (bucket) bucket.push(row)
    else items.set(key, [row])
  }
  return items
})

function focusResult(id: string | null): boolean {
  const buttons = directory.value?.querySelectorAll<HTMLButtonElement>('.directory-row')
  if (!buttons?.length) return false
  const button = id ? Array.from(buttons).find((item) => item.dataset.entry === id) : buttons[0]
  button?.focus({ preventScroll: true })
  return Boolean(button && document.activeElement === button)
}

function refresh(): void {
  void load(false)
}

defineExpose({ focusResult, refresh })
</script>

<template>
  <section ref="directory" class="directory" :aria-label="searching ? '搜索结果' : '词条目录'">
    <header class="dir-head">
      <h2>
        <span class="dir-head-ico" aria-hidden="true"><WikiIcon name="pane-directory" :size="16" /></span>
        <span>{{ searching ? '搜索结果' : '词条目录' }}</span>
      </h2>
      <span v-if="rows.length" class="dir-count tabular-mono" role="status">{{ rows.length }} 条</span>
    </header>

    <div class="dir-filters" role="group" aria-label="目录筛选" data-testid="wiki-directory-filters">
      <select v-model="typeFilter" class="dir-select" aria-label="按词条类型筛选">
        <option value="">全部类型</option>
        <option v-for="opt in ENTRY_TYPE_OPTIONS" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
      </select>
      <select v-model="statusFilter" class="dir-select" aria-label="按发布状态筛选">
        <option value="">发布状态</option>
        <option v-for="opt in PUBLICATION_STATUS_OPTIONS" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
      </select>
      <select v-model="updatedWindow" class="dir-select" aria-label="按更新时间筛选">
        <option value="">不限时间</option>
        <option value="24h">近 24 小时</option>
        <option value="7d">近 7 天</option>
        <option value="30d">近 30 天</option>
      </select>
      <div v-if="hasActiveFilters" class="dir-filter-actions">
        <button type="button" class="directory-action" @click="resetDirectoryFilters">重置筛选</button>
      </div>
    </div>

    <p v-if="searching" class="muted search-scope">
      <span v-if="bodySearched !== null">{{ bodySearched ? '已搜索正文' : '已搜索标题、别名和分类，未搜索正文' }}</span>
      <button type="button" class="directory-action" @click="emit('clear')">清除搜索</button>
    </p>
    <p v-if="error" role="alert">
      {{ error }} <button type="button" class="directory-action" @click="load(!!cursor)">重试</button>
    </p>
    <p v-else-if="busy && !rows.length" class="muted" role="status">正在读取词条…</p>
    <p v-else-if="!rows.length" class="muted" role="status">
      {{ searching || hasActiveFilters ? '没有匹配的词条' : '当前没有可见词条' }}
    </p>

    <div v-for="[category, list] in groups" :key="category" class="dir-group">
      <button
        v-if="category"
        type="button"
        class="dir-group-head"
        :aria-expanded="!collapsedGroups.has(category)"
        @click="toggleGroup(category)"
      >
        <WikiIcon :name="collapsedGroups.has(category) ? 'chevron-right' : 'chevron-down'" :size="14" />
        <span class="dir-group-name">{{ category }}</span>
        <span class="dir-group-count">{{ list.length }}</span>
      </button>
      <template v-if="!category || !collapsedGroups.has(category)">
        <button
          v-for="row in list"
          :key="row.entry.entry_id"
          :data-entry="row.entry.entry_id"
          :aria-current="row.entry.entry_id === selected ? 'true' : undefined"
          :aria-label="searching ? undefined : `${row.entry.title}，${row.type}${row.marks.length ? `，${row.marks[0].text}` : ''}`"
          :title="`${row.entry.title} · ${row.type}`"
          class="directory-row"
          type="button"
          @click="emit('pick', row.entry)"
        >
          <span class="dir-type-tile" :class="`type-${row.typeTone}`" aria-hidden="true">
            <WikiIcon :name="row.icon" :size="14" />
          </span>
          <span class="directory-copy">
            <span class="directory-title">
              <template v-if="searching">
                <template v-for="(part, idx) in highlightTextParts(row.entry.title, query)" :key="idx">
                  <mark v-if="part.match" class="dir-mark">{{ part.text }}</mark>
                  <template v-else>{{ part.text }}</template>
                </template>
              </template>
              <template v-else>{{ row.entry.title }}</template>
            </span>
            <span v-if="searching" class="dir-submeta">
              <span class="dir-type-chip" :class="`type-${row.typeTone}`">{{ row.type }}</span>
              <span v-if="row.entry.category">{{ row.entry.category }}</span>
            </span>
            <span v-if="row.marks.length" class="dir-flags">
              <span
                v-for="mark in row.marks"
                :key="mark.icon"
                class="dir-flag"
                :class="`tone-${mark.tone}`"
              ><WikiIcon :name="mark.icon" :size="14" />{{ mark.text }}</span>
            </span>
          </span>
        </button>
      </template>
    </div>

    <button v-if="cursor && !error" type="button" class="directory-action more" :disabled="busy" @click="load(true)">
      {{ busy ? '正在加载…' : '加载更多' }}
    </button>
    <p v-if="truncated" class="muted">目录结果已截断</p>
  </section>
</template>

<style scoped>
.directory {
  padding: 14px 10px 20px;
}
.dir-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 0 6px 10px;
}
.directory h2 {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 15px;
  font-weight: 600;
  color: var(--color-text);
  margin: 0;
}
.dir-head-ico {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: 7px;
  border: 1px solid var(--color-line);
  background: var(--color-panel);
  color: var(--color-body);
  box-shadow: var(--shadow-xs);
  flex-shrink: 0;
}
.dir-count {
  padding: 1px 8px;
  border: 1px solid var(--color-line);
  border-radius: 999px;
  background: var(--color-panel);
  color: var(--color-muted);
  font-size: 13.5px;
  font-variant-numeric: tabular-nums;
}
.dir-filters {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
  padding: 8px;
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-panel);
  box-shadow: var(--shadow-xs);
  margin-bottom: 10px;
}
.dir-select {
  width: 100%;
  min-width: 0;
  padding: 5px 7px;
  border: 1px solid var(--color-line-strong);
  border-radius: 7px;
  background: var(--color-surface-subtle);
  color: var(--color-body);
  font: inherit;
  font-size: 13.5px;
}
.dir-select:nth-child(3) {
  grid-column: span 2;
}
.dir-filter-actions {
  grid-column: span 2;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
}
.dir-group {
  margin-top: 10px;
}
.dir-group-head {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  padding: 6px 8px;
  margin-bottom: 4px;
  border: 0;
  border-radius: 8px;
  background: rgba(15, 23, 42, 0.04);
  color: var(--color-body);
  font: inherit;
  font-size: 13.5px;
  font-weight: 600;
  text-align: left;
  cursor: pointer;
}
.dir-group-head:hover {
  background: rgba(15, 23, 42, 0.075);
  color: var(--color-text);
}
.dir-group-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dir-group-count {
  padding: 0 7px;
  border-radius: 999px;
  background: var(--color-panel);
  border: 1px solid var(--color-line);
  color: var(--color-muted);
  font-variant-numeric: tabular-nums;
  font-size: 13.5px;
  font-weight: 500;
}
.directory-row {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  width: 100%;
  min-height: 44px;
  padding: 8px 9px;
  margin-bottom: 3px;
  text-align: left;
  background: transparent;
  color: var(--color-text);
  border: 1px solid transparent;
  border-radius: 9px;
  cursor: pointer;
  font: inherit;
  transition: background 0.14s, border-color 0.14s, box-shadow 0.14s;
}
.dir-type-tile {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  margin-top: 1px;
  border-radius: 6px;
  border: 0;
  flex-shrink: 0;
}
.dir-type-tile.type-info,
.dir-type-chip.type-info {
  background: var(--color-info-soft);
  color: var(--color-info);
}
.dir-type-tile.type-ok,
.dir-type-chip.type-ok {
  background: var(--color-ok-soft);
  color: var(--color-ok);
}
.dir-type-tile.type-warn,
.dir-type-chip.type-warn {
  background: var(--color-warn-soft);
  color: var(--color-warn);
}
.dir-type-tile.type-conflict,
.dir-type-chip.type-conflict {
  background: var(--color-conflict-soft);
  color: var(--color-conflict);
}
.dir-type-tile.type-muted,
.dir-type-chip.type-muted {
  background: var(--color-surface-sunken);
  color: var(--color-body);
}
.directory-copy {
  display: grid;
  gap: 4px;
  min-width: 0;
  flex: 1;
}
.directory-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13.5px;
  line-height: 1.45;
}
.dir-mark {
  background: rgba(29, 78, 216, 0.14);
  color: inherit;
  border-radius: 3px;
  padding: 0 2px;
}
.dir-submeta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  color: var(--color-muted);
  font-size: 13.5px;
  overflow-wrap: anywhere;
}
.dir-type-chip {
  padding: 0 6px;
  border: 0;
  border-radius: 6px;
  font-size: 13.5px;
  font-weight: 500;
}
.dir-flags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 6px;
  margin-top: 1px;
}
.dir-flag {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 1px 8px;
  border-radius: 999px;
  border: 0;
  font-size: 13.5px;
  line-height: 1.4;
}
.dir-flag.tone-warn {
  background: var(--color-warn-soft);
  color: var(--color-warn);
}
.dir-flag.tone-danger {
  background: var(--color-danger-soft);
  color: var(--color-danger);
}
.dir-flag.tone-info {
  background: var(--color-info-soft);
  color: var(--color-info);
}
.dir-flag.tone-ok {
  background: var(--color-ok-soft);
  color: var(--color-ok);
}
.dir-flag.tone-muted {
  background: var(--color-surface-sunken);
  color: var(--color-muted);
}
.directory-row:hover {
  background: rgba(255, 255, 255, 0.72);
  border-color: var(--color-line);
}
.directory-row[aria-current] {
  background: var(--color-panel);
  border-color: var(--color-line-strong);
  box-shadow: var(--shadow-card);
  color: var(--color-accent);
  font-weight: 600;
}
.directory button:focus-visible {
  outline: 2px solid var(--color-accent);
  outline-offset: -2px;
}
.muted {
  font-size: 13.5px;
  color: var(--color-muted);
  margin: 10px 8px;
}
.search-scope span {
  display: block;
}
.directory-action {
  min-height: 30px;
  padding: 2px 6px;
  border: 0;
  background: transparent;
  color: var(--color-info);
  font: inherit;
  font-size: 13.5px;
  cursor: pointer;
}
.directory-action:hover {
  text-decoration: underline;
}
.directory-action.more {
  margin: 6px 8px;
}
</style>
