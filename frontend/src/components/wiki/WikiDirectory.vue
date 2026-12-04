<script setup lang="ts">
import { useWikiRequests } from './wikiRequests'
import { computed, ref, watch, onBeforeUnmount } from 'vue'
import { listWikiEntries } from '../../api/client'
import type { WikiEntry } from '../../api/types'
import WikiIcon from './WikiIcon.vue'
import { nodeIcon, nodeTypeLabel } from './wikiStatus'

const group = useWikiRequests()

const props = defineProps<{ query: string; selected: string | null }>()
const emit = defineEmits<{
  pick: [entry: WikiEntry]
  clear: []
}>()
const directory = ref<HTMLElement | null>(null)
const rows = ref<WikiEntry[]>([]),
  cursor = ref<string | null>(null),
  busy = ref(false),
  error = ref(''),
  truncated = ref(false),
  bodySearched = ref<boolean | null>(null)
let generation = 0
async function load(more = false) {
  const token = ++generation
  error.value = ''
  busy.value = true
  try {
    const r = await listWikiEntries({
      q: props.query,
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
  () => props.query,
  (_, __, onCleanup) => {
    ++generation
    rows.value = []
    cursor.value = null
    error.value = ''
    busy.value = true
    truncated.value = false
    bodySearched.value = null
    const timer = setTimeout(() => load(), props.query ? 200 : 0)
    onCleanup(() => clearTimeout(timer))
  },
  { immediate: true },
)
onBeforeUnmount(() => ++generation)

const searching = computed(() => Boolean(props.query.trim()))
const groups = computed(() => {
  const items = new Map<string, { entry: WikiEntry; icon: ReturnType<typeof nodeIcon>; type: string }[]>()
  for (const entry of rows.value) {
    const key = searching.value ? '' : entry.category || '未分类'
    const node = { node_kind: 'entry', entry }
    const row = { entry, icon: nodeIcon(node), type: nodeTypeLabel(node) }
    const group = items.get(key)
    if (group) group.push(row)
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
defineExpose({ focusResult })
</script>
<template>
  <section ref="directory" class="directory" :aria-label="searching ? '搜索结果' : '词条目录'">
    <header>
      <h2><WikiIcon name="pane-directory" :size="16" />{{ searching ? '搜索结果' : '词条目录' }}</h2>
      <span v-if="rows.length" role="status">已加载 {{ rows.length }} 条</span>
    </header>
    <p v-if="searching" class="muted search-scope">
      <span v-if="bodySearched !== null">{{ bodySearched ? '已搜索正文' : '已搜索标题、别名和分类，未搜索正文' }}</span>
      <button type="button" class="directory-action" @click="emit('clear')">清除搜索</button>
    </p>
    <p v-if="error" role="alert">
      {{ error }} <button type="button" class="directory-action" @click="load(!!cursor)">重试</button>
    </p>
    <p v-else-if="busy && !rows.length" class="muted" role="status">正在读取词条…</p>
    <p v-else-if="!rows.length" class="muted" role="status">
      {{ searching ? '没有匹配的词条' : '当前没有可见词条' }}
    </p>
    <div v-for="[category, list] in groups" :key="category">
      <h3 v-if="category">{{ category }}</h3>
      <button
        v-for="row in list"
        :key="row.entry.entry_id"
        :data-entry="row.entry.entry_id"
        :aria-current="row.entry.entry_id === selected ? 'true' : undefined"
        :aria-label="searching ? undefined : `${row.entry.title}，${row.type}`"
        :title="`${row.entry.title} · ${row.type}`"
        class="directory-row"
        type="button"
        @click="emit('pick', row.entry)"
      >
        <WikiIcon :name="row.icon" :size="16" />
        <span class="directory-copy">
          <span class="directory-title">{{ row.entry.title }}</span>
          <small v-if="searching">{{ row.type }}{{ row.entry.category ? ` · ${row.entry.category}` : '' }}</small>
        </span>
      </button>
    </div>
    <button v-if="cursor && !error" type="button" class="directory-action more" :disabled="busy" @click="load(true)">
      {{ busy ? '正在加载…' : '加载更多' }}
    </button>
    <p v-if="truncated" class="muted">目录结果已截断</p>
  </section>
</template>
<style scoped>
.directory {
  padding: 16px 12px;
}
.directory header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 8px;
}
.directory h2 {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 15px;
  margin: 0;
}
.directory header span {
  color: var(--color-muted);
  font-size: 12px;
}
.directory h3 {
  font-size: 13px;
  color: var(--color-muted);
  margin: 16px 8px 4px;
}
.directory-row {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  min-height: 44px;
  padding: 8px;
  text-align: left;
  background: transparent;
  color: var(--color-text);
  border: 0;
  border-radius: 6px;
  cursor: pointer;
  font: inherit;
}
.directory-copy {
  display: grid;
  min-width: 0;
}
.directory-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.directory-copy small {
  color: var(--color-muted);
  overflow-wrap: anywhere;
}
.directory-row:hover {
  background: var(--color-surface-subtle);
}
.directory-row[aria-current] {
  background: var(--color-info-soft);
  color: var(--color-accent);
  font-weight: 650;
}
.directory button:focus-visible {
  outline: 2px solid var(--color-accent);
  outline-offset: -2px;
}
.muted {
  font-size: 13px;
  color: var(--color-muted);
  margin: 12px 8px;
}
.search-scope span {
  display: block;
}
.directory-action {
  min-height: 36px;
  color: var(--color-info);
  font: inherit;
  cursor: pointer;
}
.directory-action.more {
  margin: 4px 8px;
}
</style>
