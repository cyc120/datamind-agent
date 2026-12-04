<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import SideNav from '../components/SideNav.vue'

withDefaults(defineProps<{ embedded?: boolean }>(), { embedded: false })
import {
  drawingEntities,
  drawingFeatures,
  drawingVersions,
  featureReviews,
  getDrawing,
  listDrawingSources,
  listDrawings,
  me,
  registerDrawing,
  submitFeatureReview,
} from '../api/client'
import type {
  AuthMe,
  CadAssociationState,
  DrawingDetail,
  DrawingEntitiesResult,
  DrawingFeatureReview,
  DrawingFeatureReviewInput,
  DrawingFeaturesResult,
  DrawingRegistrationInput,
  DrawingSourceEntry,
  DrawingVersion,
  DrawingVersionList,
  FactDecision,
  FeatureReviewHistory,
} from '../api/types'
import CadEntityTable from '../components/cad/CadEntityTable.vue'
import CadErrorNote from '../components/cad/CadErrorNote.vue'
import CadMachineExtraction from '../components/cad/CadMachineExtraction.vue'
import CadRegisterForm from '../components/cad/CadRegisterForm.vue'
import CadReviewPanel from '../components/cad/CadReviewPanel.vue'
import CadViewer from '../components/cad/CadViewer.vue'
import {
  CONFLICT_NOTE,
  cadError,
  forgetAllRequestIds,
  forgetRequestId,
  isCadConflict,
  orDash,
  provenanceText,
  shortHash,
  stableRequestId,
} from '../components/cad/cadCopy'
import type { CadErrorView } from '../components/cad/cadCopy'

/**
 * 图纸与实体（/cad）。
 *
 * 数据来源（全部为真实后端接口，见 datamind/api.py）：
 *   GET  /v1/drawings                        资产列表（每份只列当前版本）
 *   GET  /v1/drawings/{id}/versions          版本历史 + current_version
 *   GET  /v1/drawings/{id}[?version=N]       版本详情（来源快照 + 业务身份）
 *   GET  /v1/drawings/{id}/entities          图元 + 视图
 *   GET  /v1/drawings/{id}/features          机器要素 + inspection_gate + review_gate + association_reviews
 *   GET  /v1/drawings/{id}/features/{fid}/reviews
 *   POST /v1/drawings/{id}/features/{fid}/reviews   （reviewer）
 *   GET  /v1/drawings/sources | POST /v1/drawings   （admin）
 *
 * ★ 本屏唯一不能出错的事 ★
 * `drawingFeatures()` 同时返回**两份**互不相同的东西：
 *   - `features[]`：原始抽取。它的 `association_status` 是**机器**判定，落库即冻结，
 *     人工复核**不会**改变它；
 *   - `review_gate` + `association_reviews[]`：叠加**人工**复核后的门槛与决策。
 * 因此本页把两者放进两个独立组件、两个独立小节，标题各自写明来源，绝不合并。
 * 把 `features[].association_status` 当成人做出的结论，就是在伪造决定责任人。
 */
const router = useRouter()

/* ── 身份（角色决定哪些入口可用；不依赖登录的读接口也要如实说明 401）────── */
const identity = ref<AuthMe | null>(null)
const identityLoaded = ref(false)
const identityError = ref<CadErrorView | null>(null)

/* ── 资产列表 ─────────────────────────────────────────────────────────── */
const drawings = ref<DrawingVersion[]>([])
const drawingsLoading = ref(false)
const drawingsError = ref<CadErrorView | null>(null)
const selectedDocId = ref<string | null>(null)

/* ── 版本选择器 ───────────────────────────────────────────────────────── */
const versionList = ref<DrawingVersionList | null>(null)
const versionsLoading = ref(false)
const versionsError = ref<CadErrorView | null>(null)
/** null = 读当前版本；数字 = 读指定历史版本（只读） */
const viewVersion = ref<number | null>(null)

/* ── 版本内容（三块各自报错，互不清空）──────────────────────────────────── */
const detail = ref<DrawingDetail | null>(null)
const detailError = ref<CadErrorView | null>(null)
const featuresData = ref<DrawingFeaturesResult | null>(null)
const featuresError = ref<CadErrorView | null>(null)
const entitiesData = ref<DrawingEntitiesResult | null>(null)
const entitiesError = ref<CadErrorView | null>(null)
const versionLoading = ref(false)

/* ── 人工关联复核 ─────────────────────────────────────────────────────── */
const selectedFeatureId = ref<string | null>(null)
const history = ref<FeatureReviewHistory | null>(null)
const historyLoading = ref(false)
const historyError = ref<CadErrorView | null>(null)
const reviewSubmitting = ref(false)
const reviewError = ref<CadErrorView | null>(null)
const reviewNotice = ref('')
const reviewFormKey = ref(0)

/* ── 管理员登记 ───────────────────────────────────────────────────────── */
const sources = ref<DrawingSourceEntry[]>([])
const sourcesLoading = ref(false)
const sourcesError = ref<CadErrorView | null>(null)
const registerSubmitting = ref(false)
const registerError = ref<CadErrorView | null>(null)
const registerNotice = ref('')
const registerFormKey = ref(0)

/* ── 409 冲突提示（可恢复：指纹过期或 request_id 复用）──────────────────── */
const conflictNotice = ref<CadErrorView | null>(null)
let conflictDepth = 0

