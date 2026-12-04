<script setup lang="ts">
import { computed } from 'vue'

import type { UploadDetail } from '../../api/types'
import { RETRY_HONESTY_TEXT, formatWhen, indexErrorText, parseErrorText, recognitionMismatch, recognitionText, statusLabel, statusTone, vectorIndexText } from './uploadHonesty'

/**
 * 一条上传的**详情**块（纯展示）。
 *
 * WHY 独立组件：详情字段多且都是「契约证据」——analysis / locator_stores / contract_url /
 * error_code / attempt——列表行只需要状态与索引三态。拆开后列表行不会因为详情渲染逻辑
 * 变长，详情也能单独被复核（同样的字段名、同样的缺口呈现）。
 *
 * 三条不许含糊的呈现规则：
 *   1. `unsupported_features` 渲染成「缺口：<codes>」。空数组**不等于**「格式全支持」，
 *      只说明解析器没有声明缺口，所以空的时候必须把这句话说出来；
 *   2. `contract_url` 只有在以 `/` 开头时才允许变成 href —— 绝对地址（或畸形值）一律
 *      以纯文本 + 警告显示，绝不把外链/畸形 URL 渲染成可点链接；
 *   3. `attempt` 与重试说明必须一起出现；页级缓存不代表索引完成。
 */
const props = defineProps<{
  detail: UploadDetail | null
  loading: boolean
  error: string
}>()

const analysis = computed(() => props.detail?.analysis ?? null)

/** analysis 里「有就显示」的契约元信息：后端不同适配器给的键不一样，缺了不编。 */
const ANALYSIS_EXTRA_LABELS: Record<string, string> = {
  contract_version: '契约版本（contract_version）',
  pages: '页数（pages）',
  layers: '图层（layers）',
}

const analysisExtras = computed(() => {
  const raw = (analysis.value ?? {}) as Record<string, unknown>
  return Object.entries(ANALYSIS_EXTRA_LABELS)
    .filter(([key]) => raw[key] !== undefined && raw[key] !== null && raw[key] !== '')
    .map(([key, label]) => ({ key, label, value: String(raw[key]) }))
})

/** block_types 是 Record<string, number>：按 key 排序，保证同一份数据每次渲染一致。 */
const blockTypes = computed(() => {
  const raw = analysis.value?.block_types
  if (!raw || typeof raw !== 'object') return []
  return Object.entries(raw as Record<string, number>)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([key, value]) => ({ key, value }))
})

const gaps = computed(() => {
  const fromDetail = Array.isArray(props.detail?.unsupported_features)
    ? props.detail!.unsupported_features
    : []
  const fromAnalysis = Array.isArray(analysis.value?.unsupported_features)
    ? analysis.value!.unsupported_features
    : []
  return Array.from(new Set([...fromDetail, ...fromAnalysis]))
})

const qualityFindings = computed(() =>
  Array.isArray(analysis.value?.quality_findings) ? analysis.value!.quality_findings : [],
)

const imageOcr = computed(() => analysis.value?.image_ocr ?? null)
const imageOcrProblems = computed(() =>
  (imageOcr.value?.regions ?? []).filter((region) => region.status === 'skipped' || region.status === 'failed'),
)
const IMAGE_OCR_REASONS: Record<string, string> = {
  OCR_ROTATED_PAGE_UNSUPPORTED: '暂不支持旋转页面',
  OCR_REGION_TOO_SMALL: '图片区域过小',
  OCR_REGION_TOO_LARGE: '图片区域过大，可能是背景',
  OCR_REGION_PIXEL_LIMIT: '图片像素超过上限',
  OCR_REGION_DUPLICATE: '与其他图片区域重复',
  OCR_REGION_TEXT_OVERLAY: '已有文字覆盖',
  OCR_REGION_COUNT_LIMIT: '达到本次区域数上限',
  OCR_REGION_PAGE_LIMIT: '达到单页识别上限',
  OCR_REGION_BUDGET_EXHAUSTED: '达到本次识别时限',
  OCR_TIMEOUT: '识别超时',
  OCR_FAILED: '识别失败',
}
function imageOcrReason(reason: string | null, status: string): string {
  if (!reason) return status === 'failed' ? '识别失败' : '已跳过'
  return IMAGE_OCR_REASONS[reason] ?? `处理失败（${reason}）`
}

const vectorIndex = computed(() => props.detail?.vector_index ?? '')

