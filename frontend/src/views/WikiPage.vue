<script setup lang="ts">
import { provideWikiRequests } from '../components/wiki/wikiRequests'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import type { WikiEntry, WikiGraphNode, WikiGraphRelation } from '../api/types'
import WikiDirectory from '../components/wiki/WikiDirectory.vue'
import WikiPreview from '../components/wiki/WikiPreview.vue'
import WikiForceGraph from '../components/wiki/WikiForceGraph.vue'
import WikiIcon from '../components/wiki/WikiIcon.vue'
import { DEFAULT_FILTERS, type WikiFilterState, type WikiLayer } from '../components/wiki/forceLayout'
import { defineResilientAsyncComponent } from '../utils/asyncChunk'

const identityEpoch = provideWikiRequests()

const WikiEntryPage = defineResilientAsyncComponent(() => import('./WikiEntryPage.vue'), {
  label: '词条草稿',
  backTo: '/app',
})
const route = useRoute()
const router = useRouter()

const layers = {
  entries: { label: '词条', icon: 'kind-entry' },
  evidence: { label: '证据', icon: 'kind-evidence' },
  runs: { label: '运行', icon: 'kind-run' },
} as const

type Selection =
  | { kind: 'node'; id: string; entryId?: string }
  | { kind: 'relation'; id: string }

type Viewport = { x: number; y: number; k: number }
type ReaderSnapshot = {
  entry: string
  neighborhood: string
  viewport?: Viewport
}

const scalar = (value: unknown) => (typeof value === 'string' ? value : '')
const routeLayer = (): WikiLayer => {
  const layer = route.query.layer
  return layer === 'evidence' || layer === 'runs' ? layer : 'entries'
}

const workspace = ref<HTMLElement | null>(null)
const search = ref<HTMLInputElement | null>(null)
const directoryButton = ref<HTMLButtonElement | null>(null)
const directory = ref<InstanceType<typeof WikiDirectory> | null>(null)
const graph = ref<InstanceType<typeof WikiForceGraph> | null>(null)
const preview = ref<HTMLElement | null>(null)

const width = ref(1040)
const query = ref(scalar(route.query.wikiQ))
const directoryOpen = ref(query.value.length > 0)
const desktopDirectoryOpen = ref(true)
const previewOpen = ref(false)
const expanded = ref(false)
const selection = ref<Selection | null>(null)
const neighborhood = ref('')
const filters = ref<WikiFilterState>({ ...DEFAULT_FILTERS, layer: routeLayer() })
const loadedIds = ref<Set<string> | null>(null)
const readingId = computed(() => route.query.read === '1' ? scalar(route.query.select) : '')
const isDesktop = computed(() => width.value >= 1040)
const isMobile = computed(() => width.value < 660)

const selectedNodeId = computed(() => selection.value?.kind === 'node' ? selection.value.id : null)
const selectedEntryId = computed(() => selection.value?.kind === 'node' ? selection.value.entryId ?? null : null)
const selectedRelationId = computed(() => selection.value?.kind === 'relation' ? selection.value.id : null)
const selectedNode = computed(() => selectedNodeId.value ? graph.value?.getNode(selectedNodeId.value) : undefined)
const selectedRelation = computed(() => selectedRelationId.value ? graph.value?.getRelation(selectedRelationId.value) : undefined)
const selectedRelations = computed(() => selectedNodeId.value ? graph.value?.getRelations(selectedNodeId.value) ?? [] : [])
const counts = computed(() => graph.value?.getLoadedInfo())
const hasDetail = computed(() => !!(selectedEntryId.value || selectedNode.value || selectedRelation.value))
const showDetail = computed(() => previewOpen.value && hasDetail.value)
const showDirectory = computed(() => isDesktop.value ? desktopDirectoryOpen.value : directoryOpen.value && !showDetail.value)

watch(identityEpoch, () => {
  selection.value = null
  loadedIds.value = null
  previewOpen.value = false
  neighborhood.value = ''
  query.value = ''
  void router.replace({ name: 'app', query: { panel: 'wiki' } })
})