/* ── 身份派生 ─────────────────────────────────────────────────────────── */
const roles = computed<string[]>(() => {
  const raw = identity.value?.user?.roles
  return Array.isArray(raw) ? raw.map(String) : []
})
const rolesText = computed(() => roles.value.join(' / '))
const identityResolved = computed(() => identityLoaded.value && identity.value != null)
const anonymous = computed(() => identityResolved.value && identity.value?.user == null)
/** admin 通过一切角色闸门（后端 auth.current 的语义），所以 admin 也能复核。 */
const canReview = computed(() => roles.value.includes('reviewer') || roles.value.includes('admin'))
const canRegister = computed(() => roles.value.includes('admin'))

/* ── 版本派生 ─────────────────────────────────────────────────────────── */
const versions = computed<DrawingVersion[]>(() =>
  [...(versionList.value?.versions ?? [])].sort((a, b) => a.document_version - b.document_version),
)
const currentVersion = computed(() => versionList.value?.current_version ?? null)
const chainEntry = computed<DrawingVersion | null>(
  () => versions.value.find((v) => v.document_version === currentVersion.value) ?? null,
)
const loadedVersion = computed(() => featuresData.value?.version ?? detail.value?.version ?? null)
const loadedVersionNumber = computed(() => loadedVersion.value?.document_version ?? null)
const readOnlyVersion = computed(
  () =>
    loadedVersionNumber.value != null &&
    currentVersion.value != null &&
    loadedVersionNumber.value !== currentVersion.value,
)
const versionLabel = computed(() =>
  loadedVersion.value ? `v${loadedVersion.value.document_version}${readOnlyVersion.value ? '（历史版本·只读）' : '（当前版本）'}` : '',
)

const features = computed(() => featuresData.value?.features ?? [])
const associationReviews = computed<CadAssociationState[]>(() => featuresData.value?.association_reviews ?? [])
const selectedFeature = computed(
  () => features.value.find((f) => f.feature_id === selectedFeatureId.value) ?? null,
)
const associationState = computed(
  () => associationReviews.value.find((s) => s.feature_id === selectedFeatureId.value) ?? null,
)
const historyReviews = computed<DrawingFeatureReview[]>(() => history.value?.reviews ?? [])

const busy = computed(() => drawingsLoading.value || versionsLoading.value || versionLoading.value)

