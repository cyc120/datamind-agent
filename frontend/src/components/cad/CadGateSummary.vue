<script setup lang="ts">
import type { CadFeatureGate } from '../../api/types'
import { gateReasonText, listText, orDash } from './cadCopy'

/**
 * 一道使用门槛（inspection_gate 或 review_gate）的完整呈现。
 *
 * WHY 必须把 excluded[] 连同原因列出来：门槛说「不可用」时，excluded 才是**理由**。
 * 只显示一个 needs_review 而不显示每条被排除的原因，读者会以为「再点一下就能过」，
 * 或者以为数据丢了；藏起拒绝理由等于把拒绝伪装成通过。
 */
defineProps<{
  gate: CadFeatureGate | null
  caption: string
  testid: string
}>()

/** 门槛状态的中文说法。后端只回 ready / blocked，界面不能把英文枚举直接甩给用户。 */
const GATE_STATUS_TEXT: Record<string, string> = {
  ready: '可用',
  blocked: '不可用',
}

function gateStatusText(status?: string | null): string {
  if (!status) return '未给出'
  return GATE_STATUS_TEXT[status] ?? status
}
</script>

<template>
  <div v-if="gate" class="cad-gate" :data-testid="testid">
    <p class="cad-gate-line">
      <span class="cad-gate-caption">{{ caption }}</span>
      状态 <b class="cad-gate-status" :class="gate.status === 'ready' ? 'cad-is-ready' : 'cad-is-blocked'">{{ gateStatusText(gate.status) }}</b>
      <span class="cad-gate-count">可用 {{ gate.features.length }} / 排除 {{ gate.excluded.length }}</span>
    </p>

    <p v-if="gate.reason" class="cad-gate-reason" data-testid="cad-gate-reason">
      整道门槛不可用：{{ gateReasonText(gate.reason) }}。
      这类冲突来自原文本身，复核或审批都消除不了它。
    </p>
    <p v-if="gate.reason" class="cad-gate-foot">
      服务端原因码：<code class="cad-code">{{ gate.reason }}</code>
    </p>

    <div class="cad-gate-cols">
      <div class="cad-gate-col">
        <h4>可被下游引用的要素（{{ gate.features.length }}）</h4>
        <p v-if="!gate.features.length" class="cad-hint">没有要素达到这道门槛。</p>
        <ul v-else class="cad-gate-list">
          <li v-for="f in gate.features" :key="f.feature_id" data-testid="cad-gate-eligible">
            <code class="cad-code">{{ f.feature_id }}</code>
            <span class="cad-gate-meta">
              {{ orDash(f.nominal_value) }} {{ f.unit || '' }}
              · 下 {{ orDash(f.lower) }} / 上 {{ orDash(f.upper) }}
              · 标注 <code class="cad-code">{{ orDash(f.annotation_handle) }}</code>
              → 目标 <code class="cad-code">{{ orDash(f.target_handle) }}</code>
            </span>
          </li>
        </ul>
        <p class="cad-gate-foot">
          上下界是<b>标注偏差</b>（名义值加减出来的），不是几何公差。
        </p>
      </div>

      <div class="cad-gate-col">
        <h4>被排除的要素（{{ gate.excluded.length }}）</h4>
        <p v-if="!gate.excluded.length" class="cad-hint">没有被排除的要素。</p>
        <ul v-else class="cad-gate-list">
          <li v-for="f in gate.excluded" :key="f.feature_id" data-testid="cad-gate-excluded">
            <code class="cad-code">{{ f.feature_id }}</code>
            <span class="cad-gate-meta">
              <code class="cad-code">{{ f.reason }}</code>
              {{ gateReasonText(f.reason) }}
            </span>
          </li>
        </ul>
        <p class="cad-gate-foot">
          排除原因照录原始代码：{{ listText(gate.excluded.map((f) => f.reason)) }}
        </p>
      </div>
    </div>
  </div>
  <p v-else class="cad-hint" :data-testid="testid">门槛数据尚未加载。</p>
</template>

<style scoped>
.cad-gate {
  border: 1px solid var(--color-line);
  border-radius: 12px;
  padding: 10px 12px;
  background: var(--color-surface-subtle);
  margin-bottom: 12px;
}
.cad-gate-line {
  margin: 0;
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 10px;
  font-size: 14px;
  color: var(--color-body);
}
.cad-gate-caption {
  font-weight: 600;
  color: var(--color-text);
}
.cad-gate-status {
  padding: 1px 9px;
  border-radius: 999px;
  font-size: 13.5px;
  font-weight: 500;
  border: 1px solid var(--color-line);
  background: var(--color-surface-sunken);
  color: var(--color-body);
}
.cad-gate-status.cad-is-ready {
  color: var(--color-ok);
  font-weight: 600;
  border-color: rgba(21, 128, 61, 0.22);
  background: var(--color-ok-soft);
}
.cad-gate-status.cad-is-blocked {
  color: var(--color-warn);
  font-weight: 600;
  border-color: rgba(180, 83, 9, 0.24);
  background: var(--color-warn-soft);
}
.cad-gate-count {
  color: var(--color-muted);
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}
.cad-gate-reason {
  margin: 8px 0 0;
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--color-warn);
}
.cad-gate-cols {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 12px;
  margin-top: 10px;
}
.cad-gate-col h4 {
  margin: 0 0 6px;
  font-size: 15px;
  font-weight: 600;
  color: var(--color-text);
}
.cad-gate-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.cad-gate-list li {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 6px 8px;
  border-radius: 8px;
  background: var(--color-panel);
  border: 1px solid var(--color-line);
}
.cad-gate-meta {
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--color-text);
  word-break: break-word;
}
.cad-gate-foot {
  margin: 6px 0 0;
  font-size: 13.5px;
  color: var(--color-text);
  line-height: 1.6;
}
.cad-hint {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--color-text);
}
.cad-code {
  font-family: var(--font-mono);
  font-size: 13.5px;
  background: var(--color-surface-sunken);
  border-radius: 5px;
  padding: 1px 5px;
  color: var(--color-text);
}
</style>
