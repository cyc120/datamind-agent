<script setup lang="ts">
import type { CadFeatureGate, DrawingFeature } from '../../api/types'
import CadErrorNote from './CadErrorNote.vue'
import CadGateSummary from './CadGateSummary.vue'
import { gateReasonText, machineStatusText, orDash } from './cadCopy'
import type { CadErrorView } from './cadCopy'

/**
 * 「机器提取（原文/几何）」—— 本区只呈现**抽取器**的原始结果与它自己的门槛。
 *
 * ★ 本屏最重要的区分 ★
 * `features[].association_status` 是机器在解析时的判定，落库即**冻结**：人工复核
 * **不会**改写它（复核只往 association_reviews / review_gate 写）。所以这张表把
 * 关联状态标成「机器判定（冻结）」，把 review_gate 的结论单独放一列并注明来源。
 * 一旦把 association_status 渲染成人工结论，就是在篡改「谁做的决定」。
 */
const props = defineProps<{
  features: DrawingFeature[]
  inspectionGate: CadFeatureGate | null
  /** 人工复核叠加后的门槛：本表只引用它的**结论**，与机器状态分列显示 */
  reviewGate: CadFeatureGate | null
  selectedFeatureId: string | null
  loading: boolean
  error: CadErrorView | null
  versionLabel: string
}>()

const emit = defineEmits<{ (e: 'select-feature', featureId: string): void }>()

/** review_gate 对某条要素的结论：在 features[] 里 = 可用；在 excluded[] 里 = 连同原因。 */
function outcome(featureId: string): { kind: 'eligible' | 'excluded' | 'absent'; reason: string } {
  const gate = props.reviewGate
  if (!gate) return { kind: 'absent', reason: '' }
  if (gate.features.some((f) => f.feature_id === featureId)) return { kind: 'eligible', reason: '' }
  const excluded = gate.excluded.find((f) => f.feature_id === featureId)
  if (excluded) return { kind: 'excluded', reason: excluded.reason }
  // 既不在可用、也不在排除：服务端没有对它表态，**不能**当成可用。
  return { kind: 'absent', reason: '' }
}
</script>