/* ── 展示工具 ─────────────────────────────────────────────────────────── */
function stamp(iso?: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function backToChat(): void {
  void router.push('/app')
}

/* ── 409 恢复：显示代码 + 按当前数据重新加载（不递归）────────────────────── */
async function handleLoadError(
  e: any,
  set: (v: CadErrorView) => void,
  fallback: string,
): Promise<void> {
  const code = typeof e?.errorCode === 'string' ? e.errorCode : ''
  if (isCadConflict(code) && conflictDepth === 0) {
    conflictNotice.value = cadError(e, fallback)
    // request_id 可能正是冲突来源：整套忘掉，下次提交会换成新 id。
    forgetAllRequestIds()
    conflictDepth += 1
    try {
      await refreshAll()
    } finally {
      conflictDepth -= 1
    }
    return
  }
  set(cadError(e, fallback))
}

/* ── 加载 ─────────────────────────────────────────────────────────────── */
async function loadIdentity(): Promise<void> {
  try {
    identity.value = await me()
    identityError.value = null
  } catch (e: any) {
    identityError.value = cadError(e, '身份读取失败（/v1/auth/me）')
  } finally {
    identityLoaded.value = true
  }
}

function clearVersionData(): void {
  detail.value = null
  featuresData.value = null
  entitiesData.value = null
  detailError.value = null
  featuresError.value = null
  entitiesError.value = null
  conflictNotice.value = null
}

function clearSelection(): void {
  selectedDocId.value = null
  versionList.value = null
  viewVersion.value = null
  selectedFeatureId.value = null
  history.value = null
  historyError.value = null
  versionsError.value = null
  clearVersionData()
}

async function loadDrawings(): Promise<void> {
  drawingsLoading.value = true
  drawingsError.value = null
  try {
    const res = await listDrawings()
    const rows = Array.isArray(res?.drawings) ? res.drawings : []
    drawings.value = rows
    if (selectedDocId.value && !rows.some((d) => d.document_id === selectedDocId.value)) {
      clearSelection()
    }
  } catch (e: any) {
    drawings.value = []
    await handleLoadError(e, (v) => { drawingsError.value = v }, '图纸资产列表加载失败')
  } finally {
    drawingsLoading.value = false
  }
}

async function loadVersions(): Promise<void> {
  const id = selectedDocId.value
  if (!id) return
  versionsLoading.value = true
  versionsError.value = null
  try {
    const res = await drawingVersions(id)
    versionList.value = res
    const rows = Array.isArray(res?.versions) ? res.versions : []
    // 选中的历史版本在新数据里不存在了 → 回落到当前版本，不装作还在读它。
    if (viewVersion.value != null && !rows.some((v) => v.document_version === viewVersion.value)) {
      viewVersion.value = null
    }
  } catch (e: any) {
    versionList.value = null
    await handleLoadError(e, (v) => { versionsError.value = v }, '版本历史加载失败')
  } finally {
    versionsLoading.value = false
  }
}

async function loadVersionData(): Promise<void> {
  const id = selectedDocId.value
  if (!id) return
  const version = viewVersion.value ?? undefined
  versionLoading.value = true
  detailError.value = null
  featuresError.value = null
  entitiesError.value = null
  const [d, f, e] = await Promise.allSettled([
    getDrawing(id, version),
    drawingFeatures(id, version),
    drawingEntities(id, version),
  ])
  detail.value = d.status === 'fulfilled' ? d.value : null
  featuresData.value = f.status === 'fulfilled' ? f.value : null
  entitiesData.value = e.status === 'fulfilled' ? e.value : null
  versionLoading.value = false
  // 三块各自报错：要素读得到就不该因为图元失败而空白。
  if (d.status === 'rejected')
    await handleLoadError(d.reason, (v) => { detailError.value = v }, '图纸详情加载失败')
  if (f.status === 'rejected')
    await handleLoadError(f.reason, (v) => { featuresError.value = v }, '要素与复核快照加载失败')
  if (e.status === 'rejected')
    await handleLoadError(e.reason, (v) => { entitiesError.value = v }, '图元加载失败')
  // 换版本后原选中的 feature_id 可能不存在了：清掉选择而不是显示一条不存在的数据。
  if (
    selectedFeatureId.value &&
    !features.value.some((x) => x.feature_id === selectedFeatureId.value)
  ) {
    selectedFeatureId.value = null
    history.value = null
  }
}

async function loadHistory(): Promise<void> {
  const id = selectedDocId.value
  const featureId = selectedFeatureId.value
  if (!id || !featureId) return
  historyLoading.value = true
  historyError.value = null
  try {
    history.value = await featureReviews(id, featureId, viewVersion.value ?? undefined)
  } catch (e: any) {
    history.value = null
    await handleLoadError(e, (v) => { historyError.value = v }, '复核历史加载失败')
  } finally {
    historyLoading.value = false
  }
}

async function loadSources(): Promise<void> {
  if (!canRegister.value) {
    sources.value = []
    sourcesError.value = null
    return
  }
  sourcesLoading.value = true
  sourcesError.value = null
  try {
    const res = await listDrawingSources()
    sources.value = Array.isArray(res?.sources) ? res.sources : []
  } catch (e: any) {
    sources.value = []
    await handleLoadError(e, (v) => { sourcesError.value = v }, '暂存源文件列表加载失败（该接口需要 ADMIN）')
  } finally {
    sourcesLoading.value = false
  }
}

async function refreshAll(): Promise<void> {
  await loadIdentity()
  await loadDrawings()
  if (selectedDocId.value) {
    await loadVersions()
    await loadVersionData()
    if (selectedFeatureId.value) await loadHistory()
  }
  await loadSources()
}

/* ── 交互 ─────────────────────────────────────────────────────────────── */
async function selectDrawing(id: string): Promise<void> {
  if (id === selectedDocId.value) return
  selectedDocId.value = id
  viewVersion.value = null
  selectedFeatureId.value = null
  history.value = null
  historyError.value = null
  reviewNotice.value = ''
  versionsError.value = null
  clearVersionData()
  await loadVersions()
  await loadVersionData()
}

async function selectVersion(next: number | null): Promise<void> {
  if (next === viewVersion.value) return
  viewVersion.value = next
  selectedFeatureId.value = null
  history.value = null
  historyError.value = null
  reviewNotice.value = ''
  clearVersionData()
  await loadVersionData()
}

async function selectFeature(featureId: string): Promise<void> {
  if (featureId === selectedFeatureId.value) return
  selectedFeatureId.value = featureId
  history.value = null
  historyError.value = null
  reviewNotice.value = ''
  await loadHistory()
}

function reloadHistory(): void {
  void loadHistory()
}

/* ── 提交人工复核（reviewer；CAS 校验整组版本指纹）──────────────────────── */
async function submitReview(payload: {
  decision: FactDecision
  selectedTarget: string | null
  reason: string
}): Promise<void> {
  const id = selectedDocId.value
  const feature = selectedFeature.value
  const version = loadedVersion.value
  const state = associationState.value
  reviewError.value = null
  reviewNotice.value = ''
  if (!id || !feature || !version || !state?.feature_sha256) {
    reviewError.value = {
      code: 'CAD_REVIEW_CONTEXT_MISSING',
      text: '缺少提交所需的版本 / 要素 / feature_sha256，已阻止提交：这组指纹必须由服务端给出，本页不盲填。',
    }
    return
  }
  if (historyLoading.value || historyError.value) {
    reviewError.value = {
      code: 'CAD_REVIEW_CONTEXT_MISSING',
      text: '复核历史尚未就绪，previous_review_id 未知，已阻止提交（猜一个会让服务端 409 CAD_REVIEW_STATE_CHANGED）。',
    }
    return
  }
  const previous = history.value?.latest_review?.review_id ?? null
  const body = {
    document_version: version.document_version,
    source_sha256: version.source_sha256,
    parser_version: version.parser_version,
    bundle_sha256: version.bundle_sha256,
    feature_sha256: state.feature_sha256,
    previous_review_id: previous,
    decision: payload.decision,
    selected_target: payload.decision === 'confirmed' ? payload.selectedTarget : null,
    reason: payload.reason.trim(),
  }
  // 内容签名 → 同一个 request_id：相同内容重发是幂等重试，内容一改就换新 id。
  const request_id = stableRequestId('cadrev', JSON.stringify(body))
  const full: DrawingFeatureReviewInput = { request_id, ...body }
  reviewSubmitting.value = true
  try {
    await submitFeatureReview(id, feature.feature_id, full)
    forgetRequestId('cadrev')
    reviewFormKey.value += 1
    reviewNotice.value =
      '复核已记录。它只写入 association_reviews / review_gate：features[] 的机器判定与 inspection_gate 不会被改写，原文、单位和几何不变，也不代表图纸审批或生产合格。'
    await loadVersionData()
    await loadHistory()
  } catch (e: any) {
    const code = typeof e?.errorCode === 'string' ? e.errorCode : ''
    if (isCadConflict(code)) forgetRequestId('cadrev')
    await handleLoadError(e, (v) => { reviewError.value = v }, '复核提交失败')
  } finally {
    reviewSubmitting.value = false
  }
}

/* ── 登记新版本（admin）────────────────────────────────────────────────── */
async function submitRegistration(body: DrawingRegistrationInput): Promise<void> {
  registerError.value = null
  registerNotice.value = ''
  registerSubmitting.value = true
  try {
    const res = await registerDrawing(body)
    forgetRequestId('cadreg')
    registerFormKey.value += 1
    const created = res?.version
    registerNotice.value = created
      ? `已登记 ${created.document_id} v${created.document_version}（服务端 semantics：${res.semantics || '—'}）。登记不代表审批或生产质量结论。`
      : `登记接口返回了 2xx，但没有 version 字段 —— 不能据此认为登记成功。`
    if (created?.document_id) {
      selectedDocId.value = created.document_id
      viewVersion.value = null
      selectedFeatureId.value = null
      history.value = null
      clearVersionData()
      await loadDrawings()
      await loadVersions()
      await loadVersionData()
      await loadSources()
    }
  } catch (e: any) {
    const code = typeof e?.errorCode === 'string' ? e.errorCode : ''
    if (isCadConflict(code)) forgetRequestId('cadreg')
    await handleLoadError(e, (v) => { registerError.value = v }, '登记失败')
  } finally {
    registerSubmitting.value = false
  }
}

onMounted(async () => {
  await Promise.all([loadIdentity(), loadDrawings()])
  // 自动选中第一份资产：让页面立刻可用，但仍显式标注「读的是哪一版」。
  if (!selectedDocId.value && drawings.value.length) {
    await selectDrawing(drawings.value[0].document_id)
  }
  await loadSources()
})
</script>

<template>
  <div class="mainpage">
    <SideNav v-if="!embedded" @new-chat="backToChat" />

    <div class="center">
      <header class="topbar">
        <div class="tb-left">
          <span class="tb-title">图纸与实体</span>
          <span class="tb-note">
            版本化 CAD 图纸资产 + 标注/几何关联复核：登记不代表审批或生产质量结论
          </span>
        </div>
        <button class="tb-action" type="button" :disabled="busy" data-testid="cad-refresh" @click="refreshAll">
          {{ busy ? '刷新中…' : '刷新' }}
        </button>
      </header>

      <div class="body">
        <!-- 身份与角色：读接口要身份，写接口要角色；两件事分开说 -->
        <div class="cad-ident" data-testid="cad-identity">
          <template v-if="!identityLoaded">正在读取当前身份…</template>
          <template v-else-if="anonymous">
            <span class="cad-id-chip tone-bad">匿名访问</span>
            <span class="cad-id-hint">
              图纸功能不对未登录用户开放：下面每一项读取都会被服务端以
              <code>LOGIN_REQUIRED</code>（HTTP 401）拒绝，请先登录再回来。
            </span>
          </template>
          <template v-else-if="identity?.user">
            <span class="cad-id-name">{{ identity.user.display_name }}</span>
            <span class="cad-id-role" :title="`角色：${rolesText || '—'}`">{{ rolesText || '—' }}</span>
            <span class="cad-id-hint">
              登记图纸版本需 <b>ADMIN</b>；关联复核需 <b>REVIEWER</b>。
              ADMIN 通过所有角色门；APPROVER 在这个复核接口会被 403
              <code>PERMISSION_DENIED</code> 拒绝。
            </span>
          </template>
          <template v-else>没有读到当前身份：下面按钮可能被服务端拒绝，页面会照实报错。</template>
        </div>
        <CadErrorNote :error="identityError" testid="cad-identity-error" />

        <!-- 诚实声明：四条**规则**常驻会把第一屏正文全占掉，所以收进折叠区；
             summary 上保留结论性的那一句（登记与复核各自的边界），展开区内四条一条不少。 -->
        <details class="cad-declare" data-testid="cad-honesty">
          <summary class="cad-declare-summary">
            登记不代表审批或生产质量结论；复核只确认标注对应哪个候选圆，原文、单位和几何保持不变。
          </summary>
          <div class="cad-declare-body">
            <p>登记不代表审批或生产质量结论。</p>
            <p>复核只确认标注对应哪个候选圆；原文、单位和几何保持不变，不代表图纸审批或生产合格。</p>
            <p>
              页面上所有 provenance（来源）都标着「（登记声明）」：它只是登记时的自述，服务端不验证真实性。
            </p>
            <p>
              门槛冲突（例如 <code>CAD_GEOMETRY_ANNOTATION_CONFLICT</code>）来自原文本身，复核或审批都消除不了。
            </p>
          </div>
        </details>

        <CadErrorNote :error="conflictNotice" testid="cad-conflict" />
        <p v-if="conflictNotice" class="cad-conflict-note" data-testid="cad-conflict-note">{{ CONFLICT_NOTE }}</p>

        <!-- 1) 资产列表 -->
        <section class="cad-section" data-testid="cad-assets">
          <h2 class="cad-sec-title">
            图纸资产<span class="cad-sec-tag">每份只列当前版本</span>
          </h2>
          <ul class="cad-note">
            <li>列表只说明「本地登记过哪些版本」。</li>
            <li>provenance（来源）是登记人的自述，界面统一标注「（登记声明）」，不代表来源已被核实。</li>
          </ul>

          <CadErrorNote :error="drawingsError" testid="cad-drawings-error" />
          <p v-if="drawingsLoading" class="cad-hint">正在加载图纸资产…</p>
          <p v-else-if="!drawingsError && !drawings.length" class="cad-hint" data-testid="cad-drawings-empty">
            还没有登记过任何图纸版本。管理员可以在页面下方「登记图纸版本」里登记第一份 .dxf。
            登记需要 ADMIN 角色，并且源文件里要带 handle。
          </p>

          <ul v-else class="cad-assets" data-testid="cad-asset-list">
            <li v-for="d in drawings" :key="d.document_id">
              <button
                class="cad-asset"
                type="button"
                :class="{ 'cad-is-active': d.document_id === selectedDocId }"
                data-testid="cad-asset-row"
                @click="selectDrawing(d.document_id)"
              >
                <span class="cad-asset-title">{{ d.title || '（无标题）' }}</span>
                <span class="cad-asset-meta">
                  <code>{{ d.document_id }}</code> · v{{ d.document_version }} ·
                  {{ provenanceText(d.provenance) }} · 登记人 {{ d.registrar_label || '—' }} ·
                  {{ stamp(d.created_at) }}
                </span>
                <span class="cad-asset-hashes">
                  source <code>{{ shortHash(d.source_sha256, 10) }}</code>
                  · bundle <code>{{ shortHash(d.bundle_sha256, 10) }}</code>
                  · parser <code>{{ d.parser_version }}</code>
                </span>
              </button>
            </li>
          </ul>
        </section>

        <!-- 2) 版本选择器 -->
        <section v-if="selectedDocId" class="cad-section" data-testid="cad-versions">
          <h2 class="cad-sec-title">
            版本选择<span class="cad-sec-tag">当前 v{{ currentVersion ?? '—' }}</span>
          </h2>
          <ul class="cad-note">
            <li>当前版本是 <b>v{{ currentVersion ?? '—' }}</b>。</li>
            <li>历史版本可以读，但只读：切版本会重新拉取该版本的要素与复核历史。</li>
            <li>复核记录按「版本 + 要素」分开存储：<b>新版本不继承上一版本的复核结论</b>。</li>
          </ul>

          <CadErrorNote :error="versionsError" testid="cad-versions-error" />
          <p v-if="versionsLoading" class="cad-hint">正在读取版本历史…</p>
          <div v-else-if="versions.length" class="cad-version-row" data-testid="cad-version-list">
            <button
              v-for="v in versions"
              :key="v.document_version"
              class="cad-version"
              type="button"
              :class="{
                'cad-is-active': v.document_version === (viewVersion ?? currentVersion),
                'cad-is-current': v.document_version === currentVersion,
              }"
              data-testid="cad-version-btn"
              :title="`v${v.document_version} · ${v.title} · ${stamp(v.created_at)}`"
              @click="selectVersion(v.document_version === currentVersion ? null : v.document_version)"
            >
              v{{ v.document_version }}
              <span class="cad-version-tag">{{ v.document_version === currentVersion ? '当前' : '历史·只读' }}</span>
              <span class="cad-version-when">{{ stamp(v.created_at) }}</span>
            </button>
          </div>
          <p
            v-else-if="!versionsError"
            class="cad-hint"
            data-testid="cad-versions-empty"
          >
            服务端没有返回任何版本历史：这份资产目前没有任何可读版本，不能据此认为它可用。
          </p>

          <div v-if="loadedVersion" class="cad-vinfo" data-testid="cad-version-info">
            <p class="cad-vinfo-head">
              正在读 <b>{{ versionLabel }}</b>
              · {{ loadedVersion.title || '（无标题）' }}
              · 登记人 {{ loadedVersion.registrar_label || '—' }}
              · {{ stamp(loadedVersion.created_at) }}
            </p>
            <div class="cad-kv">
              <p class="cad-kv-row">
                <span class="cad-kv-k">来源快照</span>
                <span class="cad-kv-v">
                  format <code>{{ detail?.source?.format ?? '—' }}</code>
                  · parser <code>{{ loadedVersion.parser_version }}</code>
                  · INSUNITS <code>{{ orDash(detail?.source?.insunits) }}</code>
                  → unit <code>{{ detail?.source?.unit ?? '—' }}</code>
                  · layout <code>{{ detail?.source?.layout ?? '—' }}</code>
                  · 坐标系 <code>{{ detail?.source?.coordinate_system ?? '—' }}</code>
                  · {{ provenanceText(loadedVersion.provenance) }}
                </span>
              </p>
              <p v-if="detail" class="cad-kv-row">
                <span class="cad-kv-k">业务身份</span>
                <span class="cad-kv-v">
                  drawing_id <code>{{ detail.identity?.drawing_id?.value ?? '—' }}</code>
                  / drawing_revision <code>{{ detail.identity?.drawing_revision?.value ?? '—' }}</code>
                  / part_id <code>{{ detail.identity?.part_id?.value ?? '—' }}</code>
                </span>
              </p>
              <p class="cad-kv-row">
                <span class="cad-kv-k">版本指纹</span>
                <span class="cad-kv-v">
                  source <code>{{ shortHash(loadedVersion.source_sha256, 16) }}</code>
                  · bundle <code>{{ shortHash(loadedVersion.bundle_sha256, 16) }}</code>
                </span>
              </p>
            </div>
            <p class="cad-vinfo-note">
              单位只认 DXF 的 INSUNITS 设置，不是从几何或文件名猜的；画不出来或单位缺失时会照实报 unknown。
              图纸版次<b>不等于</b>工艺版次，本页不做推测性对应。
              提交复核时服务端会拿上面这组指纹做一次 CAS（比较后交换）校验：任何一项过期就拒收。
            </p>
          </div>
          <CadErrorNote :error="detailError" testid="cad-detail-error" />
        </section>

        <p v-else-if="!drawingsLoading && drawings.length" class="cad-hint" data-testid="cad-no-selection">
          还没有选中图纸：请在上面的资产列表里点一份，版本、要素、复核与图元才会加载。
        </p>

        <!-- 3) 查看器 -->
        <CadViewer
          v-if="selectedDocId && loadedVersion"
          :document-id="selectedDocId || ''"
          :version="loadedVersion?.document_version ?? null"
          :version-label="versionLabel"
        />

        <!-- 4) 机器提取（原文/几何） -->
        <CadMachineExtraction
          v-if="selectedDocId"
          :features="features"
          :inspection-gate="featuresData?.inspection_gate ?? null"
          :review-gate="featuresData?.review_gate ?? null"
          :selected-feature-id="selectedFeatureId"
          :loading="versionLoading"
          :error="featuresError"
          :version-label="versionLabel"
          @select-feature="selectFeature"
        />

        <!-- 5) 人工关联复核 -->
        <CadReviewPanel
          v-if="selectedDocId"
          :version="loadedVersion"
          :current-version="currentVersion"
          :read-only-version="readOnlyVersion"
          :feature="selectedFeature"
          :association-state="associationState"
          :association-reviews="associationReviews"
          :review-gate="featuresData?.review_gate ?? null"
          :reviews="historyReviews"
          :previous-review-id="history?.latest_review?.review_id ?? null"
          :history-loading="historyLoading"
          :history-error="historyError"
          :review-semantics="featuresData?.review_semantics ?? ''"
          :submitting="reviewSubmitting"
          :submit-error="reviewError"
          :submit-notice="reviewNotice"
          :can-review="canReview"
          :roles-text="rolesText"
          :identity-loaded="identityLoaded"
          :anonymous="anonymous"
          :form-key="reviewFormKey"
          @submit="submitReview"
          @reload-history="reloadHistory"
          @select-feature="selectFeature"
        />

        <!-- 6) 图元明细 -->
        <CadEntityTable
          v-if="selectedDocId"
          :entities="entitiesData?.entities ?? []"
          :views="entitiesData?.views ?? []"
          :loading="versionLoading"
          :error="entitiesError"
        />

        <!-- 7) 管理员登记 -->
        <CadRegisterForm
          :sources="sources"
          :sources-loading="sourcesLoading"
          :sources-error="sourcesError"
          :can-register="canRegister"
          :identity-loaded="identityLoaded"
          :anonymous="anonymous"
          :roles-text="rolesText"
          :default-document-id="selectedDocId ?? ''"
          :default-title="chainEntry?.title ?? ''"
          :chain-version="currentVersion"
          :chain-source-sha256="chainEntry?.source_sha256 ?? null"
          :submitting="registerSubmitting"
          :submit-error="registerError"
          :submit-notice="registerNotice"
          :form-key="registerFormKey"
          @submit="submitRegistration"
        />

        <details class="cad-foot-wrap">
          <summary>数据边界</summary>
          <ul class="cad-note cad-foot">
            <li>「机器提取」与「人工关联复核」是两份独立数据，不能互相替代。</li>
            <li>人工复核记录只进 association_reviews 与 review_gate 两份数据。</li>
            <li>复核不会改写 features[].association_status，也不会让原文、单位或几何发生变化。</li>
          </ul>
        </details>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 类名统一 cad- 前缀：Tailwind v4 的 @layer utilities 会生成同名类，撞上就会出现
   「只声明了部分属性、其余被工具类接管」的怪象（本仓库已出过两次事故）。 */
