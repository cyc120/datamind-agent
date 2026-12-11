<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  confirmWikiEntryIdentity,
  publishWikiRevision,
  submitWikiReview,
} from '../../api/client'
import type {
  WikiAssertionStatus,
  WikiConfirmIdentityResult,
  WikiEntry,
  WikiPublishRevisionResult,
  WikiReviewAction,
  WikiReviewEvent,
  WikiRevision,
  WikiSubmitReviewInput,
  WikiSubmitReviewResult,
  WikiVerificationMethod,
} from '../../api/types'
import {
  makeRequestId,
  publicationChecklist,
  validateReviewPayload,
} from './wikiMutationPayload'
import AppIcon from '../ui/AppIcon.vue'

const props = defineProps<{
  entry: WikiEntry
  revision: WikiRevision
  reviewEvents: WikiReviewEvent[]
  userRoles: string[]
}>()

const emit = defineEmits<{
  reviewed: [result: WikiSubmitReviewResult]
  published: [result: WikiPublishRevisionResult]
  'identity-confirmed': [result: WikiConfirmIdentityResult]
  'reload-entry': []
}>()

const canReview = computed(() =>
  props.userRoles.includes('admin') || props.userRoles.includes('reviewer'),
)
const canPublishRole = computed(() =>
  props.userRoles.includes('admin') || props.userRoles.includes('approver'),
)

const checklist = computed(() =>
  publicationChecklist(props.entry, props.revision, props.reviewEvents),
)

/* ── 1) 追加复核表单 ─────────────────────────────────────────────────────── */
const reviewAction = ref<WikiReviewAction>('submit_review')
const fullRevisionScope = ref(true)
const selectedAssertionIds = ref<string[]>([])
const verdictAssertion = ref<'' | WikiAssertionStatus>('')
const verifyMethod = ref<WikiVerificationMethod>('human_review')
const verifyCoverage = ref('')
const verifyRuleVersion = ref('wiki-human-review-v1')
const accountingChecks = ref({
  source_integrity: true,
  entity_binding: true,
  rule_verification: false,
  source_authority: false,
})
const reviewNote = ref('')
const reviewBusy = ref(false)
const reviewError = ref('')
const reviewSuccess = ref('')

/* ── 2) pending 业务键确认表单 ─────────────────────────────────────────── */
const identityMethod = ref<'human_review' | 'approved_alias'>('human_review')
const identityEntityType = ref('part')
const identityCanonicalKey = ref('')
const identityAlias = ref('')
const identityNote = ref('')
const identityBusy = ref(false)
const identityError = ref('')
const identitySuccess = ref('')

/* ── 3) 发布控制（CAS）──────────────────────────────────────────────────── */
const publishNote = ref('')
const publishBusy = ref(false)
const publishError = ref('')
const publishSuccess = ref('')

watch(
  () => props.revision.revision_id,
  () => {
    reviewError.value = ''
    reviewSuccess.value = ''
    publishError.value = ''
    publishSuccess.value = ''
    identityError.value = ''
    identitySuccess.value = ''
    selectedAssertionIds.value = []
    verifyCoverage.value = `${props.entry.title} / ${props.revision.revision_id.slice(0, 12)}`
  },
  { immediate: true },
)

const REVIEW_ACTION_OPTIONS: Array<{ value: WikiReviewAction; label: string }> = [
  { value: 'submit_review', label: '提交复核（转为待复核）' },
  { value: 'approve_facts', label: '通过事实复核' },
  { value: 'request_changes', label: '退回修改（回到草稿）' },
  { value: 'reject_facts', label: '驳回事实主张' },
]

const VERDICT_OPTIONS: Array<{ value: '' | WikiAssertionStatus; label: string }> = [
  { value: '', label: '不修改主张核验状态' },
  { value: 'verified', label: '已核验（需填写核验依据）' },
  { value: 'insufficient', label: '证据不足' },
  { value: 'conflicted', label: '存在冲突' },
  { value: 'unverified', label: '未核验' },
]