/** 契约链接：只认站内相对路径。 */
const contractHref = computed(() => {
  const url = props.detail?.contract_url
  if (typeof url !== 'string' || !url) return ''
  return url.startsWith('/') ? url : ''
})

const contractRaw = computed(() =>
  typeof props.detail?.contract_url === 'string' ? (props.detail!.contract_url as string) : '',
)

const approval = computed(() => props.detail?.approval ?? null)
</script>

<template>
  <section class="fud-detail" data-testid="files-detail">
    <p v-if="loading" class="fud-hint" data-testid="files-detail-loading">正在读取上传详情…</p>
    <p v-else-if="error" class="fud-error" data-testid="files-detail-error">{{ error }}</p>
    <p v-else-if="!detail" class="fud-hint">这条记录还没有读到详情。</p>

    <template v-else>
      <!-- ⓪ 概览：展开后先给一句话结论（解析状态 / 复核 / 可检索），字段明细在后。
           三件事各占一个徽标，互不冒充——这正是本屏存在的意义。 -->
      <div class="fud-head" data-testid="files-detail-summary">
        <span class="fud-hchip" :class="`tone-${statusTone(detail.status)}`">
          {{ statusLabel(detail.status) }}
        </span>
        <span class="fud-hchip" :class="detail.review_state === 'approved' ? 'tone-ok' : ''">
          {{ detail.review_state === 'approved' ? '已复核' : '未复核' }}
        </span>
        <span class="fud-hchip" :class="detail.searchable === true ? 'tone-ok' : 'tone-muted'">
          {{ detail.searchable === true ? '可检索' : '不可检索' }}
        </span>
        <span class="fud-hname" :title="detail.filename || ''">{{ detail.filename || '（接口未给出文件名）' }}</span>
      </div>

      <!-- ① 身份/来源：都是接口原值，缺失就写「未给出」 -->
      <div class="fud-grid">
        <div class="fud-row">
          <span class="fud-k">上传编号</span><code class="fud-v">{{ detail.upload_id }}</code>
        </div>
        <div class="fud-row">
          <span class="fud-k">任务编号</span><code class="fud-v">{{ detail.job_id }}</code>
        </div>
        <div class="fud-row">
          <span class="fud-k">文档编号</span><code class="fud-v">{{ detail.document_id }}</code>
        </div>
        <div class="fud-row">
          <span class="fud-k">声明类型（按扩展名）</span>
          <code class="fud-v">{{ detail.media_type || '未给出' }}</code>
        </div>
        <div class="fud-row">
          <span class="fud-k">实际识别（按文件签名）</span>
          <code class="fud-v" data-testid="files-detail-detected-type">
            {{ detail.media_type_detected || '未识别出签名' }}
          </code>
        </div>
        <div class="fud-row">
          <span class="fud-k">识别结果</span>
          <span
            class="fud-v"
            :class="{ 'fud-warn': recognitionMismatch(detail.recognition_state) }"
            data-testid="files-detail-recognition"
          >{{ recognitionText(detail.recognition_state) }}</span>
        </div>
        <div class="fud-row">
          <span class="fud-k">来源类别</span>
          <code class="fud-v">{{ detail.provenance || '未给出' }}</code>
        </div>
        <div class="fud-row">
          <span class="fud-k">源文件哈希</span>
          <code class="fud-v">{{ detail.source_sha256 || '未给出' }}</code>
        </div>
        <div class="fud-row">
          <span class="fud-k">解析器版本</span>
          <code class="fud-v">{{ detail.parser_version || '未给出（尚未解析）' }}</code>
        </div>
        <div class="fud-row">
          <span class="fud-k">所属集合</span><code class="fud-v">{{ detail.collection }}</code>
        </div>
        <div class="fud-row">
          <span class="fud-k">页数</span>
          <span class="fud-v">{{ detail.page_count == null ? '未给出' : detail.page_count }}</span>
        </div>
        <div class="fud-row">
          <span class="fud-k">状态</span>
          <span class="fud-v" data-testid="files-detail-status">
            {{ statusLabel(detail.status) }}
          </span>
        </div>
        <div class="fud-row">
          <span class="fud-k">创建时间</span>
          <span class="fud-v">{{ formatWhen(detail.created_at) || '未给出' }}</span>
        </div>
        <div class="fud-row">
          <span class="fud-k">开始时间</span>
          <span class="fud-v">{{ formatWhen(detail.started_at) || '未开始（排队中）' }}</span>
        </div>
        <div class="fud-row">
          <span class="fud-k">结束时间</span>
          <span class="fud-v">{{ formatWhen(detail.finished_at) || '未结束' }}</span>
        </div>
      </div>

      <!-- ② 解析分析：只在真的解析过之后才有内容 -->
      <div class="fud-block" data-testid="files-detail-analysis">
        <div class="fud-bt">解析分析</div>
        <div class="fud-grid">
          <div class="fud-row">
            <span class="fud-k">解析状态</span>
            <code class="fud-v">{{ analysis?.parse_status || '未给出' }}</code>
          </div>
          <div class="fud-row">
            <span class="fud-k">解析器</span>
            <code class="fud-v">{{ analysis?.adapter || '未给出' }}</code>
          </div>
          <div class="fud-row">
            <span class="fud-k">块数</span>
            <span class="fud-v">{{ analysis?.blocks ?? 0 }}</span>
          </div>
          <div class="fud-row">
            <span class="fud-k">写入的定位记录</span>
            <span class="fud-v">{{ analysis?.locators_written ?? 0 }}</span>
          </div>
          <div class="fud-row">
            <span class="fud-k">关系数</span>
            <span class="fud-v">{{ analysis?.relations ?? 0 }}</span>
          </div>
          <div v-for="extra in analysisExtras" :key="extra.key" class="fud-row">
            <span class="fud-k">{{ extra.label }}</span>
            <code class="fud-v">{{ extra.value }}</code>
          </div>
        </div>

        <p class="fud-line">
          <span class="fud-k2">块类型</span>
          <span v-if="blockTypes.length" class="fud-chips">
            <code v-for="bt in blockTypes" :key="bt.key" class="fud-chip">{{ bt.key }}×{{ bt.value }}</code>
          </span>
          <span v-else class="fud-v">未给出（这次解析没有产出块）</span>
        </p>

        <!-- 缺口：空数组 ≠ 全支持 -->
        <p class="fud-line" data-testid="files-detail-gaps">
          <span class="fud-k2">缺口</span>
          <span v-if="gaps.length" class="fud-chips">
            <code v-for="g in gaps" :key="g" class="fud-chip fud-chip-warn">缺口：{{ g }}</code>
          </span>
          <span v-else class="fud-v">无。没有声明缺口，不等于格式全都支持。</span>
        </p>

        <p class="fud-line" data-testid="files-detail-quality">
          <span class="fud-k2">质量发现</span>
          <span v-if="qualityFindings.length" class="fud-v">{{ qualityFindings.join('；') }}</span>
          <span v-else class="fud-v">无。没有报告发现，不代表解析没有问题。</span>
        </p>

        <div v-if="imageOcr" class="fud-block" data-testid="files-detail-image-ocr">
          <div class="fud-bt">混排页面图片文字识别</div>
          <p class="fud-note">
            发现 {{ imageOcr.total_regions }} 个图片区域；尝试 {{ imageOcr.attempted_regions }} 个，
            其中 {{ imageOcr.recognized_regions }} 个识别出文字（{{ imageOcr.recognized_blocks }} 块）；
            跳过 {{ imageOcr.skipped_regions }} 个，失败 {{ imageOcr.failed_regions }} 个。
            识别文字未经人工校验；图片文字识别不代表图表、公式或图片语义已经完整解析。
          </p>
          <p class="fud-note">
            本次上限：{{ imageOcr.limits.max_regions }} 个区域、{{ imageOcr.limits.budget_seconds }} 秒、
            每区域 {{ imageOcr.limits.max_pixels }} 像素<span v-if="imageOcr.limits.max_regions_per_page != null">、每页 {{ imageOcr.limits.max_regions_per_page }} 个区域</span>。
          </p>
          <details v-if="imageOcrProblems.length" class="fud-note">
            <summary>查看未处理或失败的区域</summary>
            <p>
              <span v-for="(region, i) in imageOcrProblems" :key="`${region.page_no}-${i}`">
                第 {{ region.page_no }} 页（{{ imageOcrReason(region.reason, region.status) }}）{{ i < imageOcrProblems.length - 1 ? '；' : '' }}
              </span>
            </p>
          </details>
          <p v-if="imageOcr.regions_truncated" class="fud-note">区域明细已截断，上方数量为全部区域的统计。</p>
        </div>
      </div>

      <!-- ③ 失败/重试与定位器 -->
      <div class="fud-block" data-testid="files-detail-failure">
        <div class="fud-row">
          <span class="fud-k">错误码</span>
          <code class="fud-v" :class="{ 'is-bad': !!detail.error_code }">
            {{ detail.error_code || '无' }}
          </code>
        </div>
        <p v-if="detail.error_code === 'UPLOAD_CHECKPOINT_WAVES_EXHAUSTED'" class="fud-warn">
          页面解析达到总处理次数上限，已保存的页面仍保留；文件尚未完整入库。
        </p>
        <!-- 其余解析失败码的措辞；上面的原始码已经单独呈现，这里只补一句「为什么」。
             总次数上限那条已有更具体的说法，不重复。 -->
        <p
          v-if="detail.error_code && detail.error_code !== 'UPLOAD_CHECKPOINT_WAVES_EXHAUSTED'"
          class="fud-warn"
          data-testid="files-detail-parse-error"
        >
          {{ parseErrorText(detail.error_code) }}
        </p>
        <div class="fud-row">
          <span class="fud-k">被领取次数</span>
          <span class="fud-v">{{ detail.attempt }} 次</span>
        </div>
        <p v-if="detail.page_checkpoint && detail.page_checkpoint.state !== 'unavailable'" class="fud-note" data-testid="files-detail-page-progress">
          已保存 {{ detail.page_checkpoint.completed_pages }} / {{ detail.page_checkpoint.total_pages }} 页的解析结果；
          页面全部保存后仍需完成图片识别、公式处理、校验与问答索引。
        </p>
        <p class="fud-note">{{ RETRY_HONESTY_TEXT }}</p>
        <div class="fud-row">
          <span class="fud-k">单波时限</span>
          <span class="fud-v" data-testid="files-detail-wave">
            {{ detail.wave_deadline_seconds }} 秒 · 已超时 {{ detail.wave_timeouts }} 次
          </span>
        </div>
        <div class="fud-row">
          <span class="fud-k">定位记录</span>
          <span class="fud-v" data-testid="files-detail-locators">
            契约块 {{ detail.locator_stores?.contract_blocks ?? 0 }} · 页式块
            {{ detail.locator_stores?.page_shaped ?? 0 }}
          </span>
        </div>
        <div class="fud-row">
          <span class="fud-k">向量索引</span>
          <span class="fud-v">
            <code>{{ vectorIndex || '未给出' }}</code>
            {{ vectorIndexText(vectorIndex) }}
          </span>
        </div>
        <div v-if="detail.chunk_count != null" class="fud-row">
          <span class="fud-k">切片行数</span>
          <span class="fud-v" data-testid="files-detail-chunk-count">{{ detail.chunk_count }}</span>
        </div>
        <p v-if="detail.index_error_code" class="fud-warn" data-testid="files-detail-index-error">
          {{ indexErrorText(detail.index_error_code) }}
        </p>
        <p v-if="detail.index_cleanup_error_code" class="fud-warn" data-testid="files-detail-index-cleanup-error">
          当前索引已写入，但旧向量清理未完成；旧向量不会作为当前文档证据，仍需后续清理。
        </p>
        <p v-if="detail.vector_index_note" class="fud-note">{{ detail.vector_index_note }}</p>

        <!-- 契约链接：只接受以 / 开头的站内相对路径 -->
        <p class="fud-line">
          <span class="fud-k2">解析契约</span>
          <a
            v-if="contractHref"
            class="fud-link"
            :href="contractHref"
            target="_blank"
            rel="noopener noreferrer"
            data-testid="files-contract-link"
          >
            查看解析契约
          </a>
          <span v-else class="fud-v">
            链接不可用：服务端给的地址不是站内路径，已按纯文本显示（原值：{{
              contractRaw || '未给出'
            }}）
          </span>
        </p>
      </div>

      <!-- ④ 复核记录 -->
      <div class="fud-block" data-testid="files-detail-approval">
        <div class="fud-bt">复核记录</div>
        <template v-if="approval">
          <div class="fud-grid">
            <div class="fud-row">
              <span class="fud-k">复核人</span>
              <span class="fud-v">{{ approval.display_name || approval.user_id || '未给出' }}</span>
            </div>
            <div class="fud-row">
              <span class="fud-k">复核时间</span>
              <span class="fud-v">{{ formatWhen(approval.approved_at) || '未给出' }}</span>
            </div>
            <div class="fud-row">
              <span class="fud-k">索引结果</span>
              <span class="fud-v">
                检索器{{ approval.indexed === true ? '读得到' : approval.indexed === false ? '读不到' : '：未给出' }}
                · 契约块 {{ approval.block_count ?? 0 }} · 文本块 {{ approval.chunk_count ?? 0 }}
              </span>
            </div>
          </div>
          <p v-if="approval.reason" class="fud-note">复核说明：{{ approval.reason }}</p>
        </template>
        <p v-else class="fud-v">尚未复核。</p>
      </div>
    </template>
  </section>