.mainpage {
  display: flex;
  height: 100vh;
  width: 100vw;
  overflow: hidden;
  background: var(--color-void);
}
.center {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  height: 100%;
  /* 侧栏收缩会改变主区宽度：本页分栏按内容宽度判断。 */
  container: cad-page / inline-size;
}
.topbar {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 16px;
  min-height: var(--topbar-h);
  padding: 0 var(--page-pad-x);
  border-bottom: 1px solid var(--color-line);
  background: rgba(255, 255, 255, 0.94);
  backdrop-filter: blur(12px);
}
.tb-left {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
/* 板块标题是深色主信息；顶栏刷新退回中性白底描边，蓝色只留给主操作与链接。 */
.tb-title {
  font-size: 16px;
  font-weight: 600;
  color: var(--color-text);
  letter-spacing: -0.01em;
}
.tb-note {
  font-size: 13.5px;
  color: var(--color-muted);
}
.tb-action {
  margin-left: auto;
  font: inherit;
  font-size: 13.5px;
  font-weight: 500;
  padding: 6px 14px;
  border-radius: 8px;
  border: 1px solid var(--color-line-strong);
  background: var(--color-panel);
  color: var(--color-body);
  box-shadow: var(--shadow-xs);
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s, background 0.15s;
}
.tb-action:hover:not(:disabled) {
  border-color: var(--color-accent);
  color: var(--color-accent);
  background: var(--color-accent-soft);
}
.tb-action:disabled {
  opacity: 0.6;
  cursor: default;
}
.body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  width: 100%;
  max-width: var(--content-max-data);
  margin-inline: auto;
  padding: 20px var(--page-pad-x) 40px;
  box-sizing: border-box;
}
/* 身份条：一行放完（姓名 + 角色 + 权限提示），不再是一个框加三条 bullet。 */
.cad-ident {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin: 0 0 20px;
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--color-body);
}
.cad-id-name {
  font-weight: 600;
  color: var(--color-text);
}
.cad-id-role {
  font-size: 13.5px;
  padding: 1px 9px;
  border-radius: 999px;
  background: var(--color-info-soft);
  color: var(--color-info);
}
.cad-id-chip {
  font-size: 13.5px;
  font-weight: 500;
  padding: 1px 9px;
  border-radius: 999px;
  background: var(--color-surface-sunken);
  color: var(--color-body);
}
.cad-id-chip.tone-bad {
  background: var(--color-danger-soft);
  color: var(--color-danger);
}
.cad-id-hint {
  font-size: 13.5px;
  color: var(--color-muted);
}
.cad-ident code {
  font-family: var(--font-mono);
  font-size: 13.5px;
  background: var(--color-surface-sunken);
  border-radius: 5px;
  padding: 1px 5px;
}
/* 说明文字按条列出：每行一条、前面一个中性灰点（蓝点会和操作抢强调色）。 */
.cad-note {
  margin: 6px 0 10px;
  padding: 0;
  max-width: 1000px;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 5px;
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--color-body);
}
.cad-note > li {
  position: relative;
  padding-left: 15px;
}
.cad-note > li::before {
  content: '';
  position: absolute;
  left: 2px;
  top: 0.62em;
  width: 4px;
  height: 4px;
  border-radius: 50%;
  background: var(--color-muted);
}
.cad-note b {
  font-weight: 600;
  color: var(--color-text);
}
/* 技术细节（错误码、字段名）压小一档，别和主说明抢注意力 */
.cad-note .is-tech {
  font-size: 13.5px;
  color: var(--color-muted);
}
.cad-note code {
  font-family: var(--font-mono);
  font-size: 13.5px;
  background: var(--color-surface-sunken);
  border-radius: 5px;
  padding: 1px 5px;
}
/* 诚实声明：默认收起的原生 details；summary 上常驻结论性的一句，
   展开区内四条声明一条不少（登记边界 / 复核边界 / provenance 自述 / 门槛冲突来源）。 */
