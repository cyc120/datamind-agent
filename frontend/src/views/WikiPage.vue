<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import type { WikiEntry } from '../api/types'
import AppIcon from '../components/ui/AppIcon.vue'
import WikiDirectory from '../components/wiki/WikiDirectory.vue'
import WikiIcon from '../components/wiki/WikiIcon.vue'
import WikiOverview from '../components/wiki/WikiOverview.vue'
import { provideWikiRequests } from '../components/wiki/wikiRequests'
import { defineResilientAsyncComponent } from '../utils/asyncChunk'

const identityEpoch = provideWikiRequests()

const WikiEntryPage = defineResilientAsyncComponent(() => import('./WikiEntryPage.vue'), {
  label: '词条正文',
  backTo: '/app',
})

const route = useRoute()
const router = useRouter()

const emit = defineEmits<{
  'ask-about': [prompt: string]
}>()

const scalar = (value: unknown) => (typeof value === 'string' ? value : '')

const workspace = ref<HTMLElement | null>(null)
const search = ref<HTMLInputElement | null>(null)
const directoryButton = ref<HTMLButtonElement | null>(null)
const directory = ref<InstanceType<typeof WikiDirectory> | null>(null)

const width = ref(1040)
const query = ref(scalar(route.query.wikiQ))
const selectedEntryId = ref(scalar(route.query.select))
const fixedRevision = computed(() => scalar(route.query.revision))
const desktopDirectoryOpen = ref(true)
const mobileDirectoryOpen = ref(false)
const overviewReloadKey = ref(0)
const trail = ref<Array<{ id: string; title: string }>>([])

const isDesktop = computed(() => width.value >= 1040)
const showDirectory = computed(() => (isDesktop.value ? desktopDirectoryOpen.value : mobileDirectoryOpen.value))

let observer: ResizeObserver | undefined

function buildQuery(overrides: Partial<{ select: string; revision: string; wikiQ: string }> = {}) {
  const select = overrides.select !== undefined ? overrides.select : selectedEntryId.value
  const revision = overrides.revision !== undefined ? overrides.revision : fixedRevision.value
  const wikiQ = overrides.wikiQ !== undefined ? overrides.wikiQ : query.value
  return {
    panel: 'wiki',
    session: route.query.session,
    select: select || undefined,
    revision: select && revision ? revision : undefined,
    wikiQ: wikiQ || undefined,
  }
}

const overviewHref = computed(() =>
  router.resolve({ name: 'app', query: buildQuery({ select: '', revision: '' }) }).href,
)

function pushTrail(id: string, title?: string) {
  if (!id) {
    trail.value = []
    return
  }
  const label = title?.trim() || id
  const idx = trail.value.findIndex((item) => item.id === id)
  if (idx >= 0) {
    trail.value = trail.value.slice(0, idx + 1).map((item, i) =>
      i === idx && title?.trim() ? { ...item, title: title.trim() } : item,
    )
  } else {
    trail.value = [...trail.value.slice(-5), { id, title: label }]
  }
}

if (selectedEntryId.value) {
  pushTrail(selectedEntryId.value)
}

watch(identityEpoch, () => {
  selectedEntryId.value = ''
  trail.value = []
  query.value = ''
  overviewReloadKey.value += 1
  void router.replace({ name: 'app', query: { panel: 'wiki' } })
})

watch(
  () => route.fullPath,
  () => {
    if (route.query.panel !== 'wiki') return
    const nextQ = scalar(route.query.wikiQ)
    if (query.value !== nextQ) query.value = nextQ
    const nextSelect = scalar(route.query.select)
    if (selectedEntryId.value !== nextSelect) {
      selectedEntryId.value = nextSelect
      if (nextSelect) pushTrail(nextSelect)
      else trail.value = []
    }
  },
)

function toggleDirectory() {
  if (isDesktop.value) desktopDirectoryOpen.value = !desktopDirectoryOpen.value
  else mobileDirectoryOpen.value = !mobileDirectoryOpen.value
}

function find(value: string) {
  query.value = value
  if (value && !isDesktop.value) mobileDirectoryOpen.value = true
  void router.replace({ name: 'app', query: buildQuery({ wikiQ: value }) })
}

function pickEntry(entry: WikiEntry) {
  selectedEntryId.value = entry.entry_id
  pushTrail(entry.entry_id, entry.title)
  if (!isDesktop.value) mobileDirectoryOpen.value = false
  void router.push({ name: 'app', query: buildQuery({ select: entry.entry_id, revision: '' }) })
}

