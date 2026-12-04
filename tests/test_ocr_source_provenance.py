"""OCR provenance must survive retrieval and not become unqualified factual output."""
import hashlib
import json
import unittest
import uuid
from unittest.mock import patch

import psycopg2
from psycopg2.extras import RealDictCursor

from datamind.knowledge import KnowledgeRetriever
from datamind import rag_engine


def hit(*, ocr=True, text="图片文字说明票价为 12 元。"):
    return {
        "chunk_id": "chunk-a", "document_id": "doc-a", "title": "图片文字",
        "document_version": 1, "document_sha256": "a" * 64, "content_hash": "b" * 64,
        "parser_version": "test", "collection": "demo_kb", "file_type": "pdf",
        "origin": "upload", "quality_detail": {}, "page_start": 1, "page_end": 1,
        "section_path": [], "block_ids": ["native", "ocr"], "exact_text": text,
        "source_blocks": [{"block_id": "native", "ocr_confidence": None},
                          {"block_id": "ocr", "ocr_confidence": .87 if ocr else None}],
    }


class Retriever:
    def __init__(self, source):
        self.source = source

    def retrieve(self, *args, **kwargs):
        return {"hits": [self.source], "eligible_chunks": 1, "collections": ["demo_kb"]}


def answer(source, text):
    def generate(question, hits, feedback):
        return {"claims": [{"text": text, "citations": [{"chunk_id": source["chunk_id"],
                                                            "quote": source["exact_text"]}]}]}
    return rag_engine.ask_documents("请回答", retriever=Retriever(source), generator=generate)


class OCRAnswerProvenanceTest(unittest.TestCase):
    def test_numeric_ocr_is_transcription_with_unverified_warning(self):
        result = answer(hit(), "票价为 12 元。")
        self.assertEqual(result["status"], "completed")
        self.assertTrue(result["answer"].startswith("以下证据包含未经核验"))
        self.assertIn("请对照原图核实", result["answer"])
        self.assertIn("图片文字说明票价为 12 元。", result["answer"])
        self.assertTrue(result["citations"][0]["contains_unverified_ocr"])
        self.assertFalse(result["claims"][0]["verification"]["ocr_visually_verified"])

    def test_chinese_number_and_formula_do_not_become_factual_claims(self):
        for text in ("票价为十二元。", "公式为 x = 12。", "票价是 twelve 元。"):
            with self.subTest(text=text):
                result = answer(hit(), text)
                self.assertEqual(result["status"], "completed")
                self.assertTrue(result["answer"].startswith("以下证据包含未经核验"))

    def test_qualitative_ocr_keeps_answer_with_warning(self):
        source = hit(text="图片说明需要完成风险评估。")
        result = answer(source, "需要完成风险评估。")
        self.assertTrue(result["answer"].startswith("需要完成风险评估。"))
        self.assertIn("未经核验", result["answer"])
        self.assertTrue(result["citations"][0]["contains_unverified_ocr"])

    def test_native_numeric_answer_is_unchanged(self):
        result = answer(hit(ocr=False), "票价为 12 元。")
        self.assertEqual(result["answer"], "票价为 12 元。 [1]")
        self.assertFalse(result["citations"][0]["contains_unverified_ocr"])

    def test_formula_recognizer_without_confidence_is_unverified(self):
        source = hit(ocr=False)
        source['source_blocks'][1]['formula_latex'] = 'x=12'
        result = answer(source, '票价为 12 元。')
        self.assertTrue(result['citations'][0]['contains_unverified_ocr'])
        self.assertIn('未经核验', result['answer'])

    def test_missing_block_provenance_is_unknown_not_non_ocr(self):
        source = hit(ocr=False)
        source['source_blocks'] = []
        citation = rag_engine.citation_from_hit(source)
        self.assertIsNone(citation['contains_unverified_ocr'])

    def test_prompt_marks_mixed_chunk_as_unverified(self):
        with patch.object(rag_engine, "model_profile", return_value={}), \
             patch.object(rag_engine, "provider_chat", return_value={"ok": True, "text": '{"abstain":true}'}) as call:
            rag_engine._draft("测试", [hit()])
        payload = json.loads(call.call_args.args[2])
        self.assertTrue(payload["evidence"][0]["contains_unverified_ocr"])
        self.assertIn("不可作为准确结果", call.call_args.args[1])