.cad-declare {
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-surface-subtle);
  margin: 0 0 22px;
}
.cad-declare-summary {
  padding: 9px 12px;
  font-size: 13.5px;
  line-height: 1.65;
  color: var(--color-body);
  cursor: pointer;
  list-style: none;
}
.cad-declare-summary::-webkit-details-marker {
  display: none;
}
.cad-declare-summary::before {
  content: '▸ ';
  font-size: 13.5px;
  color: var(--color-muted);
}
.cad-declare[open] .cad-declare-summary::before {
  content: '▾ ';
}
.cad-declare-summary:focus-visible {
  outline: 2px solid var(--color-ring);
  outline-offset: 1px;
}
.cad-declare-body {
  padding: 10px 14px 4px;
  border-top: 1px solid var(--color-line);
}
.cad-declare p {
  margin: 0 0 8px;
  font-size: 13.5px;
  line-height: 1.8;
  color: var(--color-body);
}
.cad-declare p:last-child {
  margin-bottom: 0;
}
.cad-declare code {
  font-family: var(--font-mono);
  font-size: 13.5px;
  background: var(--color-surface-sunken);
  border-radius: 5px;
  padding: 1px 5px;
}
.cad-conflict-note {
  margin: 0 0 14px;
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--color-body);
}
.cad-section {
  margin: 0 0 20px;
  padding: 16px 20px;
  border: 1px solid var(--color-line);
  border-radius: 14px;
  background: var(--color-panel);
  box-shadow: var(--shadow-card);
}
.cad-sec-title {
  margin: 0 0 8px;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 15px;
  font-weight: 600;
  color: var(--color-text);
  letter-spacing: -0.01em;
}/* 节标题旁的计数标签：中性胶囊（它只是计数，不是操作）。 */
.cad-sec-tag {
  font-size: 13.5px;
  font-weight: 500;
  color: var(--color-muted);
  border: 1px solid var(--color-line);
  border-radius: 999px;
  background: var(--color-surface-subtle);
  padding: 1px 9px;
}
.cad-hint {
  margin: 0 0 8px;
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--color-body);
}
.cad-hint code {
  font-family: var(--font-mono);
  font-size: 13.5px;
  background: var(--color-surface-sunken);
  border-radius: 5px;
  padding: 1px 5px;
  color: var(--color-text);
}
.cad-assets {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.cad-asset {
  display: flex;
  flex-direction: column;
  gap: 3px;
  width: 100%;
  text-align: left;
  font: inherit;
  padding: 10px 12px;
  border: 1px solid var(--color-line);
  border-radius: 8px;
  background: var(--color-panel);
  color: var(--color-body);
  cursor: pointer;
  transition: border-color 0.15s ease, background-color 0.15s ease;
}
.cad-asset:hover {
  border-color: rgba(15, 23, 42, 0.18);
  background: var(--color-surface-subtle);
}
.cad-asset.cad-is-active {
  border-color: var(--color-accent);
  background: var(--color-info-soft);
}
.cad-asset:focus-visible {
  outline: 2px solid var(--color-ring);
  outline-offset: 1px;
}
/* 资产名是列表行的主文本：加粗一档，和下面的元信息形成落差。 */
.cad-asset-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--color-text);
}
.cad-asset-meta,
.cad-asset-hashes {
  font-size: 13.5px;
  color: var(--color-muted);
  line-height: 1.6;
  word-break: break-word;
}
.cad-asset-meta code,
.cad-asset-hashes code,
.cad-vinfo code {
  font-family: var(--font-mono);
  font-size: 13.5px;
  background: var(--color-surface-sunken);
  border-radius: 5px;
  padding: 1px 5px;
  color: var(--color-text);
}
.cad-version-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 10px;
}
.cad-version {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font: inherit;
  font-size: 13.5px;
  padding: 7px 12px;
  border-radius: 8px;
  border: 1px solid var(--color-line);
  background: var(--color-panel);
  color: var(--color-body);
  cursor: pointer;
  text-align: left;
}
.cad-version:hover {
  border-color: rgba(15, 23, 42, 0.18);
}
.cad-version.cad-is-current {
  border-color: rgba(22, 163, 74, 0.45);
}
.cad-version.cad-is-active {
  border-color: var(--color-accent);
  background: var(--color-info-soft);
}
.cad-version:focus-visible {
  outline: 2px solid var(--color-ring);
  outline-offset: 1px;
}
.cad-version-tag {
  font-size: 13.5px;
  color: var(--color-muted);
}
.cad-version-when {
  font-size: 13.5px;
  color: var(--color-muted);
  font-variant-numeric: tabular-nums;
}
/* 版本信息：标题一行 + 三条带标签的事实 + 一条合并后的说明。 */
.cad-vinfo {
  padding: 12px 14px;
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-surface-subtle);
  font-size: 13.5px;
  line-height: 1.75;
  color: var(--color-body);
}
.cad-vinfo-head {
  margin: 0 0 8px;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--color-line);
  font-size: 13.5px;
  font-weight: 600;
  color: var(--color-text);
}
.cad-kv {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.cad-kv-row {
  display: flex;
  align-items: baseline;
  gap: 12px;
  margin: 0;
}
.cad-kv-k {
  flex-shrink: 0;
  width: 88px;
  font-size: 13.5px;
  color: var(--color-muted);
}
.cad-kv-v {
  min-width: 0;
  font-size: 13.5px;
  color: var(--color-body);
  word-break: break-word;
}
.cad-vinfo-note {
  margin: 10px 0 0;
  padding-top: 8px;
  border-top: 1px dashed var(--color-line);
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--color-muted);
}
.cad-vinfo-note b {
  color: var(--color-text);
  font-weight: 600;
}
/* 页尾数据边界：与页首声明同一套折叠语汇。 */
.cad-foot-wrap {
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-surface-subtle);
}
.cad-foot-wrap > summary {
  padding: 8px 12px;
  font-size: 13.5px;
  font-weight: 500;
  color: var(--color-muted);
  cursor: pointer;
  list-style: none;
}
.cad-foot-wrap > summary::-webkit-details-marker {
  display: none;
}
.cad-foot-wrap > summary::before {
  content: '▸ ';
  font-size: 13.5px;
}
.cad-foot-wrap[open] > summary::before {
  content: '▾ ';
}
.cad-foot {
  margin: 0;
  padding: 10px 14px 12px;
  border-top: 1px solid var(--color-line);
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--color-body);
}

/* 窄宽度下顶栏说明让位给标题与刷新按钮，避免按钮被挤出可视区。 */
@container cad-page (max-width: 760px) {
  .topbar {
    padding: 10px 16px;
    min-height: 48px;
  }
  .tb-note {
    display: none;
  }
}
</style>
