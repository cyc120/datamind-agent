<script setup lang="ts">
/**
 * 变更爆炸半径雷达与反事实重放（/v1/impact/*，后端 datamind/impact.py）。
 *
 * 严格遵守 P3-9 与 M2 边界：
 *   · 全程纯只读推演，不改写任何业务表、权威规则或 Wiki 词条状态；
 *   · 血缘解析失败、run_scoped 或出处不完整的对象强制显式列在「无法判定」分组；
 *   · 影响清单为空时如实写「未在当前可见范围发现受影响对象，不代表绝对无影响」。
 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { analyzeImpact, getImpactTargets } from '../api/client'
import type {
  ImpactAnalyzeRequest,
  ImpactBlastNode,
  ImpactKind,
  ImpactPreset,
  ImpactReport,
  ImpactSchemaChangeKind,
  ImpactTargetsResponse,
} from '../api/types'
import ImpactRadarGraph from '../components/impact/ImpactRadarGraph.vue'
import SideNav from '../components/SideNav.vue'
import AppIcon from '../components/ui/AppIcon.vue'

withDefaults(defineProps<{ embedded?: boolean }>(), { embedded: false })

const router = useRouter()

const targets = ref<ImpactTargetsResponse | null>(null)
const targetsLoading = ref(false)
const targetsError = ref('')

const activeKind = ref<ImpactKind>('spec_revision')
const activePresetId = ref<string | null>(null)
const summarizeWithLlm = ref(false)

// Trigger A: 工艺规范反事实参数
const selectedRevisionId = ref('')
const specLower = ref('')
const specUpper = ref('')
const specUnit = ref<'degC' | 'K'>('degC')
const specValidFrom = ref('')
const specValidTo = ref('')
const specApproval = ref<'approved' | 'unapproved'>('approved')
const onlyFlipped = ref(false)

// Trigger B: 文档换版参数
const selectedDocumentId = ref('')
const docScanDrift = ref(false)
const docTargetVersion = ref<number>(2)

// Trigger C: Schema 表列血缘参数
const selectedSourceId = ref('')
const selectedTableName = ref('')
const selectedColumnName = ref('')
const schemaChangeKind = ref<ImpactSchemaChangeKind>('definition_change')

// 推演结果状态
const analyzing = ref(false)
const analyzeError = ref('')
const report = ref<ImpactReport | null>(null)
const selectedNode = ref<ImpactBlastNode | null>(null)
const copiedDigest = ref(false)
const unknownFilter = ref<string>('all')
const unknownExpanded = ref(false)

const UNKNOWN_PREVIEW_LIMIT = 8

const currentSpecBaseline = computed(() =>
  (targets.value?.spec_revisions || []).find((r) => r.revision_id === selectedRevisionId.value) || null,
)

const currentDocument = computed(() =>
  (targets.value?.documents || []).find((d) => d.document_id === selectedDocumentId.value) || null,
)

const currentSource = computed(() =>
  (targets.value?.sources || []).find((s) => s.source_id === selectedSourceId.value) || null,
)

const currentTables = computed(() => currentSource.value?.tables || [])

const currentColumns = computed(() => {
  const tbl = currentTables.value.find((t) => t.table_name === selectedTableName.value)
  return tbl?.columns || []
})

const specBaselineDiffs = computed(() => {
  const base = currentSpecBaseline.value
  if (!base) return [] as string[]
  const diffs: string[] = []
  const bLower = (base.lower ?? '').trim()
  const bUpper = (base.upper ?? '').trim()
  const bUnit = base.unit === 'K' ? 'K' : 'degC'
  const bFrom = (base.valid_from ?? '').trim()
  const bTo = (base.valid_to ?? '').trim()
  const bApp = base.approval_status === 'unapproved' ? 'unapproved' : 'approved'

  if (specLower.value.trim() !== bLower) {
    diffs.push(`下限 ${bLower || '—'} → ${specLower.value.trim() || '—'}`)
  }
  if (specUpper.value.trim() !== bUpper) {
    diffs.push(`上限 ${bUpper || '—'} → ${specUpper.value.trim() || '—'}`)
  }
  if (specUnit.value !== bUnit) {
    diffs.push(`单位 ${bUnit} → ${specUnit.value}`)
  }
  if (specValidFrom.value.trim() !== bFrom) {
    diffs.push('生效时间已修改')
  }
  if (specValidTo.value.trim() !== bTo) {
    diffs.push(specValidTo.value.trim() ? '已设定失效时间' : '清除失效时间')
  }
  if (specApproval.value !== bApp) {
    diffs.push(`审批 ${bApp} → ${specApproval.value}`)
  }
  return diffs
})

const displayedMeasurements = computed(() => {
  const list = report.value?.measurement_diffs || []
  return onlyFlipped.value ? list.filter((m) => m.flipped) : list
})

const graphNodeIdSet = computed(() => {
  const set = new Set<string>()
  for (const n of report.value?.blast_graph.nodes || []) {
    set.add(n.id)
  }
  return set
})

const unknownKindGroups = computed(() => {
  const counts = new Map<string, number>()
  for (const item of report.value?.unknown_impact || []) {
    counts.set(item.object_kind, (counts.get(item.object_kind) || 0) + 1)
  }
  return Array.from(counts.entries()).map(([kind, count]) => ({
    kind,
    label: zhObjectKind(kind),
    count,
  }))
})

const unknownReasonGroups = computed(() => {
  const counts = new Map<string, number>()
  for (const item of report.value?.unknown_impact || []) {
    counts.set(item.reason_code, (counts.get(item.reason_code) || 0) + 1)
  }
  return Array.from(counts.entries())
    .map(([code, count]) => ({ code, count }))
    .sort((a, b) => b.count - a.count)
})

const filteredUnknowns = computed(() => {
  const all = report.value?.unknown_impact || []
  if (unknownFilter.value === 'all') return all
  return all.filter((u) => u.object_kind === unknownFilter.value)
})

const visibleUnknowns = computed(() => {
  if (unknownExpanded.value || filteredUnknowns.value.length <= UNKNOWN_PREVIEW_LIMIT) {
    return filteredUnknowns.value
  }
  return filteredUnknowns.value.slice(0, UNKNOWN_PREVIEW_LIMIT)
})

const STATUS_ZH: Record<string, string> = {
  within_range: '合规（范围内）',
  out_of_range: '超限',
  needs_review: '待人工复核',
  insufficient_evidence: '证据不足',
  agreed: '来源一致',
  resolved_equivalent: '换算一致',
  resolved_by_authority: '权威规则裁决',
  unresolved: '未决冲突',
  current: '来源有效',
  stale: '已陈旧（待重核）',
  unavailable: '来源不可用',
}

const NODE_KIND_ZH: Record<string, string> = {
  trigger: '变更触发源',
  measurement: '工艺测量',
  business_metric: '业务指标',
  run: '历史运行',
  wiki_entry: 'Wiki 词条',
  authority_rule: '权威规则',
  unknown_bucket: '无法判定分组',
}

const OBJECT_KIND_ZH: Record<string, string> = {
  run: '历史运行',
  business_metric: '业务指标',
  wiki_entry: 'Wiki 词条',
  measurement: '工艺测量',
  document: '文档',
  authority_rule: '权威规则',
}

function zhStatus(code: string | null | undefined): string {
  if (!code) return '未评估'
  return STATUS_ZH[code] || code
}

function zhNodeKind(kind: string): string {
  return NODE_KIND_ZH[kind] || kind
}

function zhObjectKind(kind: string): string {
  return OBJECT_KIND_ZH[kind] || kind
}

function formatNodeSubtitle(raw: string): string {
  if (!raw) return ''
  let out = raw
  for (const [k, v] of Object.entries(STATUS_ZH)) {
    if (out.includes(k)) {
      out = out.split(k).join(v)
    }
  }
  return out
}

function applyBaselineToSpecForm(): void {
  const base = currentSpecBaseline.value
  if (!base) return
  specLower.value = base.lower ?? ''
  specUpper.value = base.upper ?? ''
  specUnit.value = base.unit === 'K' ? 'K' : 'degC'
  specValidFrom.value = base.valid_from ?? ''
  specValidTo.value = base.valid_to ?? ''
  specApproval.value = base.approval_status === 'unapproved' ? 'unapproved' : 'approved'
}

function markCustomEdit(): void {
  activePresetId.value = null
}

function onRevisionChange(): void {
  markCustomEdit()
  applyBaselineToSpecForm()
}

function onDocumentChange(): void {
  markCustomEdit()
  if (currentDocument.value) {
    docTargetVersion.value = (currentDocument.value.doc_version || 1) + 1
  }
}

function onSourceChange(): void {
  markCustomEdit()
  const tables = currentTables.value
  if (!tables.some((t) => t.table_name === selectedTableName.value)) {
    selectedTableName.value = tables[0]?.table_name || ''
  }
  onTableChange()
}

function onTableChange(): void {
  markCustomEdit()
  const cols = currentColumns.value
  if (!cols.some((c) => c.column_name === selectedColumnName.value)) {
    selectedColumnName.value = cols[0]?.column_name || ''
  }
}

function selectMode(kind: ImpactKind): void {
  activeKind.value = kind
  markCustomEdit()
}

function selectGraphNodeById(nodeId: string): void {
  const found = (report.value?.blast_graph.nodes || []).find((n) => n.id === nodeId)
  if (found) {
    selectedNode.value = found
  }
}

async function copyAuditSnapshot(): Promise<void> {
  const rep = report.value
  if (!rep) return
  const lines = [
    `[DataMind 变更影响雷达只读审计摘要]`,
    `触发类型：${rep.kind}（${rep.hypothetical ? '反事实推演' : '实时漂移扫描'}）`,
    `确定性摘要：sha256:${rep.report_sha256}`,
    `结论：${rep.narrative.text}`,
    `统计：翻转=${rep.summary.flipped_count}（恶化=${rep.summary.worsened_count}, 改善=${rep.summary.improved_count}） | 指标=${rep.summary.affected_metrics_count} | 运行=${rep.summary.affected_runs_count} | Wiki=${rep.summary.affected_wiki_entries_count} | 权威规则=${rep.summary.affected_authority_rules_count} | 无法判定=${rep.summary.unknown_count}`,
  ]
  try {
    await navigator.clipboard.writeText(lines.join('\n'))
    copiedDigest.value = true
    window.setTimeout(() => {
      copiedDigest.value = false
    }, 2200)
  } catch {
    copiedDigest.value = false
  }
}

async function loadTargets(): Promise<void> {
  targetsLoading.value = true
  targetsError.value = ''
  try {
    const data = await getImpactTargets()
    targets.value = data
    if (!selectedRevisionId.value && data.spec_revisions.length) {
      const preferred =
        data.spec_revisions.find((r) => r.revision_id === 'A102-V2') || data.spec_revisions[0]
      selectedRevisionId.value = preferred.revision_id
      applyBaselineToSpecForm()
    }
    if (!selectedDocumentId.value && data.documents.length) {
      selectedDocumentId.value = data.documents[0].document_id
      docTargetVersion.value = (data.documents[0].doc_version || 1) + 1
    }
    if (!selectedSourceId.value && data.sources.length) {
      const retail = data.sources.find((s) => s.source_id === 'demo_retail') || data.sources[0]
      selectedSourceId.value = retail.source_id
      const orderItems = retail.tables.find((t) => t.table_name === 'order_items') || retail.tables[0]
      selectedTableName.value = orderItems?.table_name || ''
      const qty =
        orderItems?.columns.find((c) => c.column_name === 'quantity') || orderItems?.columns[0]
      selectedColumnName.value = qty?.column_name || ''
    }
  } catch (err: any) {
    targetsError.value = err?.message || '无法加载影响分析目标目录'
  } finally {
    targetsLoading.value = false
  }
}

function buildRequest(): ImpactAnalyzeRequest | null {
  if (activeKind.value === 'spec_revision') {
    if (!selectedRevisionId.value) return null
    return {
      kind: 'spec_revision',
      revision_id: selectedRevisionId.value,
      lower: specLower.value.trim() || null,
      upper: specUpper.value.trim() || null,
      unit: specUnit.value,
      valid_from: specValidFrom.value.trim() || null,
      valid_to: specValidTo.value.trim() ? specValidTo.value.trim() : null,
      approval_status: specApproval.value,
      summarize_with_llm: summarizeWithLlm.value,
    }
  }
  if (activeKind.value === 'document_version') {
    if (!selectedDocumentId.value) return null
    return {
      kind: 'document_version',
      document_id: selectedDocumentId.value,
      scan_current_drift: docScanDrift.value,
      target_version: docScanDrift.value ? null : Number(docTargetVersion.value || 2),
      summarize_with_llm: summarizeWithLlm.value,
    }
  }
  if (!selectedSourceId.value || !selectedTableName.value || !selectedColumnName.value) return null
  return {
    kind: 'schema_column',
    source_id: selectedSourceId.value,
    table_name: selectedTableName.value,
    column_name: selectedColumnName.value,
    change_kind: schemaChangeKind.value,
    summarize_with_llm: summarizeWithLlm.value,
  }
}

async function runAnalysis(customPayload?: ImpactAnalyzeRequest): Promise<void> {
  const req = customPayload || buildRequest()
  if (!req) {
    analyzeError.value = '请先选择完整的变更目标。'
    return
  }
  analyzing.value = true
  analyzeError.value = ''
  unknownFilter.value = 'all'
  unknownExpanded.value = false
  try {
    const res = await analyzeImpact(req)
    report.value = res
    // 默认聚焦首个直接影响节点（Layer 1），让图谱因果高亮与底部检视器开箱即见核心依据
    const primaryDirect = res.blast_graph.nodes.find((n) => n.layer === 1)
    selectedNode.value = primaryDirect || res.blast_graph.nodes[0] || null
  } catch (err: any) {
    analyzeError.value = err?.message || '影响分析执行失败'
  } finally {
    analyzing.value = false
  }
}

async function runPreset(preset: ImpactPreset): Promise<void> {
  const p = preset.payload
  activePresetId.value = preset.id
  activeKind.value = p.kind
  if (p.kind === 'spec_revision') {
    selectedRevisionId.value = p.revision_id
    applyBaselineToSpecForm()
    if (p.lower !== undefined) specLower.value = p.lower != null ? String(p.lower) : ''
    if (p.upper !== undefined) specUpper.value = p.upper != null ? String(p.upper) : ''
    if (p.unit !== undefined) specUnit.value = p.unit === 'K' ? 'K' : 'degC'
    if (p.valid_from !== undefined) specValidFrom.value = p.valid_from || ''
    if (p.valid_to !== undefined) specValidTo.value = p.valid_to || ''
    if (p.approval_status !== undefined) {
      specApproval.value = p.approval_status === 'unapproved' ? 'unapproved' : 'approved'
    }
  } else if (p.kind === 'document_version') {
    selectedDocumentId.value = p.document_id
    docScanDrift.value = !!p.scan_current_drift
    if (p.target_version) docTargetVersion.value = p.target_version
  } else {
    selectedSourceId.value = p.source_id
    selectedTableName.value = p.table_name
    selectedColumnName.value = p.column_name
    schemaChangeKind.value = p.change_kind || 'definition_change'
  }
  await runAnalysis({ ...p, summarize_with_llm: summarizeWithLlm.value })
}

function backToChat(): void {
  void router.push('/app')
}

onMounted(() => {
  void loadTargets()
})
</script>

<template>
  <div class="mainpage imp-page">
    <SideNav v-if="!embedded" @new-chat="backToChat" />

    <div class="imp-main">
      <header class="topbar">
        <div class="tb-left">
          <h1 class="tb-title">变更影响雷达</h1>
          <span class="imp-tb-note">
            只读反事实推演与血缘爆炸半径扫描：不自动改写数据库、权威规则或 Wiki 词条状态。
          </span>
        </div>
        <button
          class="tb-action"
          type="button"
          :disabled="targetsLoading"
          @click="loadTargets"
        >
          <AppIcon name="refresh" :size="14" />
          <span>{{ targetsLoading ? '加载中…' : '刷新目录' }}</span>
        </button>
      </header>

      <div class="imp-body">
        <!-- 顶部诚实边界声明 + 一键演练预设 -->
        <section class="imp-presets-bar" data-testid="impact-presets">
          <div class="imp-banner" data-testid="impact-readonly-banner">
            <AppIcon name="shield" :size="15" />
            <span>
              <strong>纯只读沙盒契约</strong>：所有反事实重放与换版模拟均在内存快照执行，不写入任何生产或知识库记录；
              无法静态判定的对象将如实单列，正式复核与裁决请跳转对应治理页面由人工完成。
            </span>
          </div>

          <div v-if="targets?.presets?.length" class="imp-preset-grid">
            <button
              v-for="preset in targets.presets"
              :key="preset.id"
              class="imp-preset-card"
              :class="{ 'is-active': activePresetId === preset.id }"
              type="button"
              :disabled="analyzing"
              :data-testid="`impact-preset-${preset.id}`"
              @click="runPreset(preset)"
            >
              <div class="imp-preset-title">
                <AppIcon name="play" :size="14" />
                <span>{{ preset.title }}</span>
              </div>
              <p class="imp-preset-desc">{{ preset.description }}</p>
            </button>
          </div>
          <p v-if="targetsError" class="imp-err">{{ targetsError }}</p>
        </section>

        <!-- 主体两栏：左配置 + 右爆炸半径视图 -->
        <div class="imp-workspace">
          <!-- 左侧参数配置 -->
          <aside class="imp-config-panel" data-testid="impact-config">
            <div class="imp-mode-tabs" role="tablist" aria-label="变更触发模式">
              <button
                type="button"
                role="tab"
                class="imp-mode-btn"
                :class="{ 'is-active': activeKind === 'spec_revision' }"
                :aria-selected="activeKind === 'spec_revision'"
                data-testid="impact-mode-spec"
                @click="selectMode('spec_revision')"
              >
                工艺规范反事实
              </button>
              <button
                type="button"
                role="tab"
                class="imp-mode-btn"
                :class="{ 'is-active': activeKind === 'document_version' }"
                :aria-selected="activeKind === 'document_version'"
                data-testid="impact-mode-doc"
                @click="selectMode('document_version')"
              >
                文档换版追踪
              </button>
              <button
                type="button"
                role="tab"
                class="imp-mode-btn"
                :class="{ 'is-active': activeKind === 'schema_column' }"
                :aria-selected="activeKind === 'schema_column'"
                data-testid="impact-mode-schema"
                @click="selectMode('schema_column')"
              >
                表列静态血缘
              </button>
            </div>

            <!-- 表单 A：工艺规范换版 -->
            <div v-if="activeKind === 'spec_revision'" class="imp-form">
              <label class="imp-field">
                <span>目标工艺版次</span>
                <select v-model="selectedRevisionId" class="imp-input" @change="onRevisionChange">
                  <option
                    v-for="rev in targets?.spec_revisions || []"
                    :key="rev.revision_id"
                    :value="rev.revision_id"
                  >
                    {{ rev.revision_id }}（{{ rev.part_id }} · 工序 {{ rev.operation_no }} · {{ rev.lower }}..{{ rev.upper }} {{ rev.unit }}）
                  </option>
                </select>
              </label>

              <div v-if="currentSpecBaseline" class="imp-baseline-box">
                <div class="imp-baseline-head">
                  <span>当前基线：<strong>{{ currentSpecBaseline.lower }} .. {{ currentSpecBaseline.upper }} {{ currentSpecBaseline.unit }}</strong></span>
                  <button
                    v-if="specBaselineDiffs.length"
                    type="button"
                    class="imp-reset-btn"
                    @click="applyBaselineToSpecForm(); markCustomEdit()"
                  >
                    恢复基线
                  </button>
                </div>
                <div>生效窗口：{{ currentSpecBaseline.valid_from || '—' }} ~ {{ currentSpecBaseline.valid_to || '长期有效' }}</div>
                <div v-if="specBaselineDiffs.length" class="imp-diff-chips">
                  <span v-for="d in specBaselineDiffs" :key="d" class="imp-diff-chip">{{ d }}</span>
                </div>
              </div>

              <div class="imp-row-2">
                <label class="imp-field">
                  <span>新温度下限</span>
                  <input v-model="specLower" class="imp-input tabular-mono" type="text" placeholder="840" @input="markCustomEdit" />
                </label>
                <label class="imp-field">
                  <span>新温度上限</span>
                  <input v-model="specUpper" class="imp-input tabular-mono" type="text" placeholder="855" @input="markCustomEdit" />
                </label>
              </div>

              <div class="imp-row-2">
                <label class="imp-field">
                  <span>单位</span>
                  <select v-model="specUnit" class="imp-input" @change="markCustomEdit">
                    <option value="degC">degC（摄氏度）</option>
                    <option value="K">K（开尔文）</option>
                  </select>
                </label>
                <label class="imp-field">
                  <span>审批状态</span>
                  <select v-model="specApproval" class="imp-input" @change="markCustomEdit">
                    <option value="approved">已批准（approved）</option>
                    <option value="unapproved">未批准（unapproved）</option>
                  </select>
                </label>
              </div>

              <label class="imp-field">
                <span>生效时间（ISO-8601 含时区）</span>
                <input v-model="specValidFrom" class="imp-input tabular-mono" type="text" @input="markCustomEdit" />
              </label>

              <label class="imp-field">
                <span>失效时间（留空表示长期有效）</span>
                <input
                  v-model="specValidTo"
                  class="imp-input tabular-mono"
                  type="text"
                  placeholder="例如 2026-09-15T00:00:00+08:00"
                  @input="markCustomEdit"
                />
              </label>
            </div>

            <!-- 表单 B：文档换版 -->
            <div v-else-if="activeKind === 'document_version'" class="imp-form">
              <label class="imp-field">
                <span>目标公开文档</span>
                <select v-model="selectedDocumentId" class="imp-input" @change="onDocumentChange">
                  <option
                    v-for="doc in targets?.documents || []"
                    :key="doc.document_id"
                    :value="doc.document_id"
                  >
                    {{ doc.title }}（v{{ doc.doc_version }} · {{ doc.collection }}）
                  </option>
                </select>
              </label>

              <label class="imp-checkbox">
                <input v-model="docScanDrift" type="checkbox" @change="markCustomEdit" />
                <span>仅扫描当前真实已漂移的旧版本引用（不模拟新版本）</span>
              </label>

              <label v-if="!docScanDrift" class="imp-field">
                <span>模拟新版本号</span>
                <input
                  v-model.number="docTargetVersion"
                  class="imp-input tabular-mono"
                  type="number"
                  :min="(currentDocument?.doc_version || 1) + 1"
                  @input="markCustomEdit"
                />
              </label>
            </div>

            <!-- 表单 C：表列血缘 -->
            <div v-else class="imp-form">
              <label class="imp-field">
                <span>只读数据源</span>
                <select v-model="selectedSourceId" class="imp-input" @change="onSourceChange">
                  <option v-for="src in targets?.sources || []" :key="src.source_id" :value="src.source_id">
                    {{ src.source_id }}（{{ src.name }} · v{{ src.catalog_version }}）
                  </option>
                </select>
              </label>

              <label class="imp-field">
                <span>数据表</span>
                <select v-model="selectedTableName" class="imp-input" @change="onTableChange">
                  <option v-for="tbl in currentTables" :key="tbl.table_name" :value="tbl.table_name">
                    {{ tbl.table_name }}
                  </option>
                </select>
              </label>

              <label class="imp-field">
                <span>数据列</span>
                <select v-model="selectedColumnName" class="imp-input" @change="markCustomEdit">
                  <option v-for="col in currentColumns" :key="col.column_name" :value="col.column_name">
                    {{ col.column_name }}（{{ col.data_type }}{{ col.business_name ? ` · ${col.business_name}` : '' }}）
                  </option>
                </select>
              </label>

              <label class="imp-field">
                <span>变更类型</span>
                <select v-model="schemaChangeKind" class="imp-input" @change="markCustomEdit">
                  <option value="definition_change">口径变更</option>
                  <option value="type_change">数据类型变更</option>
                  <option value="unit_change">计量单位变更</option>
                  <option value="rename_or_drop">重命名或下线</option>
                </select>
              </label>
            </div>

            <div class="imp-form-footer">
              <label class="imp-checkbox">
                <input v-model="summarizeWithLlm" type="checkbox" />
                <span>有活跃模型配置时叠加风险解读（受数值接地校验）</span>
              </label>

              <button
                class="imp-run-btn"
                type="button"
                :disabled="analyzing"
                data-testid="impact-run-btn"
                @click="runAnalysis()"
              >
                <AppIcon name="sparkles" :size="14" />
                <span>{{ analyzing ? '推演中…' : '运行推演与影响扫描' }}</span>
              </button>

              <p v-if="analyzeError" class="imp-err">{{ analyzeError }}</p>
            </div>
          </aside>

          <!-- 右侧结果区 -->
          <main class="imp-results">
            <div v-if="!report" class="imp-empty-state">
              <AppIcon name="graph" :size="20" />
              <h2>选择变更目标或点击上方一键演练剧本</h2>
              <p>
                系统将在只读快照上计算反事实翻转与静态血缘传播路径，并把无法判定的对象单独标出。
              </p>
            </div>

            <template v-else>
              <!-- 摘要卡片 -->
              <section class="imp-summary-card" data-testid="impact-summary">
                <div class="imp-summary-head">
                  <span class="imp-badge" :class="report.hypothetical ? 'is-sim' : 'is-live'">
                    {{ report.hypothetical ? '反事实推演' : '实时漂移扫描' }}
                  </span>
                  <span class="imp-badge is-source">
                    解读来源：{{ report.narrative.source === 'llm' ? `模型 (${report.narrative.model})` : '确定性引擎（离线可验）' }}
                  </span>
                  <div class="imp-summary-actions">
                    <span class="imp-hash tabular-mono" :title="report.report_sha256">
                      sha256:{{ report.report_sha256.slice(0, 12) }}
                    </span>
                    <button
                      type="button"
                      class="imp-copy-btn"
                      data-testid="impact-copy-summary"
                      @click="copyAuditSnapshot"
                    >
                      <AppIcon :name="copiedDigest ? 'check' : 'copy'" :size="14" />
                      <span>{{ copiedDigest ? '已复制摘要' : '复制审计摘要' }}</span>
                    </button>
                  </div>
                </div>
                <p class="imp-narrative-text">{{ report.narrative.text }}</p>
              </section>

              <!-- 4 格 KPI -->
              <section class="imp-kpi-grid">
                <div class="imp-kpi" :class="{ 'is-danger': report.summary.worsened_count > 0 }">
                  <span class="imp-kpi-label">
                    {{ report.kind === 'spec_revision' ? '状态翻转测量' : report.kind === 'schema_column' ? '受影响业务指标' : '评估对象数' }}
                  </span>
                  <strong class="imp-kpi-val tabular-mono">
                    {{
                      report.kind === 'spec_revision'
                        ? report.summary.flipped_count
                        : report.kind === 'schema_column'
                          ? report.summary.affected_metrics_count
                          : report.summary.total_evaluated
                    }}
                  </strong>
                  <span v-if="report.kind === 'spec_revision'" class="imp-kpi-sub">
                    恶化 {{ report.summary.worsened_count }} · 改善 {{ report.summary.improved_count }}
                  </span>
                  <span v-else-if="report.kind === 'schema_column'" class="imp-kpi-sub">
                    含复合指标间接传递
                  </span>
                </div>
                <div class="imp-kpi">
                  <span class="imp-kpi-label">受波及历史运行</span>
                  <strong class="imp-kpi-val tabular-mono">{{ report.summary.affected_runs_count }}</strong>
                  <span class="imp-kpi-sub">证据节点依赖</span>
                </div>
                <div class="imp-kpi">
                  <span class="imp-kpi-label">受波及 Wiki 词条</span>
                  <strong class="imp-kpi-val tabular-mono">{{ report.summary.affected_wiki_entries_count }}</strong>
                  <span class="imp-kpi-sub">当前授权空间内</span>
                </div>
                <div class="imp-kpi" :class="{ 'is-warn': report.summary.unknown_count > 0 }">
                  <span class="imp-kpi-label">无法判定（Unknown）</span>
                  <strong class="imp-kpi-val tabular-mono">{{ report.summary.unknown_count }}</strong>
                  <span class="imp-kpi-sub">按保守原则单列</span>
                </div>
              </section>

              <!-- 交互式爆炸半径图 + 底部横栏节点检视器（四列完整展开） -->
              <section class="imp-radar-section">
                <div class="imp-section-head">
                  <h3>爆炸半径传播图</h3>
                  <span class="imp-hint">点击节点仅高亮其有向上下游因果链；点击下方明细表行可联动定位</span>
                </div>
                <div class="imp-radar-stack">
                  <ImpactRadarGraph
                    :nodes="report.blast_graph.nodes"
                    :edges="report.blast_graph.edges"
                    :selected-id="selectedNode?.id || null"
                    @select="selectedNode = $event"
                    @clear="selectedNode = null"
                  />

                  <div v-if="selectedNode" class="imp-inspector" data-testid="impact-inspector">
                    <div class="imp-inspector-top">
                      <div class="imp-inspector-title">
                        <span class="imp-pill" :class="`is-${selectedNode.severity}`">
                          {{ zhNodeKind(selectedNode.kind) }}
                        </span>
                        <strong>{{ selectedNode.label }}</strong>
                        <span class="imp-inspector-sub">{{ formatNodeSubtitle(selectedNode.subtitle) }}</span>
                      </div>
                      <div class="imp-inspector-tools">
                        <RouterLink
                          v-if="selectedNode.link"
                          :to="selectedNode.link"
                          class="imp-deep-link"
                        >
                          <AppIcon name="external" :size="14" />
                          <span>前往对应页面复核</span>
                        </RouterLink>
                        <button
                          type="button"
                          class="imp-inspector-close"
                          aria-label="收起节点详情"
                          @click="selectedNode = null"
                        >
                          <AppIcon name="close" :size="14" />
                        </button>
                      </div>
                    </div>

                    <div v-if="selectedNode.kind === 'measurement'" class="imp-inspector-grid">
                      <div class="imp-kv-card">
                        <span>测量实测值</span>
                        <code class="tabular-mono">{{ selectedNode.meta.raw_value }} {{ selectedNode.meta.raw_unit }}</code>
                      </div>
                      <div class="imp-kv-card">
                        <span>合规结论变化</span>
                        <strong>
                          {{ zhStatus(selectedNode.meta.before?.compliance) }} → {{ zhStatus(selectedNode.meta.after?.compliance) }}
                        </strong>
                      </div>
                      <div v-if="selectedNode.meta.before?.expression" class="imp-kv-card">
                        <span>基线规则表达式</span>
                        <code class="tabular-mono">{{ selectedNode.meta.before.expression }}</code>
                      </div>
                      <div v-if="selectedNode.meta.after?.expression" class="imp-kv-card">
                        <span>反事实规则表达式</span>
                        <code class="tabular-mono">{{ selectedNode.meta.after.expression }}</code>
                      </div>
                    </div>

                    <div v-else-if="selectedNode.kind === 'wiki_entry'" class="imp-inspector-grid">
                      <div class="imp-kv-card">
                        <span>当前来源有效性</span>
                        <strong>{{ zhStatus(selectedNode.meta.current_validity) }}</strong>
                      </div>
                      <div class="imp-kv-card">
                        <span>变更后预计</span>
                        <strong>{{ zhStatus(selectedNode.meta.projected_validity) }}</strong>
                      </div>
                      <div class="imp-kv-card is-wide">
                        <span>触发依据</span>
                        <span>{{ (selectedNode.meta.reasons || []).join('；') || '—' }}</span>
                      </div>
                    </div>

                    <div v-else-if="selectedNode.kind === 'business_metric'" class="imp-inspector-grid">
                      <div class="imp-kv-card">
                        <span>血缘命中依据</span>
                        <strong>{{ selectedNode.meta.match_reason }}</strong>
                      </div>
                      <div v-if="selectedNode.meta.expression_sql" class="imp-kv-card is-wide">
                        <span>参考计算表达式</span>
                        <code class="tabular-mono">{{ selectedNode.meta.expression_sql }}</code>
                      </div>
                    </div>

                    <div v-else-if="selectedNode.kind === 'run'" class="imp-inspector-grid">
                      <div class="imp-kv-card">
                        <span>历史运行 ID</span>
                        <code class="tabular-mono">{{ selectedNode.meta.run_id }}</code>
                      </div>
                      <div class="imp-kv-card is-wide">
                        <span>命中依赖依据</span>
                        <span>{{ selectedNode.meta.reason }}</span>
                      </div>
                    </div>

                    <div v-else-if="selectedNode.kind === 'unknown_bucket'" class="imp-inspector-grid">
                      <div class="imp-kv-card">
                        <span>无法判定对象总数</span>
                        <strong class="tabular-mono">{{ selectedNode.meta.count }} 项</strong>
                      </div>
                      <div class="imp-kv-card is-wide">
                        <span>保守处理说明</span>
                        <span>请滚动查看下方「无法判定对象」明细分组并按原因码逐项排查。</span>
                      </div>
                    </div>

                    <div v-else class="imp-inspector-grid">
                      <div class="imp-kv-card is-wide">
                        <span>变更摘要</span>
                        <span>{{ formatNodeSubtitle(selectedNode.subtitle) }}</span>
                      </div>
                    </div>
                  </div>
                </div>
              </section>

              <!-- 明细表 A：工艺测量翻转对比表 -->
              <section v-if="report.kind === 'spec_revision'" class="imp-table-card">
                <div class="imp-section-head">
                  <h3>逐测量反事实对比表（共 {{ report.measurement_diffs.length }} 条）</h3>
                  <label class="imp-checkbox">
                    <input v-model="onlyFlipped" type="checkbox" />
                    <span>仅看发生翻转的测量</span>
                  </label>
                </div>
                <div class="imp-table-scroll">
                  <table class="imp-table" data-testid="impact-measurement-table">
                    <thead>
                      <tr>
                        <th>批次 / 测量</th>
                        <th>实测值</th>
                        <th>基线结论</th>
                        <th>反事实结论</th>
                        <th>规则表达式变化</th>
                        <th>变化方向</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr
                        v-for="row in displayedMeasurements"
                        :key="row.measurement_id"
                        :class="{
                          'is-flipped': row.flipped,
                          'is-critical': row.severity === 'critical',
                          'is-improved': row.severity === 'improved',
                          'is-clickable': graphNodeIdSet.has(`meas:${row.measurement_id}`),
                          'is-selected-row': selectedNode?.id === `meas:${row.measurement_id}`,
                        }"
                        @click="selectGraphNodeById(`meas:${row.measurement_id}`)"
                      >
                        <td class="tabular-mono">
                          <strong>{{ row.batch_id }}</strong> / {{ row.measurement_id }}
                        </td>
                        <td class="tabular-mono">
                          {{ row.raw_value }} {{ row.raw_unit }}
                          <span v-if="row.raw_unit !== 'degC' && row.normalized_value" class="imp-muted">
                            ({{ row.normalized_value }} degC)
                          </span>
                        </td>
                        <td>{{ zhStatus(row.before.compliance) }}</td>
                        <td><strong>{{ zhStatus(row.after.compliance) }}</strong></td>
                        <td class="tabular-mono imp-expr-cell">
                          <span>{{ row.before.expression || '—' }}</span>
                          <span v-if="row.before.expression !== row.after.expression">
                            → <strong>{{ row.after.expression || '—' }}</strong>
                          </span>
                        </td>
                        <td>
                          <span class="imp-pill" :class="`is-${row.severity}`">
                            {{ row.direction === 'worsened' ? '恶化' : row.direction === 'improved' ? '改善' : row.flipped ? '变化' : '不变' }}
                          </span>
                        </td>
                      </tr>
                    </tbody>
                  </table>
                </div>
              </section>

              <!-- 明细表 B：受影响业务指标 -->
              <section v-if="report.affected_metrics.length" class="imp-table-card">
                <div class="imp-section-head">
                  <h3>受影响业务指标（静态血缘命中 {{ report.affected_metrics.length }} 项）</h3>
                  <span class="imp-hint">点击指标行可在上方图谱高亮其因果链</span>
                </div>
                <div class="imp-table-scroll">
                  <table class="imp-table">
                    <thead>
                      <tr>
                        <th>指标名称</th>
                        <th>粒度 / 单位</th>
                        <th>参考 SQL 表达式</th>
                        <th>命中依据</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr
                        v-for="m in report.affected_metrics"
                        :key="m.metric_id"
                        :class="{
                          'is-clickable': graphNodeIdSet.has(`metric:${m.metric_id}`),
                          'is-selected-row': selectedNode?.id === `metric:${m.metric_id}`,
                        }"
                        @click="selectGraphNodeById(`metric:${m.metric_id}`)"
                      >
                        <td><strong>{{ m.name }}</strong></td>
                        <td>{{ m.grain || '—' }} / {{ m.unit || '—' }}</td>
                        <td><code>{{ m.expression_sql || '—' }}</code></td>
                        <td>{{ m.match_reason }}</td>
                      </tr>
                    </tbody>
                  </table>
                </div>
              </section>

              <!-- 明细表 C：受影响 Wiki 词条 -->
              <section v-if="report.affected_wiki_entries.length" class="imp-table-card">
                <div class="imp-section-head">
                  <h3>待重新核验 Wiki 词条（{{ report.affected_wiki_entries.length }} 条）</h3>
                  <span class="imp-hint">点击行可联动图谱定位，或点击右侧链接直接进入复核</span>
                </div>
                <div class="imp-table-scroll">
                  <table class="imp-table">
                    <thead>
                      <tr>
                        <th>词条标题</th>
                        <th>当前来源有效性</th>
                        <th>变更后预计</th>
                        <th>触发依据</th>
                        <th>人工处置</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr
                        v-for="entry in report.affected_wiki_entries"
                        :key="entry.entry_id"
                        :class="{
                          'is-clickable': graphNodeIdSet.has(`wiki:${entry.entry_id}`),
                          'is-selected-row': selectedNode?.id === `wiki:${entry.entry_id}`,
                        }"
                        @click="selectGraphNodeById(`wiki:${entry.entry_id}`)"
                      >
                        <td><strong>{{ entry.title }}</strong></td>
                        <td>{{ zhStatus(entry.current_validity) }}</td>
                        <td>
                          <span class="imp-pill is-warning">{{ zhStatus(entry.projected_validity) }}</span>
                        </td>
                        <td>{{ entry.reasons.join('；') }}</td>
                        <td>
                          <RouterLink :to="`/wiki/${entry.entry_id}`" class="imp-inline-link" @click.stop>
                            打开词条
                          </RouterLink>
                        </td>
                      </tr>
                    </tbody>
                  </table>
                </div>
              </section>

              <!-- 空清单诚实说明 -->
              <section
                v-if="
                  report.summary.flipped_count === 0 &&
                  report.summary.affected_metrics_count === 0 &&
                  report.summary.affected_runs_count === 0 &&
                  report.summary.affected_wiki_entries_count === 0
                "
                class="imp-honesty-empty"
                data-testid="impact-empty-honesty"
              >
                <AppIcon name="alert" :size="15" />
                <span>{{ report.boundaries.empty_list_means }}</span>
              </section>

              <!-- 无法判定分组（P3-9 硬约束：绝不静默漏报，支持聚合筛选与展开） -->
              <section
                v-if="report.unknown_impact.length"
                class="imp-unknown-card"
                data-testid="impact-unknown-section"
              >
                <div class="imp-section-head">
                  <h3>无法判定对象（{{ report.unknown_impact.length }} 项 · 不可忽略）</h3>
                  <span class="imp-hint">血缘无法解析或证据缺少快照，按保守契约单独列出</span>
                </div>

                <div class="imp-unknown-controls">
                  <div class="imp-filter-pills" role="group" aria-label="按对象类型筛选无法判定项">
                    <button
                      type="button"
                      class="imp-filter-pill"
                      :class="{ 'is-active': unknownFilter === 'all' }"
                      @click="unknownFilter = 'all'; unknownExpanded = false"
                    >
                      全部 ({{ report.unknown_impact.length }})
                    </button>
                    <button
                      v-for="grp in unknownKindGroups"
                      :key="grp.kind"
                      type="button"
                      class="imp-filter-pill"
                      :class="{ 'is-active': unknownFilter === grp.kind }"
                      @click="unknownFilter = grp.kind; unknownExpanded = false"
                    >
                      {{ grp.label }} ({{ grp.count }})
                    </button>
                  </div>
                  <div class="imp-reason-summary">
                    <span v-for="rc in unknownReasonGroups" :key="rc.code" class="imp-code-tag">
                      {{ rc.code }} × {{ rc.count }}
                    </span>
                  </div>
                </div>

                <ul class="imp-unknown-list">
                  <li v-for="(u, idx) in visibleUnknowns" :key="`${u.object_id}-${idx}`">
                    <span class="imp-pill is-unknown">{{ zhObjectKind(u.object_kind) }}</span>
                    <strong>{{ u.label }}</strong>
                    <code class="imp-code-tag">{{ u.reason_code }}</code>
                    <span class="imp-muted">{{ u.detail }}</span>
                  </li>
                </ul>

                <button
                  v-if="filteredUnknowns.length > UNKNOWN_PREVIEW_LIMIT"
                  type="button"
                  class="imp-expand-btn"
                  @click="unknownExpanded = !unknownExpanded"
                >
                  {{
                    unknownExpanded
                      ? '收起列表'
                      : `展开其余 ${filteredUnknowns.length - UNKNOWN_PREVIEW_LIMIT} 项（共 ${filteredUnknowns.length} 项）`
                  }}
                </button>
              </section>
            </template>
          </main>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.imp-page {
  display: flex;
  height: 100vh;
  width: 100vw;
  overflow: hidden;
  background: var(--color-void);
}
.imp-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  height: 100%;
  overflow: hidden;
}
.topbar {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-height: var(--topbar-h);
  padding: 0 var(--page-pad-x);
  background: rgba(255, 255, 255, 0.94);
  border-bottom: 1px solid var(--color-line);
}
.tb-left {
  display: flex;
  align-items: baseline;
  gap: 12px;
  min-width: 0;
}
.tb-title {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  color: var(--color-text);
}
.imp-tb-note {
  font-size: 13px;
  color: var(--color-muted);
}
.tb-action {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border: 1px solid var(--color-line);
  border-radius: 8px;
  background: var(--color-panel);
  color: var(--color-body);
  font-size: 13px;
  cursor: pointer;
}
.tb-action:hover {
  border-color: var(--color-accent);
  color: var(--color-accent);
}
.imp-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 16px var(--page-pad-x) 36px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.imp-presets-bar {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.imp-banner {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 14px;
  border: 1px solid rgba(29, 78, 216, 0.22);
  border-radius: 10px;
  background: var(--color-accent-soft);
  color: var(--color-text);
  font-size: 13px;
  line-height: 1.55;
}
.imp-preset-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}
.imp-preset-card {
  text-align: left;
  padding: 11px 13px;
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-panel);
  cursor: pointer;
  transition: border-color 0.15s, box-shadow 0.15s, background-color 0.15s;
}
.imp-preset-card:hover {
  border-color: rgba(29, 78, 216, 0.45);
  box-shadow: var(--shadow-xs);
}
.imp-preset-card.is-active {
  border-color: var(--color-accent);
  background: rgba(29, 78, 216, 0.04);
  box-shadow: 0 0 0 2px rgba(29, 78, 216, 0.1);
}
.imp-preset-title {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--color-accent);
  margin-bottom: 4px;
}
.imp-preset-desc {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.45;
  color: var(--color-muted);
}
.imp-workspace {
  display: grid;
  grid-template-columns: 316px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}
.imp-config-panel {
  border: 1px solid var(--color-line);
  border-radius: 12px;
  background: var(--color-panel);
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.imp-mode-tabs {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 4px;
  padding: 3px;
  border-radius: 9px;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-line);
}
.imp-mode-btn {
  padding: 6px 4px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: var(--color-muted);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.imp-mode-btn.is-active {
  background: var(--color-panel);
  border-color: rgba(29, 78, 216, 0.35);
  color: var(--color-accent);
}
.imp-form {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.imp-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12.5px;
  color: var(--color-body);
}
.imp-input {
  width: 100%;
  padding: 7px 10px;
  border: 1px solid var(--color-line);
  border-radius: 8px;
  background: var(--color-panel);
  color: var(--color-text);
  font-size: 13px;
}
.imp-row-2 {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}
.imp-baseline-box {
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--color-surface-subtle);
  border: 1px dashed var(--color-line);
  font-size: 12px;
  color: var(--color-muted);
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.imp-baseline-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.imp-reset-btn {
  padding: 1px 7px;
  border: 1px solid rgba(29, 78, 216, 0.35);
  border-radius: 6px;
  background: var(--color-panel);
  color: var(--color-accent);
  font-size: 11.5px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}
.imp-reset-btn:hover {
  background: var(--color-accent-soft);
}
.imp-diff-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 2px;
}
.imp-diff-chip {
  padding: 1px 7px;
  border-radius: 999px;
  background: #dbeafe;
  color: #1e40af;
  font-size: 11px;
  font-weight: 600;
}
.imp-checkbox {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 12.5px;
  color: var(--color-body);
  cursor: pointer;
}
.imp-form-footer {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding-top: 6px;
  border-top: 1px solid var(--color-line);
}
.imp-run-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 9px 14px;
  border: 0;
  border-radius: 9px;
  background: var(--color-accent);
  color: #fff;
  font-size: 13.5px;
  font-weight: 600;
  cursor: pointer;
}
.imp-run-btn:disabled {
  opacity: 0.6;
  cursor: wait;
}
.imp-err {
  margin: 0;
  padding: 8px 10px;
  border-radius: 8px;
  background: #fef2f2;
  color: #991b1b;
  font-size: 12.5px;
}
.imp-results {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
}
.imp-empty-state {
  padding: 56px 24px;
  border: 1px dashed var(--color-line);
  border-radius: 12px;
  background: var(--color-panel);
  text-align: center;
  color: var(--color-muted);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
}
.imp-empty-state h2 {
  margin: 0;
  font-size: 15px;
  color: var(--color-text);
}
.imp-empty-state p {
  margin: 0;
  font-size: 13px;
}
.imp-summary-card {
  padding: 14px 16px;
  border: 1px solid var(--color-line);
  border-radius: 12px;
  background: var(--color-panel);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.imp-summary-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.imp-summary-actions {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.imp-badge {
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 600;
}
.imp-badge.is-sim {
  background: #eff6ff;
  color: #1d4ed8;
}
.imp-badge.is-live {
  background: #ecfdf5;
  color: #065f46;
}
.imp-badge.is-source {
  background: var(--color-surface-subtle);
  color: var(--color-body);
}
.imp-hash {
  font-size: 11.5px;
  color: var(--color-muted);
}
.imp-copy-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 9px;
  border: 1px solid var(--color-line);
  border-radius: 7px;
  background: var(--color-surface-subtle);
  color: var(--color-body);
  font-size: 11.5px;
  font-weight: 500;
  cursor: pointer;
}
.imp-copy-btn:hover {
  border-color: var(--color-accent);
  color: var(--color-accent);
}
.imp-narrative-text {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.65;
  color: var(--color-text);
}
.imp-kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
}
.imp-kpi {
  padding: 12px 14px;
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-panel);
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.imp-kpi.is-danger {
  border-color: #fca5a5;
  background: #fef2f2;
}
.imp-kpi.is-warn {
  border-color: #fcd34d;
  background: #fffbeb;
}
.imp-kpi-label {
  font-size: 12px;
  color: var(--color-muted);
}
.imp-kpi-val {
  font-size: 22px;
  line-height: 1.2;
  color: var(--color-text);
}
.imp-kpi-sub {
  font-size: 11.5px;
  color: var(--color-muted);
}
.imp-radar-section,
.imp-table-card,
.imp-unknown-card {
  border: 1px solid var(--color-line);
  border-radius: 12px;
  background: var(--color-panel);
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.imp-section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
}
.imp-section-head h3 {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--color-text);
}
.imp-hint {
  font-size: 12px;
  color: var(--color-muted);
}
.imp-radar-stack {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.imp-inspector {
  border: 1px solid rgba(29, 78, 216, 0.22);
  border-radius: 10px;
  background: var(--color-surface-subtle);
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  font-size: 12.5px;
}
.imp-inspector-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
}
.imp-inspector-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.imp-inspector-sub {
  color: var(--color-muted);
  font-size: 12px;
}
.imp-inspector-tools {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.imp-inspector-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border: 1px solid var(--color-line);
  border-radius: 7px;
  background: var(--color-panel);
  color: var(--color-muted);
  cursor: pointer;
}
.imp-inspector-close:hover {
  border-color: var(--color-accent);
  color: var(--color-text);
}
.imp-inspector-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
  gap: 8px;
}
.imp-kv-card {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 8px 10px;
  border: 1px solid var(--color-line);
  border-radius: 8px;
  background: var(--color-panel);
}
.imp-kv-card.is-wide {
  grid-column: span 2;
}
.imp-kv-card > span:first-child {
  color: var(--color-muted);
  font-size: 11.5px;
}
.imp-kv-card code {
  padding: 2px 6px;
  border-radius: 5px;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-line);
  font-size: 11.5px;
  word-break: break-all;
}
.imp-deep-link {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 10px;
  border-radius: 8px;
  background: var(--color-accent-soft);
  color: var(--color-accent);
  font-size: 12px;
  font-weight: 600;
  text-decoration: none;
}
.imp-deep-link:hover {
  filter: brightness(0.96);
}
.imp-table-scroll {
  overflow-x: auto;
}
.imp-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12.5px;
}
.imp-table th,
.imp-table td {
  padding: 8px 10px;
  border-bottom: 1px solid var(--color-line);
  text-align: left;
  vertical-align: top;
}
.imp-table th {
  font-weight: 600;
  color: var(--color-muted);
  background: var(--color-surface-subtle);
}
.imp-table tr.is-clickable {
  cursor: pointer;
  transition: background-color 0.12s;
}
.imp-table tr.is-clickable:hover {
  background: rgba(29, 78, 216, 0.04);
}
.imp-table tr.is-critical {
  background: #fef2f2;
}
.imp-table tr.is-improved {
  background: #ecfdf5;
}
.imp-table tr.is-selected-row {
  box-shadow: inset 3px 0 0 var(--color-accent);
  background: rgba(29, 78, 216, 0.07);
}
.imp-expr-cell {
  font-size: 12px;
}
.imp-pill {
  display: inline-block;
  padding: 2px 7px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 600;
  width: fit-content;
}
.imp-pill.is-critical {
  background: #fee2e2;
  color: #991b1b;
}
.imp-pill.is-warning {
  background: #fef3c7;
  color: #92400e;
}
.imp-pill.is-improved {
  background: #d1fae5;
  color: #065f46;
}
.imp-pill.is-info {
  background: #dbeafe;
  color: #1e40af;
}
.imp-pill.is-unknown {
  background: #e2e8f0;
  color: #334155;
}
.imp-inline-link {
  color: var(--color-accent);
  font-weight: 600;
  text-decoration: none;
}
.imp-honesty-empty {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  border-radius: 10px;
  background: var(--color-surface-subtle);
  border: 1px solid var(--color-line);
  font-size: 13px;
  color: var(--color-body);
}
.imp-unknown-card {
  border-color: #cbd5e1;
  background: #f8fafc;
}
.imp-unknown-controls {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}
.imp-filter-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.imp-filter-pill {
  padding: 3px 9px;
  border: 1px solid var(--color-line);
  border-radius: 999px;
  background: var(--color-panel);
  color: var(--color-body);
  font-size: 11.5px;
  font-weight: 500;
  cursor: pointer;
}
.imp-filter-pill.is-active {
  border-color: var(--color-accent);
  background: var(--color-accent-soft);
  color: var(--color-accent);
  font-weight: 600;
}
.imp-reason-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.imp-unknown-list {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-size: 12.5px;
}
.imp-unknown-list li {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.imp-expand-btn {
  align-self: flex-start;
  padding: 5px 12px;
  border: 1px solid var(--color-line);
  border-radius: 8px;
  background: var(--color-panel);
  color: var(--color-accent);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.imp-expand-btn:hover {
  border-color: var(--color-accent);
  background: var(--color-accent-soft);
}
.imp-code-tag {
  padding: 1px 6px;
  border-radius: 4px;
  background: #e2e8f0;
  font-size: 11.5px;
}
.imp-muted {
  color: var(--color-muted);
}

@media (max-width: 1180px) {
  .imp-workspace {
    grid-template-columns: minmax(0, 1fr);
  }
  .imp-preset-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .imp-kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .imp-kv-card.is-wide {
    grid-column: span 1;
  }
}
</style>
