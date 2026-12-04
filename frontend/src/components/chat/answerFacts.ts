/**
 * 答案的「执行事实」：**跑过了 ≠ 语义验证过了**。
 *
 * 服务端一直在发这些字段，前端此前一个都没读：
 *
 *   * `sql_result.executed` / `semantically_verified` / `verification_contract` /
 *     `verification_reasons` —— `sql_engine.semantic_verification` 的 docstring 写得很直白：
 *     「把『已执行』与『语义已验证』分开暴露，弱校验不产出强结论」，并且
 *     「零售销售额问题要求完整指标 AST 契约……其余问题当前只校验了时间参数与字段
 *     （`time_scope_only`），**不能**声称语义已验证」。
 *   * `turns_used` —— agent.py 里那句注释同样直白：「Honest, per-request count of the history
 *     turns the answering model received. It is 0 whenever no generation step ran … never a
 *     default that pretends the model saw a transcript.」
 *
 * 对一个问数应用来说，最坏的情况不是「查不出来」，而是**数字对了、指标口径错了**还显示成
 * 一切正常。所以这里只做两件事：把契约名翻成人话、把「弱校验」明确标成未验证并给出原因；
 * 拿不到字段时**什么都不说**（不猜、不默认成通过）。
 */

export interface SqlVerificationShape {
  executed?: boolean
  semantically_verified?: boolean
  verification_contract?: string
  verification_reasons?: string[]
}

export type FactTone = 'ok' | 'warn' | 'none'

export interface AnswerFact {
  tone: FactTone
  text: string
  title: string
}

const CONTRACT_TEXT: Record<string, string> = {
  industrial_frame_contract: '工业问题帧契约',
  retail_metric_ast_contract: '零售指标 AST 契约',
  time_scope_only: '只校验了时间范围（弱校验）',
}

/** 弱校验时服务端会往 reasons 里塞这句；界面据此给出「为什么算未验证」。 */
export const WEAK_CONTRACT_MARK = 'SEMANTIC_CONTRACT_WEAK'

export const VERIFIED_TITLE =
  '这次查询在强契约下通过了语义校验：指标口径（投影/时间/状态/粒度等）被逐项核对过。'
export const UNVERIFIED_TITLE =
  '这次查询**执行成功**，但语义没有被强契约验证——数字可能是对的，指标口径未必。请对照来源口径核对。'

function contractText(contract?: string): string {
  if (typeof contract !== 'string' || !contract.trim()) return ''
  return CONTRACT_TEXT[contract] ?? contract
}

/** 从 `sql_result` 里取出「语义校验」这一条事实；没有相关字段时返回 none（不显示）。 */
export function verificationFact(sql?: SqlVerificationShape | null): AnswerFact {
  if (!sql || typeof sql !== 'object') return { tone: 'none', text: '', title: '' }
  const contract = contractText(sql.verification_contract)
  if (typeof sql.semantically_verified !== 'boolean') {
    // 只说了「执行过」而没有语义结论：**不要**把它说成已验证
    return sql.executed === true
      ? {
          tone: 'warn',
          text: '语义未校验',
          title: '这次查询执行成功，但服务端没有给出语义校验结论（不等于口径正确）。',
        }
      : { tone: 'none', text: '', title: '' }
  }
  if (sql.semantically_verified) {
    return {
      tone: 'ok',
      text: contract ? `语义已校验（${contract}）` : '语义已校验',
      title: VERIFIED_TITLE,
    }
  }
  const reasons = Array.isArray(sql.verification_reasons)
    ? sql.verification_reasons.filter((item): item is string => typeof item === 'string' && item.trim() !== '')
    : []
  const weak = reasons.find((reason) => reason.includes(WEAK_CONTRACT_MARK))
  const detail = weak ? '只校验了时间范围，指标口径未验证' : (reasons[0] ?? '服务端没有给出原因')
  return {
    tone: 'warn',
    text: contract ? `语义未验证（${contract}）` : '语义未验证',
    title: `${UNVERIFIED_TITLE}\n原因：${detail}`,
  }
}