</template>

<style scoped>
/* 类名统一 fud- 前缀：Tailwind v4 的 @layer utilities 会生成同名工具类，
   撞上就会出现「只声明了部分属性、其余被工具类接管」的怪象（仓库已出过两次事故）。 */
.fud-detail {
  margin-top: 10px;
  padding: 15px 18px 18px;
  border: 1px solid var(--color-line);
  border-radius: 12px;
  background: var(--color-surface-subtle);
}
/* 概览条：三枚徽标 + 文件名，展开后第一眼看到的结论。 */
.fud-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding-bottom: 12px;
  margin-bottom: 12px;
  border-bottom: 1px solid var(--color-line);
}
.fud-hchip {
  font-size: 13.5px;
  font-weight: 500;
  line-height: 1.6;
  padding: 1px 10px;
  border-radius: 999px;
  border: 1px solid var(--color-line);
  background: var(--color-surface-sunken);
  color: var(--color-body);
  white-space: nowrap;
}
.fud-hchip.tone-ok {
  border-color: rgba(21, 128, 61, 0.2);
  background: var(--color-ok-soft);
  color: var(--color-ok);
}
.fud-hchip.tone-warn {
  border-color: rgba(180, 83, 9, 0.22);
  background: var(--color-warn-soft);
  color: var(--color-warn);
}
.fud-hchip.tone-bad {
  border-color: rgba(190, 18, 60, 0.22);
  background: var(--color-danger-soft);
  color: var(--color-danger);
}
.fud-hchip.tone-muted {
  border-color: var(--color-line);
  background: var(--color-surface-sunken);
  color: var(--color-muted);
}
.fud-hname {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--color-text);
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.fud-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
  gap: 3px 20px;
}
.fud-row {
  display: flex;
  align-items: baseline;
  gap: 8px;
  min-width: 0;
}
/* 字段名用正文字体（中文标签用等宽字体在 macOS 上字形很怪），
   统一 12px 灰、固定 116px，右侧值与「未给出」对齐成一列，方便竖向扫读。 */
