"""Offline checks of BM25 scores and their use in hybrid retrieval."""
from collections import Counter
import math
import random
import unittest
from unittest.mock import patch

from datamind.knowledge import KnowledgeRetriever, lexical_ranking, tokens


def chunk(key, text, *, title="", section=(), document="doc-a"):
    return {"chunk_id": key, "title": title, "section_path": list(section), "exact_text": text,
            "document_id": document, "document_version": 1, "document_sha256": "a" * 64,
            "content_hash": key}


def full_bm25(question, rows):
    """Deliberately materialize the full vocabulary as a reference for the sparse scorer."""
    query = set(tokens(question))
    counts = {row["chunk_id"]: Counter(tokens("\n".join([
        row["title"], " > ".join(row["section_path"]), row["exact_text"]
    ]))) for row in rows}
    average = max(1, sum(c.total() for c in counts.values()) / max(1, len(rows)))
    df = Counter(term for c in counts.values() for term in c)
    result = []
    for key, c in counts.items():
        parts = []
        for term in query:
            if c[term]:
                weight = math.log(1 + (len(rows) - df[term] + 0.5) / (df[term] + 0.5))
                parts.append(weight * c[term] * 2.2 / (c[term] + 1.2 * (0.25 + 0.75 * c.total() / average)))
        if parts:
            result.append((key, math.fsum(parts)))
    return sorted(result, key=lambda item: (-item[1], item[0]))


class LexicalRankingTests(unittest.TestCase):
    def test_tokenization_preserves_word_boundaries_and_overlapping_pairs(self):
        self.assertEqual(tokens("请给出 ＡＢＣ-１ 温度的记录 ３.５ 公司 甲 哈哈哈"),
                         ["abc-1", "3.5", "温度", "记录", "哈哈", "哈哈"])

    def test_empty_queries_and_empty_corpora(self):
        self.assertEqual(lexical_ranking("温度", []), [])
        self.assertEqual(lexical_ranking("根据公司的", [chunk("1", "温度")]), [])
        self.assertEqual(lexical_ranking("7 a", [chunk("1", "17 7.5 a-b")]), [])
        self.assertEqual(lexical_ranking("温度", [chunk("1", "温的度", section=["温", "度"])]), [])

    def test_average_length_includes_nonmatches_and_ties_sort_by_id(self):
        rows = [chunk("b", "温度 温度"), chunk("a", "温度 温度"),
                chunk("c", "甲", title="记录", section=["样品温度"]),
                chunk("d", "另一段内容" * 50), chunk("e", "")]
        actual = lexical_ranking("温度 温度 记录", rows)
        self.assertEqual(actual, full_bm25("温度 记录", rows))
        self.assertEqual([key for key, _ in actual if key in ("a", "b")], ["a", "b"])
        self.assertEqual(actual, lexical_ranking("记录 温度", rows[::-1]))

    def test_sparse_scores_match_full_counts_for_mixed_inputs_and_long_questions(self):
        rng = random.Random(42)
        terms = ["温度", "哈哈哈", "型号", "公司", "1.5", "ＡＢＣ-７", "abc", "的", "甲", "！", " "]
        long_query = "华东地区数码品类销售额退款政策及七日无理由退货申请要求"
        rows = [chunk(str(i), "".join(rng.choices(terms, k=20)), title="型号", section=["温", "度"])
                for i in range(80)] + [chunk("long", long_query)]
        for question in ("哈哈 温度", "温度 型号", "１.５ ABC-7", long_query, "华东 abc 甲", "度型"):
            with self.subTest(question=question):
                self.assertEqual(lexical_ranking(question, rows), full_bm25(question, rows))

    def test_selected_document_beyond_lexical_top_30_still_contributes(self):
        refs = [{"document_id": doc, "document_version": 1, "source_sha256": "a" * 64, "parser_version": "v1"}
                for doc in ("doc-a", "doc-b")]
        rows = [chunk(f"a-{i:02d}", "温度") for i in range(40)]
        rows.append(chunk("b", "温度 " + "记录" * 50, document="doc-b"))
        snapshots = [dict(ref, eligible_chunks=n) for ref, n in zip(refs, (40, 1))]
        retriever = KnowledgeRetriever(mode="lexical")
        with patch.object(retriever, "_selected_rows", return_value=(rows, snapshots)):
            result = retriever.retrieve("温度", document_refs=refs, limit=2)
        self.assertEqual([hit["chunk_id"] for hit in result["hits"]], ["a-00", "b"])
        self.assertTrue(result["coverage"]["all_covered"])

    def test_no_lexical_terms_does_not_suppress_dense_hits(self):
        retriever = KnowledgeRetriever(mode="hybrid")
        with patch.object(retriever, "_rows", return_value=[chunk("a", "甲")]), \
                patch.object(retriever, "_dense", return_value=[("a", 0.9)]):
            result = retriever.retrieve("甲")
        self.assertEqual(result["hits"][0]["retrieval_scores"], {"dense": 0.9})