function openEntryById(id: string, revision = '') {
  if (!id) return
  selectedEntryId.value = id
  pushTrail(id)
  if (!isDesktop.value) mobileDirectoryOpen.value = false
  void router.push({ name: 'app', query: buildQuery({ select: id, revision }) })
}

function openOverview() {
  selectedEntryId.value = ''
  trail.value = []
  void router.push({ name: 'app', query: buildQuery({ select: '', revision: '' }) })
}

function changeVersion(revision: string) {
  void router.replace({ name: 'app', query: buildQuery({ revision }) })
}

function updateTrailTitle(payload: { id: string; title: string }) {
  if (!payload.id || !payload.title) return
  if (trail.value.some((item) => item.id === payload.id)) {
    trail.value = trail.value.map((item) =>
      item.id === payload.id ? { ...item, title: payload.title } : item,
    )
  } else if (selectedEntryId.value === payload.id) {
    pushTrail(payload.id, payload.title)
  }
}

function onEntryMutated() {
  overviewReloadKey.value += 1
  directory.value?.refresh()
}

function askInChat(prompt: string) {
  emit('ask-about', prompt)
}

function onEscape(event: KeyboardEvent) {
  if (event.defaultPrevented) return
  if (!isDesktop.value && mobileDirectoryOpen.value) {
    event.preventDefault()
    mobileDirectoryOpen.value = false
    directoryButton.value?.focus()
  }
}

function searchShortcut(event: KeyboardEvent) {
  if (event.defaultPrevented || event.key !== '/' || event.metaKey || event.ctrlKey || event.altKey) return
  if (event.target instanceof Element && event.target.closest('input, textarea, select, [contenteditable]')) return
  event.preventDefault()
  search.value?.focus()
}

onMounted(() => {
  if (!workspace.value) return
  width.value = workspace.value.clientWidth
  observer = new ResizeObserver(([entry]) => {
    width.value = entry.contentRect.width
  })
  observer.observe(workspace.value)
})
onBeforeUnmount(() => observer?.disconnect())
</script>

<template>
  <div ref="workspace" class="wiki-work" data-testid="wiki-page" @keydown="searchShortcut" @keydown.esc="onEscape">
    <main :key="identityEpoch" class="wiki-main">
      <header class="wiki-top">
        <RouterLink class="wiki-back" :to="{ path: '/app', query: { session: route.query.session } }">
          ← 工作台
        </RouterLink>
        <div class="wiki-brand">
          <span class="wiki-brand-ico" aria-hidden="true"><AppIcon name="wiki" :size="16" /></span>
          <h1>知识库</h1>
        </div>

        <button
          ref="directoryButton"
          type="button"
          class="dir-toggle"
          :aria-expanded="showDirectory"
          aria-controls="wiki-directory"
          @click="toggleDirectory"
        ><WikiIcon name="pane-directory" :size="16" />目录</button>

        <nav v-if="selectedEntryId" class="wiki-trail" aria-label="浏览路径" data-testid="wiki-breadcrumb">
          <ol>
            <li>
              <button type="button" class="trail-btn" @click="openOverview">知识库概览</button>
            </li>
            <li v-for="(item, idx) in trail" :key="item.id">
              <span class="trail-sep" aria-hidden="true">/</span>
              <button
                v-if="idx < trail.length - 1"
                type="button"
                class="trail-btn"
                @click="openEntryById(item.id)"
              >{{ item.title }}</button>
              <span v-else class="trail-cur">{{ item.title }}</span>
            </li>
          </ol>
        </nav>

        <label class="wiki-search">
          <WikiIcon name="search" :size="16" />
          <input
            ref="search"
            type="search"
            placeholder="搜索词条（/）"
            aria-label="搜索词条"
            :value="query"
            @input="find(($event.target as HTMLInputElement).value)"
          />
        </label>
      </header>

      <div class="wiki-panes" :class="{ 'has-directory': showDirectory }">
        <aside id="wiki-directory" v-show="showDirectory" class="wiki-directory">
          <WikiDirectory
            ref="directory"
            :query="query"
            :selected="selectedEntryId || null"
            @pick="pickEntry"
            @clear="find('')"
          />
        </aside>

        <section class="wiki-stage" aria-label="知识库内容区">
          <WikiEntryPage
            v-if="selectedEntryId"
            :id="selectedEntryId"
            :fixed-revision="fixedRevision"
            :graph-href="overviewHref"
            embedded
            @back="openOverview"
            @read="openEntryById"
            @version="changeVersion"
            @mutated="onEntryMutated"
            @ask-about="askInChat"
            @title-loaded="updateTrailTitle"
          />
          <WikiOverview
            v-else
            :query="query"
            :reload-key="overviewReloadKey"
            @select-entry="pickEntry"
            @ask-about="askInChat"
            @clear-search="find('')"
          />
        </section>
      </div>
    </main>
  </div>