watch([selectedNodeId, selectedRelationId], () => preview.value?.scrollTo(0, 0), { flush: 'post' })

let locateOnLoad = false
let centerOnLoad = false
let pendingViewport: Viewport | undefined
let readerViewport: Viewport | undefined
let readerFromGraph = false
let readerOrigin: HTMLElement | SVGElement | null = null
let detailOrigin: HTMLElement | SVGElement | null = null
let directoryOrigin = false
let directoryEntry: string | null = null
let observer: ResizeObserver | undefined

function graphQuery() {
  return {
    panel: 'wiki',
    session: route.query.session,
    select: selectedEntryId.value || undefined,
    wikiQ: query.value || undefined,
    layer: filters.value.layer === 'entries' ? undefined : filters.value.layer,
  }
}

const graphHref = computed(() => router.resolve({ name: 'app', query: graphQuery() }).href)

function sync() {
  if (route.query.panel === 'wiki' && !readingId.value) {
    void router.replace({ name: 'app', query: graphQuery() })
  }
}

function selectFromUrl(id: string) {
  selection.value = id ? { kind: 'node', id, entryId: id } : null
  previewOpen.value = !!id
  locateOnLoad = !!id
  centerOnLoad = !!id
  if (id && loadedIds.value) graphLoaded([...loadedIds.value])
}

selectFromUrl(scalar(route.query.select))
const savedReaderView = window.history.state?.wikiViewport as ReaderSnapshot | undefined
if (readingId.value && savedReaderView?.entry === readingId.value) {
  neighborhood.value = savedReaderView.neighborhood || ''
  pendingViewport = readerViewport = savedReaderView.viewport
  centerOnLoad = !readerViewport
}

watch(() => route.fullPath, () => {
  if (route.query.panel !== 'wiki' || (readingId.value && readerFromGraph)) return
  const nextQuery = scalar(route.query.wikiQ)
  if (query.value !== nextQuery) {
    query.value = nextQuery
    if (nextQuery) openDirectory()
  }
  if (filters.value.layer !== routeLayer()) setFilters({ ...filters.value, layer: routeLayer() }, false)
  const id = scalar(route.query.select)
  if (readingId.value || id !== (selectedEntryId.value ?? '')) selectFromUrl(id)
})

function setFilters(next: WikiFilterState, updateUrl = true) {
  if (next.layer !== filters.value.layer) {
    loadedIds.value = null
    pendingViewport = undefined
    centerOnLoad = false
    locateOnLoad = false
  }
  filters.value = next
  if (updateUrl) sync()
}

function openDirectory() {
  desktopDirectoryOpen.value = true
  directoryOpen.value = true
}

function toggleDirectory() {
  if (showDirectory.value) {
    if (isDesktop.value) desktopDirectoryOpen.value = false
    directoryOpen.value = false
  } else {
    if (!isDesktop.value) previewOpen.value = false
    openDirectory()
  }
}

function showGraph() {
  directoryOpen.value = false
  previewOpen.value = false
  void nextTick(() => graph.value?.focusNode(selectedNodeId.value))
}

function find(value: string) {
  query.value = value
  openDirectory()
  if (!isDesktop.value) previewOpen.value = false
  if (readingId.value) {
    void router.replace({ name: 'app', query: graphQuery() })
  } else {
    sync()
  }
}

function activeControl() {
  const element = document.activeElement
  return element instanceof HTMLElement || element instanceof SVGElement ? element : null
}

function openPreview(fromDirectory = false, entryId: string | null = null) {
  if (!showDetail.value || fromDirectory) {
    detailOrigin = activeControl()
    directoryOrigin = fromDirectory
    directoryEntry = entryId
    expanded.value = false
  }
  previewOpen.value = true
  if (!isDesktop.value) {
    void nextTick(() => preview.value?.querySelector<HTMLButtonElement>('.close-preview')?.focus({ preventScroll: true }))
  }
}

