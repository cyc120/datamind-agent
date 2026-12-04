# 证据来源类型：机器识别文字（OCR/公式）三态契约

**这份文档记录一件很容易被界面「顺手简化」掉的事：一段证据到底是原生文字、还是机器识别
出来的文字、还是**我们不知道**。** 它跨了后端判定、模型提示词、答案改写与界面渲染四层，
所以单独成文，而不是散在代码注释里。

实现位置：`datamind/rag_engine.py`（判定与出口）、`frontend/src/components/chat/citationHonesty.ts`
（界面判定与措辞）、`frontend/src/api/types.ts::Citation.contains_unverified_ocr`（契约字段）。

## 1. 为什么是三态而不是布尔

切片（chunk）可以**混排**原生文字与识别文字，而引用里的 `quote` 只记文本、不标识它覆盖了
哪些块。所以「这一段里有没有识别文字」有三种有意义的答案：

| 取值 | 含义 | 判定依据 |
| --- | --- | --- |
| `true` | **含**机器识别文字（OCR 或公式识别），整条按「未核验」处理 | 该切片的任一来源块带 `ocr_confidence`（`0` 也算）或 `formula_latex` |
| `false` | 有块级身份且**没有**识别痕迹，可视为原生文字 | `block_ids` 非空，且是 `source_blocks[].block_id` 的子集 |
| `null` | **未知** —— 拿不到 `block_ids`，或它与 `source_blocks` 对不上 | 上述两条都不成立时 |

判定函数：`rag_engine._ocr_provenance(hit) -> bool | None`。它**只**依据上述两条事实，
不看文本内容、不做统计猜测。

**`null` 不是 `false`。** 历史行、契约不完整的行、来源块被裁剪过的行都会得到 `null`；
把它当成「没问题」就是把「不知道」渲染成「已核对」，这正是本仓库反复拒绝的失败模式。

## 2. 服务端的三个出口

1. **模型提示词**：`_draft()` 把 `contains_unverified_ocr` 放进 `evidence[]`，系统提示词
   （`PROMPT_VERSION = "rag-v4-ocr-provenance"`）说明该字段的含义，并要求识别文字中的
   数字与公式不得作为准确结果。
2. **答案改写**（`ask_documents`，只对**确证** `true` 的引用生效）：
   * 结论是数字/公式类断言 → 该 claim 的文本被替换为**证据原文转录**，前缀
     「以下证据包含未经核验的图片文字识别结果，数值和公式请对照原图核实：」；
     `claim.verification.numeric_support_scope = "evidence_transcription_only"`；
   * 其它结论 → 在原结论后追加「（该结论含未经核验的图片文字识别结果，请对照原图。）」；
   * 两种情况都记 `claim.verification.ocr_visually_verified = false` 与
     `ocr_source_scope = "cited_chunk_may_mix_native_and_ocr"`。
3. **引用载荷**：`citation_from_hit()` 把 `_ocr_provenance(hit)` 原样放进
   `citations[].contains_unverified_ocr`（三态，不降级成布尔）。

## 3. 界面规则（`chat/citationHonesty.ts`）

* 判定**以服务端字段为准**，界面**不得**自己从 `source_blocks` 重新推一个布尔值——
  旧实现这么做，导致服务端说「未知」时界面什么都不说。
* 渲染规则：
  * `true` → 「此片段含未经核对的机器识别文字：公式和数值请对照原页核验。」；
  * `null`/字段缺失 → 「无法确认此片段是否含机器识别文字（服务端未给出该标记）：…」；
  * `false` → **不渲染任何提示**。
* 本地识别痕迹（`source_blocks` 里的 `ocr_confidence` / `formula_latex`）只用来把
  「未知」或「否」**升级**为确证 OCR（两者矛盾时以更保守的一侧呈现），
  **永远不用来把「未核验」降级成「没问题」**。
* 两种提示都必须与普通章节路径在视觉上可区分（`.cite-ocr-ocr` / `.cite-ocr-unknown`）。

## 4. 这份契约**不**声称什么

* 不代表做过视觉核验：没有任何人（或模型）去看过原图来确认识别正确；
* 不代表准确率：`true` 只是「来源是机器识别」，`false` 只是「没看到识别痕迹」；
* `false` 不等于「内容一定正确」——原生文字同样可能有错，只是不在这条契约的范围里；
* 认识别器置信度 `ocr_confidence` 只是原生信号，不作为可信度阈值使用。

## 5. 已知边界（记录，不在本契约内解决）

* 只有**确证 `true`** 的引用会改写答案文本；`null`（未知）的引用不会触发改写，
  因此答案正文里仍可能出现基于未知来源的数字断言。当前由界面提示承担这部分不确定性；
  若要让后端也保守处理 `null`，需要单独裁决（会影响所有缺少 `block_ids` 的历史切片）。
* 公式识别结果（`formula_latex`）没有标定的置信度，因此只能整体计入「未核验」。

## 6. 验证入口

```bash
.venv/bin/python -m unittest tests.test_frontend_citation_ocr      # 界面三态判定（esbuild+node 真执行）
.venv/bin/python -m unittest tests.test_frontend_views.CitationOcrWiringTests   # 接线（含变异检验）
.venv/bin/python -m unittest tests.test_ocr_source_provenance      # 服务端判定、答案改写与载荷
```