function toggleAssertionId(id: string): void {
  if (selectedAssertionIds.value.includes(id)) {
    selectedAssertionIds.value = selectedAssertionIds.value.filter((item) => item !== id)
  } else {
    selectedAssertionIds.value = [...selectedAssertionIds.value, id]
  }
}

async function onSubmitReview(): Promise<void> {
  reviewError.value = ''
  reviewSuccess.value = ''
  const payload: WikiSubmitReviewInput = {
    request_id: makeRequestId('review'),
    revision_id: props.revision.revision_id,
    expected_head_revision_id: props.entry.head_revision_id ?? null,
    action: reviewAction.value,
    scope: {
      full_revision: fullRevisionScope.value,
      assertion_ids: fullRevisionScope.value ? [] : selectedAssertionIds.value,
    },
    verdict: verdictAssertion.value ? { assertion: verdictAssertion.value } : {},
    basis: {
      method: verifyMethod.value,
      coverage: verifyCoverage.value.trim(),
      rule_version: verifyRuleVersion.value.trim(),
      evidence_ref_ids: (props.revision.citations ?? []).map((c) => c.evidence_ref_id).filter(Boolean),
      accounting: {
        source_integrity: { checked: accountingChecks.value.source_integrity },
        entity_binding: { checked: accountingChecks.value.entity_binding },
        rule_verification: { checked: accountingChecks.value.rule_verification },
        source_authority: { checked: accountingChecks.value.source_authority },
      },
    },
    note: reviewNote.value.trim() || null,
  }
  const errors = validateReviewPayload(payload)
  if (errors.length) {
    reviewError.value = errors.join(' ')
    return
  }
  reviewBusy.value = true
  try {
    const result = await submitWikiReview(props.entry.entry_id, payload)
    reviewNote.value = ''
    reviewSuccess.value = `已追加复核记录（${result.review_event.review_event_id.slice(0, 12)}…）。`
    emit('reviewed', result)
  } catch (err: any) {
    const code = String(err?.errorCode || '')
    if (code === 'WIKI_VERSION_CONFLICT') {
      reviewError.value = '当前发布头已变化（WIKI_VERSION_CONFLICT），请先重新读取最新词条后再提交复核。'
    } else if (code === 'WIKI_PERMISSION_DENIED') {
      reviewError.value = '无复核权限（WIKI_PERMISSION_DENIED）：需要 reviewer 或 admin 角色。'
    } else {
      reviewError.value = err?.message || '提交复核失败。'
    }
  } finally {
    reviewBusy.value = false
  }
}

async function onConfirmIdentity(): Promise<void> {
  identityError.value = ''
  identitySuccess.value = ''
  if (identityMethod.value === 'human_review' && (!identityEntityType.value.trim() || !identityCanonicalKey.value.trim())) {
    identityError.value = '人工确认需要填写实体类别（entity_type）与规范业务键（canonical_entity_key）。'
    return
  }
  if (identityMethod.value === 'approved_alias' && !identityAlias.value.trim()) {
    identityError.value = '按已批准别名确认时必须填写别名。'
    return
  }
  identityBusy.value = true
  try {
    const result = await confirmWikiEntryIdentity(props.entry.entry_id, {
      revision_id: props.revision.revision_id,
      method: identityMethod.value,
      entity_type: identityEntityType.value.trim() || null,
      canonical_entity_key: identityMethod.value === 'human_review' ? identityCanonicalKey.value.trim() : null,
      alias: identityMethod.value === 'approved_alias' ? identityAlias.value.trim() : null,
      note: identityNote.value.trim() || null,
    })
    identitySuccess.value = '业务键已确认为 confirmed，并已记录复核日志。'
    emit('identity-confirmed', result)
  } catch (err: any) {
    identityError.value = err?.message || '确认业务键失败。'
  } finally {
    identityBusy.value = false
  }
}