function ensureVisible(center = false) {
  void nextTick(() => {
    if (readingId.value || !showDetail.value || !selectedNodeId.value || expanded.value) return
    const bottomInset = isMobile.value ? preview.value?.clientHeight ?? 0 : 0
    if (center) graph.value?.centerSelected()
    graph.value?.ensureSelectedVisible(0, bottomInset)
  })
}

function enterNeighborhood(id: string) {
  neighborhood.value = id
  loadedIds.value = null
  centerOnLoad = true
}

function pickResult(entry: WikiEntry) {
  openPreview(true, entry.entry_id)
  selection.value = { kind: 'node', id: entry.entry_id, entryId: entry.entry_id }
  if (filters.value.layer !== 'entries') {
    setFilters({ ...filters.value, layer: 'entries' }, false)
  }
  locateOnLoad = true
  centerOnLoad = true
  if (loadedIds.value) graphLoaded([...loadedIds.value])
  sync()
}

function pickNode(node: WikiGraphNode) {
  openPreview()
  locateOnLoad = false
  centerOnLoad = false
  selection.value = { kind: 'node', id: node.node_id, entryId: node.entry?.entry_id }
  sync()
  ensureVisible()
}

function pickRelation(relation: WikiGraphRelation) {
  openPreview()
  locateOnLoad = false
  centerOnLoad = false
  selection.value = { kind: 'relation', id: relation.relation_id }
  sync()
}

function getNode(id: string) {
  return graph.value?.getNode(id)
}

function pickEndpoint(id: string) {
  const node = getNode(id)
  if (node) pickNode(node)
}

function graphLoaded(ids: string[]) {
  loadedIds.value = new Set(ids)
  if (pendingViewport) {
    graph.value?.restoreViewport(pendingViewport)
    pendingViewport = undefined
  }
  const current = selection.value
  if (!current) return
  if (current.kind === 'relation') {
    if (!graph.value?.getRelation(current.id)) clearSelection()
    return
  }
  if (!loadedIds.value.has(current.id)) {
    if (locateOnLoad && current.entryId) {
      if (filters.value.layer === 'entries' && neighborhood.value !== current.entryId) enterNeighborhood(current.entryId)
    } else if (!(current.entryId && neighborhood.value === current.entryId)) {
      clearSelection()
    }
    return
  }
  locateOnLoad = false
  ensureVisible(centerOnLoad)
  centerOnLoad = false
}

function range() {
  neighborhood.value = ''
  loadedIds.value = null
  locateOnLoad = false
  centerOnLoad = false
  void nextTick(() => graph.value?.focusNode())
}

function clearSelection() {
  previewOpen.value = false
  selection.value = null
  sync()
}

function closePreview() {
  previewOpen.value = false
  expanded.value = false
  if (directoryOrigin) openDirectory()
  else if (!isDesktop.value) directoryOpen.value = false
  void nextTick(() => {
    if (directoryOrigin && directory.value?.focusResult(directoryEntry)) return
    if (detailOrigin?.isConnected && detailOrigin !== document.body && detailOrigin.getClientRects().length) {
      detailOrigin.focus({ preventScroll: true })
    } else {
      graph.value?.focusNode(selectedNodeId.value)
    }
  })
}

function dismissGraph() {
  if (showDetail.value) closePreview()
  else if (showDirectory.value && !isDesktop.value) {
    directoryOpen.value = false
    directoryButton.value?.focus()
  } else clearSelection()
}

function onEscape(event: KeyboardEvent) {
  if (event.defaultPrevented || readingId.value) return
  if (graph.value?.closeToolPanel()) {
    event.preventDefault()
    return
  }
  if (showDetail.value) {
    event.preventDefault()
    closePreview()
  } else if (!isDesktop.value && showDirectory.value) {
    event.preventDefault()
    directoryOpen.value = false
    directoryButton.value?.focus()
  }
}