<template>
  <section class="cad-section" data-testid="cad-machine-extraction">
    <h2 class="cad-sec-title">
      机器提取（原文/几何）<span class="cad-sec-tag">{{ versionLabel }}</span>
    </h2>

    <ul class="cad-note cad-emph" data-testid="cad-machine-note">
      <li>
        「机器关联状态」是抽取器解析原文时给出的判定，只有三种：
        <b>confirmed</b>（已确认）、<b>ambiguous</b>（有歧义）、<b>unresolved</b>（未消解）。
      </li>
      <li>
        这个判定<b>落库即冻结</b>：人工复核不会改写它，inspection_gate（检查门槛）也不会因为复核而变化。
      </li>
      <li>
        人工做出的结论只出现在下方「人工关联复核」区，落在 review_gate 与 association_reviews 两处。
      </li>
    </ul>
    <ul class="cad-note">
      <li>
        门槛冲突（如 <code>CAD_GEOMETRY_ANNOTATION_CONFLICT</code>）来自原文本身，不是抽取或复核造成的。
      </li>
      <li>
        本页唯一能做的人工动作是关联复核；它<b>消除不了</b>这类冲突，也不能把它「批准掉」。
      </li>
    </ul>

    <CadGateSummary
      :gate="inspectionGate"
      caption="原样抽取 · 对象一致性门槛"
      testid="cad-inspection-gate"
    />

    <CadErrorNote :error="error" testid="cad-features-error" />
    <p v-if="loading" class="cad-hint">正在读取要素…</p>
    <p v-else-if="!error && !features.length" class="cad-hint" data-testid="cad-features-empty">
      本版本没有解析出任何尺寸要素：没有可复核的对象，也没有可用的门槛条目。
    </p>
    <p v-else-if="!error && !reviewGate" class="cad-hint">复核门槛尚未加载：下方「使用门槛」列在拿到数据前一律显示为未表态。</p>

    <div v-if="features.length" class="cad-tablewrap">
      <table class="cad-table">
        <thead>
          <tr>
            <th>标注原文</th>
            <th>单位</th>
            <th>名义值</th>
            <th>下偏差</th>
            <th>上偏差</th>
            <th>候选目标圆</th>
            <th>机器选定目标</th>
            <th>机器关联状态（冻结）</th>
            <th>使用门槛（review_gate）</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="f in features"
            :key="f.feature_id"
            data-testid="cad-feature-row"
            :class="{ 'cad-is-selected': selectedFeatureId === f.feature_id }"
            @click="emit('select-feature', f.feature_id)"
          >
            <td class="cad-raw" :title="f.annotation_raw">
              <code>{{ f.annotation_raw }}</code>
              <span class="cad-fid">{{ f.feature_id }}</span>
            </td>
            <td>{{ orDash(f.unit) }}</td>
            <td>{{ orDash(f.nominal_value) }}</td>
            <td>{{ orDash(f.tolerance_lower) }}</td>
            <td>{{ orDash(f.tolerance_upper) }}</td>
            <td class="cad-cands">
              <span v-if="!f.target_candidates?.length">—（没有候选圆）</span>
              <code v-for="h in f.target_candidates" :key="h" class="cad-code">{{ h }}</code>
            </td>
            <td><code class="cad-code">{{ orDash(f.selected_target) }}</code></td>
            <td class="cad-status">{{ machineStatusText(f.association_status) }}</td>
            <td class="cad-gate-cell">
              <template v-if="outcome(f.feature_id).kind === 'eligible'">
                <span class="cad-pill cad-is-ok">可用</span>
              </template>
              <template v-else-if="outcome(f.feature_id).kind === 'excluded'">
                <span class="cad-pill cad-is-bad">被排除</span>
                <code class="cad-code">{{ outcome(f.feature_id).reason }}</code>
                <span class="cad-gate-why">{{ gateReasonText(outcome(f.feature_id).reason) }}</span>
              </template>
              <template v-else>
                <span class="cad-pill cad-is-muted">未表态</span>
                <span class="cad-gate-why">该要素既不在可用清单、也不在排除清单里，因此不视为可用</span>
              </template>
            </td>
            <td>
              <button
                class="cad-pick"
                type="button"
                data-testid="cad-feature-review-btn"
                @click.stop="emit('select-feature', f.feature_id)"
              >
                在复核区打开
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<style scoped>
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
  font-size: 15px;
  font-weight: 600;
  color: var(--color-text);
  letter-spacing: -0.01em;
  display: flex;
  align-items: baseline;
  gap: 10px;
}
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
  line-height: 1.75;
  color: var(--color-body);
}
.cad-emph {
  color: var(--color-body);
}
.cad-note {
  margin: 0 0 8px;
  padding: 0;
  max-width: 1000px;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 5px;
  font-size: 13.5px;
  line-height: 1.75;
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
.cad-note code {
  font-family: var(--font-mono);
  font-size: 13.5px;
  background: var(--color-surface-subtle);
  border-radius: 5px;
  padding: 1px 5px;
}
.cad-hint code {
  font-family: var(--font-mono);
  font-size: 13.5px;
  background: var(--color-surface-subtle);
  border-radius: 5px;
  padding: 1px 5px;
}
.cad-tablewrap {
  overflow-x: auto;
  border: 1px solid var(--color-line);
  border-radius: 10px;
}
.cad-table {
  border-collapse: collapse;
  width: 100%;
  font-size: 14px;
  min-width: 1180px;
}
.cad-table th,
.cad-table td {
  text-align: left;
  vertical-align: top;
  padding: 7px 10px;
  border-bottom: 1px solid var(--color-line);
  color: var(--color-body);
}
.cad-table th {
  color: var(--color-muted);
  font-weight: 500;
  background: var(--color-surface-subtle);
  white-space: nowrap;
}
.cad-table tbody tr {
  cursor: pointer;
}
.cad-table tbody tr:hover {
  background: var(--color-info-soft);
}
.cad-table tbody tr.cad-is-selected {
  background: var(--color-info-soft);
}
.cad-table tr:last-child td {
  border-bottom: 0;
}
.cad-raw {
  max-width: 220px;
}
.cad-raw code {
  display: block;
  font-family: var(--font-mono);
  white-space: normal;
  word-break: break-word;
}
.cad-fid {
  display: block;
  margin-top: 3px;
  font-size: 13.5px;
  color: var(--color-muted);
  font-family: var(--font-mono);
}
.cad-cands {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  max-width: 150px;
}
.cad-code {
  font-family: var(--font-mono);
  font-size: 13.5px;
  background: var(--color-surface-sunken);
  border-radius: 5px;
  padding: 1px 5px;
  color: var(--color-text);
  white-space: nowrap;
}
.cad-status {
  max-width: 190px;
  white-space: normal;
}
.cad-gate-cell {
  max-width: 260px;
}
.cad-gate-why {
  display: block;
  margin-top: 3px;
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--color-muted);
}
/* 要素状态徽标统一为浅底 + 深字 + 细描边 */
.cad-pill {
  display: inline-block;
  font-size: 13.5px;
  font-weight: 500;
  padding: 1px 9px;
  border-radius: 999px;
  border: 1px solid var(--color-line);
  background: var(--color-surface-sunken);
  color: var(--color-body);
  margin-bottom: 3px;
}
.cad-pill.cad-is-ok {
  color: var(--color-ok);
  font-weight: 600;
  border-color: rgba(21, 128, 61, 0.22);
  background: var(--color-ok-soft);
}
.cad-pill.cad-is-bad {
  color: var(--color-warn);
  font-weight: 600;
  border-color: rgba(180, 83, 9, 0.24);
  background: var(--color-warn-soft);
}
.cad-pill.cad-is-muted {
  color: var(--color-muted);
  font-weight: 500;
  border-color: var(--color-line);
  background: var(--color-surface-sunken);
}
/* 行内选择动作采用克制描边按钮，悬停高亮钴蓝 */
.cad-pick {
  font: inherit;
  font-size: 13.5px;
  font-weight: 500;
  padding: 4px 12px;
  border-radius: 8px;
  border: 1px solid rgba(29, 78, 216, 0.34);
  background: var(--color-panel);
  color: var(--color-accent);
  cursor: pointer;
  white-space: nowrap;
  transition: background 0.15s, border-color 0.15s, color 0.15s;
}
.cad-pick:hover {
  background: var(--color-accent);
  border-color: var(--color-accent);
  color: #ffffff;
}
</style>