async function onPublish(): Promise<void> {
  publishError.value = ''
  publishSuccess.value = ''
  publishBusy.value = true
  try {
    const result = await publishWikiRevision(props.entry.entry_id, {
      request_id: makeRequestId('pub'),
      revision_id: props.revision.revision_id,
      expected_head_revision_id: props.entry.head_revision_id ?? null,
      note: publishNote.value.trim() || null,
    })
    publishNote.value = ''
    const conflictCount = result.publication.conflicted_assertions?.length ?? 0
    publishSuccess.value = conflictCount
      ? `版本已发布（含 ${conflictCount} 条未裁决冲突主张，已按说明词条保留双方依据）。`
      : '版本已成功发布为当前发布头。'
    emit('published', result)
  } catch (err: any) {
    const code = String(err?.errorCode || '')
    if (code === 'WIKI_VERSION_CONFLICT') {
      publishError.value = '发布头已被并发更新（WIKI_VERSION_CONFLICT），未覆盖他人发布结果；请重新读取后重试。'
    } else if (code === 'WIKI_REVIEW_REQUIRED') {
      publishError.value = '该版本尚无复核记录（WIKI_REVIEW_REQUIRED），请先由 reviewer 追加复核。'
    } else if (code === 'WIKI_ENTRY_IDENTITY_PENDING') {
      publishError.value = '实体键仍为待人工确认（WIKI_ENTRY_IDENTITY_PENDING），请先确认业务键。'
    } else if (code === 'WIKI_PERMISSION_DENIED') {
      publishError.value = '无发布权限（WIKI_PERMISSION_DENIED）：发布需要 approver 或 admin 角色（reviewer 不含发布权限）。'
    } else {
      publishError.value = err?.message || '发布失败。'
    }
  } finally {
    publishBusy.value = false
  }
}
</script>