class RetrievalBlockSourceTest(unittest.TestCase):
    def test_retriever_reads_legacy_and_contract_blocks_in_same_chunk(self):
        dsn = "host=127.0.0.1 port=5432 dbname=datamind_meta user=datamind_app password=datamind_app_dev"
        try:
            conn = psycopg2.connect(dsn, connect_timeout=2)
        except psycopg2.OperationalError:
            self.skipTest("local PostgreSQL unavailable")
        self.addCleanup(conn.close)
        suffix = uuid.uuid4().hex[:12]
        doc = "test-ocr-" + suffix
        native, ocr_id = doc + "-native", doc + "-ocr"
        text = "原生文字与图片 OCR 的测试。"
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""INSERT INTO document_assets(document_id,title,collection,file_type,origin,
                sha256,object_uri,doc_version,acl,status,needs_review,page_count,parser_version)
                VALUES (%s,'测试','demo_kb','pdf','upload',%s,'test',1,'{public}','indexed',false,1,'test')""",
                (doc, 'a' * 64))
            cur.execute("""INSERT INTO document_blocks(block_id,document_id,page_no,bbox,block_type,text,
                reading_order,parser_version,content_hash) VALUES (%s,%s,1,'[0,0,10,10]',
                'paragraph','原生文字',0,'test',%s)""", (native, doc, 'b' * 64))
            cur.execute("""INSERT INTO document_contract_blocks(block_id,document_id,contract_version,
                block_type,text,reading_order,locator,content_hash,page_no,bbox,ocr_confidence,parser_version)
                VALUES (%s,%s,'test','paragraph','识别文字',1,'{}',%s,1,'[0,10,10,20]',.87,'test')""",
                (ocr_id, doc, 'c' * 64))
            cur.execute("""INSERT INTO chunks(chunk_id,document_id,document_version,chunk_index,
                text_for_embedding,exact_text,embedding_model,content_hash,page_start,page_end,block_ids,acl)
                VALUES (%s,%s,1,0,%s,%s,'test',%s,1,1,%s,'{public}')""",
                (doc + '-c', doc, text, text, hashlib.sha256(text.encode()).hexdigest(), [native, ocr_id]))
            rows = KnowledgeRetriever(mode='lexical')._read_rows(cur, ['demo_kb'], [doc])
            self.assertEqual(len(rows), 1)
            self.assertEqual([b['block_id'] for b in rows[0]['source_blocks']], [native, ocr_id])
            self.assertIsNone(rows[0]['source_blocks'][0]['ocr_confidence'])
            self.assertAlmostEqual(rows[0]['source_blocks'][1]['ocr_confidence'], .87)
            # If historical and contract tables both contain the same block id, do not
            # duplicate it or hide OCR provenance recorded only in the contract table.
            cur.execute("""INSERT INTO document_contract_blocks(block_id,document_id,contract_version,
                block_type,text,reading_order,locator,content_hash,page_no,bbox,ocr_confidence,parser_version,formula_latex)
                VALUES (%s,%s,'test','paragraph','原生文字',0,'{}',%s,1,'[0,0,10,10]',.91,'test','x=12')""",
                (native, doc, 'd' * 64))
            rows = KnowledgeRetriever(mode='lexical')._read_rows(cur, ['demo_kb'], [doc])
            self.assertEqual(len(rows[0]['source_blocks']), 2)
            self.assertAlmostEqual(rows[0]['source_blocks'][0]['ocr_confidence'], .91)
            self.assertEqual(rows[0]['source_blocks'][0]['formula_latex'], 'x=12')
        conn.rollback()


if __name__ == '__main__':
    unittest.main()