</template>

<style scoped>
.wiki-work {
  container: wiki / inline-size;
  flex: 1;
  min-width: 0;
  height: 100%;
  display: flex;
  color: var(--color-text);
  background: var(--color-void);
}
.wiki-main {
  flex: 1;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.wiki-top {
  display: flex;
  align-items: center;
  flex-shrink: 0;
  gap: 8px 14px;
  flex-wrap: wrap;
  min-height: var(--topbar-h);
  padding: 8px var(--page-pad-x);
  background: rgba(255, 255, 255, 0.95);
  backdrop-filter: blur(12px);
  border-bottom: 1px solid var(--color-line);
}
.wiki-brand {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.wiki-brand-ico {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 8px;
  border: 0;
  background: var(--color-info-soft);
  color: var(--color-info);
  flex-shrink: 0;
}
.wiki-top h1 {
  margin: 0;
  font-size: 16px;
  font-weight: 650;
  letter-spacing: -0.01em;
}
.wiki-back {
  display: inline-flex;
  align-items: center;
  padding: 4px 10px;
  border: 1px solid var(--color-line);
  border-radius: 8px;
  background: var(--color-surface-subtle);
  color: var(--color-body);
  text-decoration: none;
  white-space: nowrap;
  font-size: 13.5px;
  transition: border-color 0.15s, color 0.15s, background 0.15s;
}
.wiki-back:hover {
  border-color: var(--color-line-strong);
  background: var(--color-panel);
  color: var(--color-accent);
}
.dir-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 34px;
  padding: 4px 11px;
  border: 1px solid var(--color-line);
  border-radius: 8px;
  background: var(--color-panel);
  color: var(--color-body);
  font: inherit;
  font-size: 13.5px;
  cursor: pointer;
}
.dir-toggle[aria-expanded='true'] {
  background: var(--color-surface-subtle);
  border-color: var(--color-line-strong);
  color: var(--color-text);
  font-weight: 600;
}
.wiki-trail ol {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 2px;
  list-style: none;
  margin: 0;
  padding: 0;
}
.wiki-trail li {
  display: inline-flex;
  align-items: center;
  gap: 3px;
}
.trail-btn {
  padding: 2px 7px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--color-muted);
  font: inherit;
  font-size: 13.5px;
  cursor: pointer;
  max-width: 180px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.trail-btn:hover {
  background: var(--color-surface-subtle);
  color: var(--color-accent);
}
.trail-sep {
  color: var(--color-muted);
  font-size: 13.5px;
}
.trail-cur {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--color-text);
  max-width: 220px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.wiki-search {
  display: flex;
  align-items: center;
  gap: 8px;
  width: clamp(160px, 26cqi, 320px);
  min-width: 0;
  min-height: 36px;
  margin-left: auto;
  padding: 0 11px;
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-panel);
  color: var(--color-muted);
  box-shadow: var(--shadow-xs);
}
.wiki-search input {
  width: 100%;
  min-width: 0;
  border: 0;
  outline: 0;
  background: transparent;
  font: inherit;
  font-size: 13.5px;
  color: var(--color-text);
}
.wiki-search:focus-within {
  border-color: var(--color-line-strong);
  box-shadow: var(--shadow-card);
}
.wiki-panes {
  position: relative;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  grid-template-rows: minmax(0, 1fr);
  flex: 1;
  min-height: 0;
}
.wiki-directory {
  min-width: 0;
  min-height: 0;
  overflow: auto;
  overscroll-behavior: contain;
  background: var(--color-ink);
}
.wiki-stage {
  min-width: 0;
  min-height: 0;
  overflow: auto;
  background: var(--color-surface-subtle);
}
@container wiki (min-width: 1040px) {
  .wiki-panes.has-directory {
    grid-template-columns: clamp(256px, 23cqi, 310px) minmax(0, 1fr);
  }
  .wiki-directory {
    border-right: 1px solid var(--color-line-strong);
  }
}
@container wiki (max-width: 1039.99px) {
  .wiki-directory {
    position: absolute;
    inset: 0 auto 0 0;
    z-index: 12;
    width: min(300px, 86vw);
    border-right: 1px solid var(--color-line);
    box-shadow: 8px 0 28px rgba(15, 23, 42, 0.14);
  }
}
@media (max-width: 768px) {
  .wiki-top {
    padding-left: 52px;
  }
}
</style>