<template>
  <section class="wrp-card" data-testid="wiki-review-publish-panel" aria-label="编审与发布工作流">
    <header class="wrp-band">
      <div class="wrp-band-left">
        <span class="wrp-band-ico" aria-hidden="true"><AppIcon name="shield" :size="16" /></span>
        <div class="wrp-band-copy">
          <h2 class="wrp-title">
            <span>复核与发布</span>
            <span class="wrp-role-pill">编审工作流</span>
          </h2>
          <span class="wrp-band-note">先完成业务键确认与追加复核，再执行 CAS 发布</span>
        </div>
      </div>
    </header>

    <div class="wrp-content">
    <!-- ── A. pending 业务键确认（仅 confirmation='pending' 时展示）───────── -->
    <details v-if="entry.confirmation === 'pending'" class="wrp-fold wrp-fold-warn" open>
      <summary>实体键待人工确认（确认后才可发布）</summary>
      <div class="wrp-body">
        <p v-if="!canReview" class="wrp-muted">当前账号无 <code>reviewer</code> / <code>admin</code> 角色，无法确认业务键。</p>
        <template v-else>
          <div class="wrp-radios">
            <label><input v-model="identityMethod" type="radio" value="human_review" /> 人工输入规范键</label>
            <label><input v-model="identityMethod" type="radio" value="approved_alias" /> 匹配已批准别名</label>
          </div>
          <template v-if="identityMethod === 'human_review'">
            <label class="wrp-field">
              <span>实体类别 entity_type</span>
              <input v-model="identityEntityType" type="text" class="wrp-input" placeholder="例如：part / device" />
            </label>
            <label class="wrp-field">
              <span>规范业务键 canonical_entity_key</span>
              <input v-model="identityCanonicalKey" type="text" class="wrp-input" placeholder="例如：A102" />
            </label>
          </template>
          <label v-else class="wrp-field">
            <span>已批准别名 alias</span>
            <input v-model="identityAlias" type="text" class="wrp-input" placeholder="输入 entity_aliases 中已批准的别名" />
          </label>
          <label class="wrp-field">
            <span>确认备注（可选）</span>
            <input v-model="identityNote" type="text" class="wrp-input" />
          </label>
          <p v-if="identityError" class="wrp-error" role="alert">{{ identityError }}</p>
          <p v-if="identitySuccess" class="wrp-ok" role="status">{{ identitySuccess }}</p>
          <button
            type="button"
            class="wrp-btn"
            :disabled="identityBusy"
            data-testid="confirm-identity-submit"
            @click="onConfirmIdentity"
          >{{ identityBusy ? '确认中…' : '确认业务键' }}</button>
        </template>
      </div>
    </details>

    <!-- ── B. 追加复核记录（reviewer / admin）────────────────────────────── -->
    <details class="wrp-fold" :open="canReview && !checklist.hasReviewEvent">
      <summary>追加复核结果（只追加、不可修改）</summary>
      <div class="wrp-body">
        <p v-if="!canReview" class="wrp-muted">当前账号角色不包含 <code>reviewer</code> 或 <code>admin</code>，仅可只读查看复核记录。</p>
        <template v-else>
          <label class="wrp-field">
            <span>复核动作</span>
            <select v-model="reviewAction" class="wrp-input" data-testid="review-action-select">
              <option v-for="opt in REVIEW_ACTION_OPTIONS" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
            </select>
          </label>

          <label class="wrp-check">
            <input v-model="fullRevisionScope" type="checkbox" />
            <span>作用范围为整版（包含本版全部主张）</span>
          </label>

          <div v-if="!fullRevisionScope" class="wrp-assertion-picks">
            <p v-if="!revision.assertions?.length" class="wrp-muted">本版本没有可勾选的结构化主张，请勾选「整版范围」。</p>
            <label v-for="a in revision.assertions" :key="a.assertion_id" class="wrp-check">
              <input
                type="checkbox"
                :checked="selectedAssertionIds.includes(a.assertion_id)"
                @change="toggleAssertionId(a.assertion_id)"
              />
              <span>{{ a.metric || a.assertion_id }}（{{ a.raw_value ?? '—' }} {{ a.raw_unit ?? '' }}）</span>
            </label>
          </div>

          <label class="wrp-field">
            <span>主张核验裁决</span>
            <select v-model="verdictAssertion" class="wrp-input" data-testid="review-verdict-select">
              <option v-for="opt in VERDICT_OPTIONS" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
            </select>
          </label>

          <div v-if="verdictAssertion === 'verified'" class="wrp-verify-box">
            <p class="wrp-muted">标注「已核验」需补齐核验依据（操作者与时间由服务端写入；语义蕴含项恒保持未独立验证）。</p>
            <label class="wrp-field">
              <span>核验方法</span>
              <select v-model="verifyMethod" class="wrp-input">
                <option value="human_review">人工复核（human_review）</option>
                <option value="rule_engine">规则校验（rule_engine）</option>
              </select>
            </label>
            <label class="wrp-field">
              <span>覆盖范围 coverage</span>
              <input v-model="verifyCoverage" type="text" class="wrp-input" />
            </label>
            <label class="wrp-field">
              <span>规则版本 rule_version</span>
              <input v-model="verifyRuleVersion" type="text" class="wrp-input" />
            </label>
            <fieldset class="wrp-accounting">
              <legend>核验记账项（四项分别记账）</legend>
              <label class="wrp-check"><input v-model="accountingChecks.source_integrity" type="checkbox" /> 来源完整性（source_integrity）</label>
              <label class="wrp-check"><input v-model="accountingChecks.entity_binding" type="checkbox" /> 实体绑定（entity_binding）</label>
              <label class="wrp-check"><input v-model="accountingChecks.rule_verification" type="checkbox" /> 规则核验（rule_verification）</label>
              <label class="wrp-check"><input v-model="accountingChecks.source_authority" type="checkbox" /> 来源权威核对（source_authority）</label>
            </fieldset>
          </div>

          <label class="wrp-field">
            <span>复核备注</span>
            <textarea v-model="reviewNote" class="wrp-input" rows="2" placeholder="写明核对依据或退回理由" />
          </label>

          <p v-if="reviewError" class="wrp-error" role="alert" data-testid="review-error">
            {{ reviewError }}
            <button type="button" class="wrp-inline-btn" @click="emit('reload-entry')">重新读取</button>
          </p>
          <p v-if="reviewSuccess" class="wrp-ok" role="status" data-testid="review-success">{{ reviewSuccess }}</p>

          <button
            type="button"
            class="wrp-btn"
            :disabled="reviewBusy"
            data-testid="review-submit"
            @click="onSubmitReview"
          >{{ reviewBusy ? '提交中…' : '提交复核记录' }}</button>
        </template>
      </div>
    </details>

    <!-- ── C. 发布此版本（approver / admin，CAS）────────────────────────── -->
    <div class="wrp-publish-box">
      <h3 class="wrp-sub">发布当前版本</h3>
      <ul class="wrp-checklist">
        <li class="wrp-check-item" :class="checklist.identityConfirmed ? 'is-pass' : 'is-block'">
          <span class="wrp-check-badge" aria-hidden="true">{{ checklist.identityConfirmed ? '✓' : '!' }}</span>
          <span>{{ checklist.identityConfirmed ? '业务键已确认' : '业务键待确认（pending）' }}</span>
        </li>
        <li class="wrp-check-item" :class="checklist.hasReviewEvent ? 'is-pass' : 'is-block'">
          <span class="wrp-check-badge" aria-hidden="true">{{ checklist.hasReviewEvent ? '✓' : '!' }}</span>
          <span>{{ checklist.hasReviewEvent ? `已有 ${reviewEvents.length} 条复核记录` : '尚无复核记录' }}</span>
        </li>
        <li v-if="checklist.hasConflictedAssertions" class="wrp-check-item is-warn">
          <span class="wrp-check-badge" aria-hidden="true">!</span>
          <span>包含 {{ checklist.conflictedCount }} 条未裁决冲突主张（允许作为冲突说明词条发布，双方依据将保留）</span>
        </li>
      </ul>

      <p v-if="checklist.isAlreadyHead" class="wrp-ok">当前版本已是最新正式发布头。</p>
      <p v-else-if="!canPublishRole" class="wrp-muted">
        发布操作需要 <code>approver</code> 或 <code>admin</code> 角色（角色扁平，<code>reviewer</code> 不自动拥有发布权限）。
      </p>
      <template v-else>
        <label class="wrp-field">
          <span>发布备注（可选）</span>
          <input v-model="publishNote" type="text" class="wrp-input" placeholder="例如：已核对全部关键指标，批准发布" />
        </label>
        <p v-if="publishError" class="wrp-error" role="alert" data-testid="publish-error">
          {{ publishError }}
          <button type="button" class="wrp-inline-btn" @click="emit('reload-entry')">刷新</button>
        </p>
        <p v-if="publishSuccess" class="wrp-ok" role="status" data-testid="publish-success">{{ publishSuccess }}</p>
        <button
          type="button"
          class="wrp-btn wrp-btn-primary"
          :disabled="publishBusy || !checklist.canPublish"
          data-testid="publish-submit"
          @click="onPublish"
        >{{ publishBusy ? '发布中…' : '发布此版本（CAS）' }}</button>
      </template>
    </div>
    </div>
  </section>