function searchShortcut(event: KeyboardEvent) {
  if (event.defaultPrevented || event.key !== '/' || event.metaKey || event.ctrlKey || event.altKey) return
  if (event.target instanceof Element && event.target.closest('input, textarea, select, [contenteditable]')) return
  event.preventDefault()
  search.value?.focus()
}

function open(id: string, revision = '') {
  if (!readingId.value) {
    readerFromGraph = true
    const node = getNode(id)
    if (node && id !== selectedEntryId.value) pickNode(node)
    readerViewport = graph.value?.getViewport()
    readerOrigin = activeControl()
  }
  const target = {
    name: 'app',
    query: { ...graphQuery(), select: id, read: '1', revision: revision || undefined },
  }
  if (readingId.value) void router.replace(target)
  else {
    const wikiViewport: ReaderSnapshot = { entry: id, neighborhood: neighborhood.value, viewport: readerViewport }
    // Commit the graph URL before pushing the reader so browser Back restores the selection.
    void router.replace({ name: 'app', query: graphQuery() })
      .then(() => router.push({ ...target, state: { wikiViewport } }))
  }
}

function closeReader() {
  const target = { name: 'app', query: graphQuery() }
  if (window.history.state?.back === router.resolve(target).fullPath) router.back()
  else void router.replace(target)
}

function changeVersion(revision: string) {
  void router.replace({ query: { ...route.query, revision: revision || undefined } })
}

watch(readingId, async (id, previous) => {
  if (id || !previous || route.query.panel !== 'wiki') return
  readerFromGraph = false
  const viewport = readerViewport
  readerViewport = undefined
  await nextTick()
  if (viewport) graph.value?.restoreViewport(viewport)
  else ensureVisible(true)
  if (document.activeElement === search.value) return
  if (readerOrigin?.isConnected && readerOrigin !== document.body && readerOrigin.getClientRects().length) {
    readerOrigin.focus({ preventScroll: true })
  }
  else if (showDetail.value) preview.value?.querySelector<HTMLButtonElement>('.close-preview')?.focus({ preventScroll: true })
  else graph.value?.focusNode(selectedNodeId.value)
  readerOrigin = null
})