export const CONTEXT_UNUSED_TITLE =
  '本次请求带上了上文，但服务端的这次回答没有把历史轮次交给模型（例如工业核验/需要澄清这类不走向量生成的路径）。'

/**
 * 「上文实际用了几轮」。
 *
 * 只在**我们确实带了上文**时才显示：第一次提问没有上文，显示「未使用上文」是噪音。
 * `turnsUsed` 由服务端给出（`turns_used`），0 与「没带上文」是两件事，必须分开说。
 */
export function contextFact(historyEntries?: number | null, turnsUsed?: number | null): AnswerFact {
  const sent = typeof historyEntries === 'number' && Number.isFinite(historyEntries) ? historyEntries : 0
  const used = typeof turnsUsed === 'number' && Number.isFinite(turnsUsed) ? turnsUsed : 0
  // used > 0 本身就是**证明**：服务端确实把历史轮次交给了模型（哪怕这是回放、我们没记 historySent）。
  if (used > 0) {
    return {
      tone: 'ok',
      text: `使用上文 ${used} 轮`,
      title: sent > 0
        ? `服务端把 ${used} 轮历史问答交给了这次回答的模型（本次共带上 ${sent} 条上文消息）。`
        : `服务端把 ${used} 轮历史问答交给了这次回答的模型。`,
    }
  }
  // used == 0 有两种可能（没带上文 / 带了但这条路径没用），只有**我们确实带了**时才能下结论。
  if (sent > 0) return { tone: 'warn', text: '这次没有使用上文', title: CONTEXT_UNUSED_TITLE }
  return { tone: 'none', text: '', title: '' }
}

/* ── 数据快照与耗时：答案「基于哪份数据」「算了多久」 ──────────────────
   服务端一直在发（`sql_result.source_snapshot_id` / `elapsed_ms`、
   `rag_result.elapsed_ms`），前端此前都没读。对一个问数/问答应用来说，
   「这个数字是哪份数据算出来的」和「口径有没有验证」一样属于可溯源的一部分。 */

export const SNAPSHOT_TITLE_LEAD = '这次回答基于这份数据快照计算：'
export const SNAPSHOT_TITLE_TAIL = '（同一个问题的答案可能因快照不同而不同，请按快照核对。）'

const ELAPSED_LABEL: Record<string, string> = {
  sql: '查询耗时',
  rag: '回答耗时',
  industrial: '核验耗时',
}

/** 快照 id 的展示形式：留尾部 8 位（完整 id 放 title），够区分又不喧哗。 */
export function shortSnapshotId(snapshotId?: string | null): string {
  const value = typeof snapshotId === 'string' ? snapshotId.trim() : ''
  if (!value) return ''
  return value.length <= 12 ? value : `…${value.slice(-8)}`
}

export function snapshotFact(sql?: { source_snapshot_id?: string } | null): AnswerFact {
  const id = typeof sql?.source_snapshot_id === 'string' ? sql.source_snapshot_id.trim() : ''
  if (!id) return { tone: 'none', text: '', title: '' }
  return {
    tone: 'ok',
    text: `数据快照 ${shortSnapshotId(id)}`,
    title: `${SNAPSHOT_TITLE_LEAD}${id}\n${SNAPSHOT_TITLE_TAIL}`,
  }
}

/** 耗时：**按路线给不同的说法**（SQL 的 elapsed_ms 是库执行时间，RAG 的是生成时间，不能混成一句）。 */
export function elapsedFact(route: 'sql' | 'rag' | 'industrial', ms?: number | null): AnswerFact {
  const label = ELAPSED_LABEL[route] ?? '耗时'
  if (typeof ms !== 'number' || !Number.isFinite(ms) || ms <= 0) {
    return { tone: 'none', text: '', title: '' }
  }
  const text = ms >= 1000 ? `${label} ${(ms / 1000).toFixed(1)}s` : `${label} ${Math.round(ms)}ms`
  const scope = route === 'sql'
    ? '数据库执行这条查询的时间（不含规划与生成）。'
    : route === 'rag' ? '检索与生成这次回答的时间。' : '跨源核验这次回答的时间。'
  return { tone: 'ok', text, title: `服务端记录的${scope}` }
}