.fud-k {
  flex-shrink: 0;
  width: 116px;
  font-size: 13.5px;
  color: var(--color-muted);
}
.fud-v {
  font-size: 13.5px;
  color: var(--color-text);
  word-break: break-all;
  line-height: 1.7;
}
code.fud-v,
.fud-v code {
  font-family: var(--font-mono);
}
.fud-v.is-bad {
  color: var(--color-danger);
}
.fud-block {
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px solid var(--color-line);
}
.fud-bt {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 15px;
  font-weight: 600;
  color: var(--color-text);
  letter-spacing: -0.01em;
  margin-bottom: 8px;
}
.fud-line {
  margin: 6px 0 0;
  display: flex;
  align-items: baseline;
  gap: 8px;
  flex-wrap: wrap;
}
.fud-k2 {
  flex-shrink: 0;
  font-size: 13.5px;
  color: var(--color-muted);
}
.fud-chips {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 5px;
}
.fud-chip {
  font-family: var(--font-mono);
  font-size: 13.5px;
  font-weight: 500;
  padding: 1px 9px;
  border-radius: 999px;
  border: 1px solid var(--color-line);
  background: var(--color-panel);
  color: var(--color-body);
}
.fud-chip-warn {
  border-color: rgba(180, 83, 9, 0.22);
  background: var(--color-warn-soft);
  color: var(--color-warn);
}
.fud-note {
  margin: 8px 0 0;
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--color-body);
  /* 这段文案里用 \n 分段，靠 pre-line 真的换行 */
  white-space: pre-line;
}
.fud-link {
  font-size: 13.5px;
  font-weight: 500;
  color: var(--color-accent);
  text-decoration: none;
}
.fud-link:hover {
  text-decoration: underline;
}
.fud-hint {
  margin: 0;
  font-size: 13.5px;
  color: var(--color-text);
}
.fud-error {
  margin: 0;
  font-size: 13.5px;
  color: var(--color-danger);
  word-break: break-all;
}
.fud-warn {
  margin: 8px 0 0;
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--color-warn);
  word-break: break-word;
}
</style>