onMounted(() => {
  if (!workspace.value) return
  width.value = workspace.value.clientWidth
  observer = new ResizeObserver(([entry]) => {
    width.value = entry.contentRect.width
    ensureVisible()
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
        <h1>知识图谱</h1>
        <nav v-if="!readingId" class="pane-nav" aria-label="工作区视图">
          <button
            ref="directoryButton"
            type="button"
            :aria-expanded="showDirectory"
            aria-controls="wiki-directory"
            @click="toggleDirectory"
          ><WikiIcon name="pane-directory" />目录</button>
          <button
            type="button"
            :aria-pressed="!showDetail && (!showDirectory || isDesktop)"
            @click="showGraph"
          ><WikiIcon name="pane-graph" />关系图</button>
          <button
            v-if="hasDetail"
            type="button"
            :aria-expanded="showDetail"
            aria-controls="wiki-preview"
            @click="showDetail ? closePreview() : (openPreview(), ensureVisible())"
          ><WikiIcon name="pane-preview" />预览</button>
        </nav>
        <label class="wiki-search">
          <WikiIcon name="search" :size="16" />
          <input
            ref="search"
            type="search"
            placeholder="搜索词条"
            aria-label="搜索词条"
            :value="query"
            @input="find(($event.target as HTMLInputElement).value)"
          />
        </label>
      </header>

      <div class="wiki-panes" :class="{ 'has-directory': showDirectory, 'has-detail': showDetail, 'is-reading': readingId }">
        <aside id="wiki-directory" v-show="showDirectory" class="wiki-directory" :inert="!!readingId">
          <WikiDirectory ref="directory" :query="query" :selected="selectedEntryId" @pick="pickResult" @clear="find('')" />
        </aside>

        <section class="wiki-canvas" :inert="!!readingId || (isMobile && showDirectory)" aria-label="关系图">
          <header class="canvas-header">
            <nav class="layers" aria-label="关系图层">
              <button
                v-for="(layer, key) in layers"
                :key="key"
                type="button"
                :aria-pressed="filters.layer === key"
                @click="setFilters({ ...filters, layer: key })"
              ><WikiIcon :name="layer.icon" :size="14" />{{ layer.label }}</button>
            </nav>
            <button v-if="neighborhood" class="range-return" type="button" @click="range">返回范围图</button>
            <span v-if="counts" class="graph-counts">
              {{ neighborhood ? '词条邻域' : '当前授权范围图' }} · 已加载 {{ counts.nodes }} 个节点 · {{ counts.relations }} 条关系
            </span>
          </header>
          <WikiForceGraph
            ref="graph"
            height="100%"
            :neighborhood="neighborhood"
            :selected-entry-id="selectedNodeId"
            :active-relation="selectedRelationId"
            :filters="filters"
            @update:filters="setFilters"
            @loaded="graphLoaded"
            @pick-node="pickNode"
            @pick-relation="pickRelation"
            @focus-search="search?.focus()"
            @dismiss="dismissGraph"
            @open-entry="open"
          />
        </section>

        <aside v-if="hasDetail" id="wiki-preview" ref="preview" v-show="showDetail"
          class="wiki-preview" :class="{ expanded }" :inert="!!readingId">
          <WikiPreview
            :id="selectedEntryId"
            :node="selectedNode"
            :relation="selectedRelation"
            :relations="selectedRelations"
            :node-at="getNode"
            @open="open"
            @close="closePreview"
            @pick-node="pickEndpoint"
            @pick-relation="pickRelation"
          >
            <template #controls>
              <button v-if="isMobile" class="expand-preview" type="button" :aria-expanded="expanded"
                @click="expanded = !expanded; ensureVisible()"
              >{{ expanded ? '缩小预览' : '展开预览' }}</button>
            </template>
          </WikiPreview>
        </aside>

        <section v-if="readingId" class="wiki-reader" aria-label="词条全文">
          <WikiEntryPage :id="readingId" :fixed-revision="scalar(route.query.revision)" :graph-href="graphHref"
            @back="closeReader" @read="open" @version="changeVersion" />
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
.wiki-top,
.pane-nav,
.canvas-header,
.layers {
  display: flex;
  align-items: center;
  flex-shrink: 0;
}
.wiki-top {
  gap: 8px 14px;
  flex-wrap: wrap;
  min-height: var(--topbar-h);
  padding: 8px var(--page-pad-x);
  background: rgba(255, 255, 255, 0.94);
  backdrop-filter: blur(12px);
  border-bottom: 1px solid var(--color-line);
}
.wiki-top h1 {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  letter-spacing: -0.01em;
  line-height: 1.25;
}
.wiki-back,
.range-return {
  color: var(--color-muted);
  text-decoration: none;
  white-space: nowrap;
  font-size: 13.5px;
}
.wiki-back:hover,
.range-return:hover {
  color: var(--color-accent);
}
.wiki-search {
  display: flex;
  align-items: center;
  gap: 8px;
  width: clamp(160px, 27cqi, 330px);
  min-width: 0;
  min-height: 36px;
  margin-left: auto;
  padding: 0 11px;
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-panel);
  color: var(--color-muted);
  box-shadow: var(--shadow-xs);
  transition: border-color 0.15s, box-shadow 0.15s;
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
  border-color: var(--color-accent);
  box-shadow: 0 0 0 3px var(--color-accent-soft);
}
.pane-nav {
  gap: 3px;
  padding: 3px;
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-surface-subtle);
}
.pane-nav button,
.layers button,
.range-return,
.expand-preview {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  min-height: 30px;
  padding: 3px 10px;
  border: 1px solid transparent;
  border-radius: 7px;
  background: transparent;
  color: var(--color-body);
  font: inherit;
  font-size: 13.5px;
  cursor: pointer;
  transition: color 0.15s, background 0.15s, border-color 0.15s, box-shadow 0.15s;
}
.pane-nav button:hover,
.layers button:hover,
.expand-preview:hover {
  color: var(--color-text);
  background: rgba(15, 23, 42, 0.05);
}
.pane-nav [aria-pressed='true'],
.pane-nav [aria-expanded='true'],
.layers [aria-pressed='true'] {
  border-color: var(--color-line);
  color: var(--color-accent);
  background: var(--color-panel);
  font-weight: 600;
  box-shadow: var(--shadow-xs);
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
  background: var(--color-surface-subtle);
}
.wiki-preview {
  min-width: 0;
  min-height: 0;
  overflow: auto;
  overscroll-behavior: contain;
  background: var(--color-panel);
  box-shadow: -4px 0 16px rgba(15, 23, 42, 0.04);
}
.wiki-canvas {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
  background: var(--color-panel);
}
.canvas-header {
  flex-wrap: wrap;
  gap: 6px 10px;
  padding: 7px 14px;
  background: var(--color-surface-subtle);
  border-bottom: 1px solid var(--color-line);
}
.layers {
  gap: 4px;
}
.graph-counts {
  margin-left: auto;
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  font-size: 13px;
  color: var(--color-body);
  padding: 2px 10px;
  border-radius: 999px;
  border: 1px solid var(--color-line);
  background: var(--color-panel);
  white-space: nowrap;
}
.wiki-canvas :deep(.wg-shell) {
  flex: 1;
  min-height: 0;
}
.wiki-reader {
  position: absolute;
  z-index: 8;
  inset: 0;
  min-width: 0;
  min-height: 0;
  background: var(--color-panel);
}
.is-reading > :is(.wiki-canvas, .wiki-preview, .wiki-directory) {
  visibility: hidden;
}
@container wiki (min-width: 1040px) {
  .wiki-panes.has-directory {
    grid-template-columns: clamp(220px, 20cqi, 272px) minmax(0, 1fr);
  }
  .wiki-panes.has-detail {
    grid-template-columns: minmax(0, 1fr) clamp(320px, 27cqi, 400px);
  }
  .wiki-panes.has-directory.has-detail {
    grid-template-columns: clamp(220px, 20cqi, 272px) minmax(0, 1fr) clamp(320px, 27cqi, 400px);
  }
  .wiki-directory { border-right: 1px solid var(--color-line); }
  .wiki-preview { border-left: 1px solid var(--color-line); }
}
@container wiki (min-width: 660px) and (max-width: 1039.99px) {
  .wiki-panes:is(.has-directory, .has-detail) {
    grid-template-columns: minmax(0, 1fr) clamp(300px, 42cqi, 400px);
  }
  .wiki-canvas { grid-column: 1; grid-row: 1; }
  .wiki-directory,
  .wiki-preview {
    grid-column: 2;
    grid-row: 1;
    border-left: 1px solid var(--color-line);
  }
}
@container wiki (max-width: 659.99px) {
  .wiki-top { gap: 8px; }
  .wiki-top h1 { font-size: 14px; white-space: nowrap; }
  .wiki-search { width: clamp(96px, 34cqi, 200px); padding: 0 8px; }
  .pane-nav { padding-inline: 8px; }
  .pane-nav button,
  .layers button { min-height: 40px; }
  .canvas-header { gap: 4px 8px; padding: 6px 8px; }
  .graph-counts { font-size: 11px; }
  .wiki-directory,
  .wiki-preview {
    position: absolute;
    z-index: 5;
  }
  .wiki-directory { inset: 0; }
  .wiki-preview {
    inset: auto 0 0;
    width: auto;
    height: 52%;
    border: 1px solid var(--color-line);
    border-bottom: 0;
    border-radius: 14px 14px 0 0;
    box-shadow: 0 -8px 24px #11182720;
  }
  .wiki-preview.expanded { height: 90%; }
  .expand-preview { font-size: 13px; }
}
@media (max-width: 768px) {
  .wiki-top { padding-left: 52px; }
}
</style>
