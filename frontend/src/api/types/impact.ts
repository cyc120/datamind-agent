/* ═══ 变更爆炸半径雷达与反事实重放（/v1/impact/*，后端 datamind/impact.py）═══ */

export type ImpactKind = 'spec_revision' | 'document_version' | 'schema_column'

export type ImpactSeverity = 'critical' | 'warning' | 'improved' | 'info' | 'unknown'

export type ImpactSchemaChangeKind =
  | 'definition_change'
  | 'type_change'
  | 'unit_change'
  | 'rename_or_drop'

export interface ImpactSpecRevisionTarget {
  revision_id: string
  fact_id: string
  document_id: string
  part_id: string
  operation_no: string
  metric: string
  lower: string | null
  upper: string | null
  unit: string
  valid_from: string | null
  valid_to: string | null
  approval_status: string
}

export interface ImpactDocumentTarget {
  document_id: string
  title: string
  collection: string
  doc_version: number
  file_type: string
  status: string
}

export interface ImpactSchemaColumnItem {
  column_name: string
  data_type: string
  business_name: string
}

export interface ImpactSchemaTableItem {
  table_name: string
  columns: ImpactSchemaColumnItem[]
}

export interface ImpactSourceTarget {
  source_id: string
  name: string
  snapshot_id: string
  catalog_version: number
  tables: ImpactSchemaTableItem[]
}

export interface ImpactPreset {
  id: string
  title: string
  description: string
  payload: ImpactAnalyzeRequest
}

export interface ImpactTargetsResponse {
  engine_version: string
  industrial_available: boolean
  spec_revisions: ImpactSpecRevisionTarget[]
  documents: ImpactDocumentTarget[]
  sources: ImpactSourceTarget[]
  presets: ImpactPreset[]
}

export interface SpecRevisionImpactInput {
  kind: 'spec_revision'
  revision_id: string
  lower?: string | number | null
  upper?: string | number | null
  unit?: 'degC' | 'K' | null
  valid_from?: string | null
  valid_to?: string | null
  approval_status?: 'approved' | 'unapproved' | null
  revision_label?: string | null
  authority_overrides?: Record<string, 'production' | 'report'> | null
  summarize_with_llm?: boolean
}

export interface DocumentVersionImpactInput {
  kind: 'document_version'
  document_id: string
  target_version?: number | null
  scan_current_drift?: boolean
  summarize_with_llm?: boolean
}

export interface SchemaColumnImpactInput {
  kind: 'schema_column'
  source_id: string
  table_name: string
  column_name: string
  change_kind?: ImpactSchemaChangeKind
  summarize_with_llm?: boolean
}

export type ImpactAnalyzeRequest =
  | SpecRevisionImpactInput
  | DocumentVersionImpactInput
  | SchemaColumnImpactInput

export interface ImpactMeasurementSide {
  compliance: string
  agreement: string
  applicable_revision: string | null
  expression: string | null
  issue_reasons: string[]
}

export interface ImpactMeasurementDiff {
  measurement_id: string
  batch_id: string
  part_id: string
  operation_no: string
  produced_at: string | null
  measured_at: string | null
  raw_value: string
  raw_unit: string
  normalized_value: string | null
  normalized_unit: string
  flipped: boolean
  direction: 'worsened' | 'improved' | 'changed' | 'unchanged'
  severity: ImpactSeverity
  before: ImpactMeasurementSide
  after: ImpactMeasurementSide
}

export interface ImpactAffectedMetric {
  metric_id: string
  name: string
  source_id: string
  unit: string | null
  grain: string | null
  expression_sql: string | null
  match_reason: string
}

export interface ImpactAffectedRun {
  run_id: string
  question: string
  status: string
  started_at: string | null
  sql_hash?: string | null
  recorded_version?: string | null
  matched_outputs?: Array<{ output_column: string; kind: string }>
  reason: string
}

export interface ImpactAffectedWikiRef {
  evidence_ref_id: string
  source_kind: string | null
  source_ref: string | null
  document_version: number | null
  current_validity: string | null
  projected_validity: string | null
}

export interface ImpactAffectedWikiEntry {
  entry_id: string
  entry_type: string
  title: string
  publication_status: string
  current_validity: string | null
  projected_validity: string | null
  reasons: string[]
  linked_run_ids: string[]
  matched_refs: ImpactAffectedWikiRef[]
}

export interface ImpactAffectedAuthorityRule {
  rule_id: string
  decision: string
  selected_source: string | null
  part_id: string | null
  measurement_id: string | null
  basis_document_id: string | null
  reasons: string[]
}

export interface ImpactUnknownItem {
  object_kind: string
  object_id: string | null
  label: string
  reason_code: string
  detail: string
}

export interface ImpactBlastNode {
  id: string
  layer: 0 | 1 | 2 | 3
  kind: 'trigger' | 'measurement' | 'business_metric' | 'run' | 'wiki_entry' | 'authority_rule' | 'unknown_bucket'
  label: string
  subtitle: string
  severity: ImpactSeverity
  link: string | null
  meta: Record<string, any>
}

export interface ImpactBlastEdge {
  id: string
  src: string
  dst: string
  relation: string
  label: string
}

export interface ImpactSummary {
  total_evaluated: number
  flipped_count: number
  worsened_count: number
  improved_count: number
  affected_runs_count: number
  affected_wiki_entries_count: number
  affected_metrics_count: number
  affected_authority_rules_count: number
  unknown_count: number
  headline: string
}

export interface ImpactNarrative {
  text: string
  source: 'deterministic' | 'llm' | 'llm_fallback'
  grounded: boolean
  model: string | null
  fallback_reason: string | null
}

export interface ImpactReport {
  engine_version: string
  kind: ImpactKind
  read_only: boolean
  hypothetical: boolean
  target: Record<string, any>
  diff: Record<string, any>
  summary: ImpactSummary
  measurement_diffs: ImpactMeasurementDiff[]
  affected_metrics: ImpactAffectedMetric[]
  affected_runs: ImpactAffectedRun[]
  affected_wiki_entries: ImpactAffectedWikiEntry[]
  affected_authority_rules: ImpactAffectedAuthorityRule[]
  unknown_impact: ImpactUnknownItem[]
  blast_graph: {
    nodes: ImpactBlastNode[]
    edges: ImpactBlastEdge[]
  }
  narrative: ImpactNarrative
  boundaries: {
    no_database_mutation: boolean
    human_review_required: boolean
    empty_list_means: string
    lineage_is_static: boolean
  }
  report_sha256: string
}