</template>

<style scoped>
.wrp-card {
  border: 1px solid var(--color-line);
  border-radius: 14px;
  background: var(--color-panel);
  box-shadow: var(--shadow-card);
  display: flex;
  flex-direction: column;
  scroll-margin-top: 12px;
}
.wrp-band {
  padding: 12px 16px;
  border-bottom: 1px solid var(--color-line);
  border-radius: 13px 13px 0 0;
  background: var(--color-panel);
}
.wrp-band-left {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}
.wrp-band-ico {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 8px;
  border: 0;
  background: var(--color-info-soft);
  color: var(--color-accent);
  flex-shrink: 0;
  margin-top: 1px;
}
.wrp-band-copy {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.wrp-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin: 0;
  font-size: 15px;
  font-weight: 650;
  color: var(--color-text);
}
.wrp-role-pill {
  padding: 1px 8px;
  border-radius: 6px;
  border: 0;
  background: var(--color-info-soft);
  color: var(--color-info);
  font-size: 13.5px;
  font-weight: 500;
  line-height: 1.4;
}
.wrp-band-note {
  font-size: 13.5px;
  color: var(--color-muted);
  line-height: 1.5;
}
.wrp-content {
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.wrp-sub {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--color-text);
}
.wrp-fold {
  border: 1px solid var(--color-line);
  border-radius: 10px;
  background: var(--color-surface-subtle);
  padding: 9px 12px;
}
.wrp-fold-warn {
  border-color: var(--color-line);
  background: var(--color-warn-soft);
}
.wrp-fold > summary {
  cursor: pointer;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--color-text);
}
.wrp-body {
  display: flex;
  flex-direction: column;
  gap: 9px;
  margin-top: 10px;
}
.wrp-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 13.5px;
  color: var(--color-body);
}
.wrp-input {
  width: 100%;
  box-sizing: border-box;
  padding: 7px 9px;
  border: 1px solid var(--color-line-strong);
  border-radius: 8px;
  background: var(--color-panel);
  color: var(--color-text);
  font: inherit;
  font-size: 13.5px;
}
.wrp-radios {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 14px;
  font-size: 13.5px;
}
.wrp-check {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  font-size: 13.5px;
  color: var(--color-body);
  cursor: pointer;
}
.wrp-assertion-picks,
.wrp-verify-box {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 12px;
  border: 1px solid var(--color-line);
  border-radius: 9px;
  background: var(--color-panel);
}
.wrp-accounting {
  border: 1px dashed var(--color-line-strong);
  border-radius: 8px;
  padding: 8px 10px;
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.wrp-accounting legend {
  font-size: 13.5px;
  color: var(--color-muted);
  padding: 0 4px;
}
.wrp-publish-box {
  border-top: 1px solid var(--color-line);
  padding-top: 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.wrp-checklist {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 13.5px;
  color: var(--color-body);
}
.wrp-check-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 6px 10px;
  border-radius: 8px;
  border: 0;
  background: var(--color-surface-subtle);
}
.wrp-check-item.is-pass {
  background: var(--color-ok-soft);
  color: var(--color-ok);
}
.wrp-check-item.is-block {
  background: var(--color-surface-sunken);
  color: var(--color-body);
}
.wrp-check-item.is-warn {
  background: var(--color-warn-soft);
  color: var(--color-warn);
}
.wrp-check-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.85);
  border: 1px solid currentColor;
  font-size: 13.5px;
  font-weight: 700;
  line-height: 1;
  flex-shrink: 0;
}
.wrp-muted {
  margin: 0;
  font-size: 13.5px;
  color: var(--color-muted);
}
.wrp-error {
  margin: 0;
  padding: 7px 10px;
  border-radius: 8px;
  background: var(--color-danger-soft);
  font-size: 13.5px;
  color: var(--color-danger);
}
.wrp-ok {
  margin: 0;
  padding: 7px 10px;
  border-radius: 8px;
  background: var(--color-ok-soft);
  font-size: 13.5px;
  color: var(--color-ok);
  font-weight: 500;
}
.wrp-inline-btn {
  margin-left: 6px;
  padding: 2px 8px;
  border: 1px solid var(--color-line-strong);
  border-radius: 6px;
  background: var(--color-panel);
  color: var(--color-danger);
  font: inherit;
  font-size: 13.5px;
  cursor: pointer;
}
.wrp-btn {
  align-self: flex-start;
  padding: 6px 14px;
  min-height: 36px;
  border: 1px solid var(--color-line-strong);
  border-radius: 8px;
  background: var(--color-panel);
  color: var(--color-accent);
  font: inherit;
  font-size: 13.5px;
  font-weight: 600;
  cursor: pointer;
}
.wrp-btn:hover:not(:disabled) {
  border-color: var(--color-line-strong);
  background: var(--color-surface-subtle);
}
.wrp-btn-primary {
  border: 0;
  background: var(--color-accent);
  color: #ffffff;
}
.wrp-btn-primary:hover:not(:disabled) {
  background: var(--color-accent-hover);
  color: #ffffff;
}
.wrp-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
