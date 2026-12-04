"""Office coverage: localised headings, declared gaps, merged spans, contract structure.

The audit this work follows found two different kinds of silence in the Office adapters:

* a **quality** silence — a Chinese Word document's headings arrived as ordinary paragraphs
  because the only signal read was the English prefix of a style name; and
* a **coverage** silence — headers, footnotes, comments, images, slide charts, merged ranges
  and dropped formula text were not read *and* not mentioned, so a document with unread parts
  reported a clean `parsed`.

Both are fixed at the source: the heading level now comes from the paragraph's (or its
style's) `w:outlineLvl`, which Word writes in every locale, and every skipped part is counted
into `unsupported_features` (`CODE:COUNT`), which also makes the run `partial`. The contract
gained the matching shape checks so a malformed grid cannot reach the store.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import openpyxl
from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from PIL import Image
from pptx import Presentation
from pptx.util import Inches

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from datamind import parse_contract as contract
from fastapi import HTTPException

from ingestion import office


class OfficeFixture(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def png(self, name='picture.png', size=(40, 30)):
        path = self.root / name
        Image.new('RGB', size, 'white').save(path, 'PNG')
        return path

    def parse(self, path, **kwargs):
        media_type = contract.detect_media_type(path)
        office.register_office_adapters()
        return contract.dispatch(media_type, path=path, document_id='doc-office',
                                 source_version='v1', **kwargs)

    def codes(self, result):
        return list(result.payload['unsupported_features'])

    def block_types(self, result):
        return [(block['block_type'], block.get('heading_level'))
                for block in result.payload['blocks']]


class DocxHeadingTests(OfficeFixture):
    def _paragraphs(self, build):
        path = self.root / 'headings.docx'
        document = Document()
        build(document)
        document.save(path)
        return self.parse(path)

    def test_a_localised_style_name_is_a_heading(self):
        def build(document):
            style = document.styles.add_style('标题 1', WD_STYLE_TYPE.PARAGRAPH)
            document.add_paragraph('第一章 总则').style = style
            document.add_paragraph('正文一段。')

        result = self._paragraphs(build)

        self.assertEqual(self.block_types(result),
                         [('title', 1), ('paragraph', None)])

    def test_a_paragraph_outline_level_is_a_heading_without_any_style_name(self):
        def build(document):
            paragraph = document.add_paragraph('第二节 计量')
            properties = paragraph._p.get_or_add_pPr()
            outline = OxmlElement('w:outlineLvl')
            outline.set(qn('w:val'), '2')  # 0-based in OOXML → level 3
            properties.append(outline)

        result = self._paragraphs(build)

        self.assertEqual(self.block_types(result), [('title', 3)])

    def test_a_style_outline_level_is_used_when_the_paragraph_has_none(self):
        def build(document):
            style = document.styles.add_style('BodyHeading', WD_STYLE_TYPE.PARAGRAPH)
            outline = OxmlElement('w:outlineLvl')
            outline.set(qn('w:val'), '1')
            style.element.get_or_add_pPr().append(outline)
            document.add_paragraph('样式级标题').style = style

        result = self._paragraphs(build)

        self.assertEqual(self.block_types(result), [('title', 2)])

    def test_an_outline_level_outside_the_real_range_is_not_clamped_into_a_heading(self):
        def build(document):
            paragraph = document.add_paragraph('不是标题')
            outline = OxmlElement('w:outlineLvl')
            outline.set(qn('w:val'), '9')  # 0-based 9 → level 10, which Word cannot write
            paragraph._p.get_or_add_pPr().append(outline)

        result = self._paragraphs(build)

        self.assertEqual(self.block_types(result), [('paragraph', None)])

    def test_body_text_stays_body_text(self):
        result = self._paragraphs(lambda document: document.add_paragraph('普通正文。'))

        self.assertEqual(self.block_types(result), [('paragraph', None)])


class DocxCoverageTests(OfficeFixture):
    def test_a_clean_document_declares_nothing(self):
        path = self.root / 'clean.docx'
        document = Document()
        document.add_paragraph('普通正文，没有页眉、脚注、图片或表格。')
        document.save(path)

        result = self.parse(path)

        self.assertEqual(self.codes(result), [])
        self.assertEqual(result.payload['parse_status'], 'parsed')

    def test_headers_footers_and_images_are_declared(self):
        path = self.root / 'decorated.docx'
        document = Document()
        document.add_paragraph('正文。')
        document.sections[0].header.paragraphs[0].text = '页眉文字'
        document.sections[0].footer.paragraphs[0].text = '页脚文字'
        document.add_picture(str(self.png()))
        # A *different* image: python-docx deduplicates identical bytes into one part, and the
        # count is of parts that exist, not of `add_picture` calls.
        document.add_picture(str(self.png('second.png', size=(11, 7))))
        document.save(path)

        result = self.parse(path)

        codes = self.codes(result)
        self.assertIn('docx_headers_footers_not_read:2', codes)
        self.assertIn('docx_images_not_read:2', codes)
        self.assertEqual(result.payload['parse_status'], 'partial')

    def test_revisions_and_nested_tables_are_declared(self):
        path = self.root / 'revisions.docx'
        document = Document()
        paragraph = document.add_paragraph('已修订的句子。')
        for tag, text in (('w:ins', '新插入'), ('w:del', '被删除')):
            element = OxmlElement(tag)
            element.set(qn('w:id'), '1')
            element.set(qn('w:author'), 'reviewer')
            element.set(qn('w:date'), '2026-01-01T00:00:00Z')
            element.append(OxmlElement('w:r'))
            paragraph._p.append(element)
        outer = document.add_table(rows=1, cols=1)
        outer.cell(0, 0).text = '外层'
        outer.cell(0, 0).add_table(1, 1).cell(0, 0).text = '内层'
        document.save(path)

        result = self.parse(path)

        codes = self.codes(result)
        self.assertIn('docx_revisions_not_resolved:2', codes)
        self.assertIn('docx_nested_tables_not_read:1', codes)

    def test_the_part_scan_classifies_every_part_it_skips(self):
        names = ['/word/document.xml', '/word/header1.xml', '/word/header2.xml',
                 '/word/footer1.xml', '/word/footnotes.xml', '/word/endnotes.xml',
                 '/word/comments.xml', '/word/media/image1.png', '/word/media/image2.png',
                 '/word/embeddings/oleObject1.bin', '/word/charts/chart1.xml']
        document = SimpleNamespace(
            part=SimpleNamespace(package=SimpleNamespace(
                parts=[SimpleNamespace(partname=name) for name in names])),
            element=SimpleNamespace(body=SimpleNamespace(iter=lambda *a, **k: iter(()))))

        unsupported = office._docx_gaps(document)

        self.assertEqual(sorted(unsupported),
                         ['docx_comments_not_read:1', 'docx_embedded_objects_not_read:2',
                          'docx_headers_footers_not_read:3', 'docx_images_not_read:2',
                          'docx_notes_not_read:2'])
        self.assertNotIn('docx_document_not_read:1', unsupported)


class DocxMergeTests(OfficeFixture):
    def _table(self, build):
        path = self.root / 'merge.docx'
        document = Document()
        table = document.add_table(rows=3, cols=2)
        build(table)
        document.save(path)
        return self.parse(path)

    def test_a_merged_span_is_represented_once_and_counted(self):
        def build(table):
            table.cell(0, 0).text = '合计'
            table.cell(0, 1).merge(table.cell(0, 0))
            table.cell(1, 0).text = '甲'
            table.cell(1, 1).text = '1'
            table.cell(2, 0).text = '乙'
            table.cell(2, 1).text = '2'

        result = self._table(build)

        cells = result.payload['blocks'][0]['table_cells']
        self.assertEqual(cells, [['合计', None], ['甲', '1'], ['乙', '2']])
        self.assertIn('docx_merged_cells_flattened:1', self.codes(result))
        self.assertEqual(result.payload['parse_status'], 'partial')

    def test_distinct_cells_are_never_mistaken_for_a_merge(self):
        def build(table):
            for row in range(3):
                table.cell(row, 0).text = '值'
                table.cell(row, 1).text = '值'

        result = self._table(build)

        cells = result.payload['blocks'][0]['table_cells']
        self.assertEqual(cells, [['值', '值'], ['值', '值'], ['值', '值']])
        self.assertNotIn('docx_merged_cells_flattened:1', self.codes(result))


class PptxCoverageTests(OfficeFixture):
    def test_a_text_only_deck_declares_nothing(self):
        path = self.root / 'text-only.pptx'
        presentation = Presentation()
        slide = presentation.slides.add_slide(presentation.slide_layouts[1])
        slide.shapes.title.text = '标题'
        slide.placeholders[1].text = '正文'
        presentation.save(path)

        result = self.parse(path)

        self.assertEqual(self.codes(result), [])
        self.assertEqual(result.payload['parse_status'], 'parsed')

    def test_notes_tables_and_pictures_are_declared(self):
        path = self.root / 'decorated.pptx'
        presentation = Presentation()
        slide = presentation.slides.add_slide(presentation.slide_layouts[1])
        slide.shapes.title.text = '标题'
        slide.notes_slide.notes_text_frame.text = '备注内容'
        slide.shapes.add_table(2, 2, Inches(1), Inches(3), Inches(4), Inches(1))
        slide.shapes.add_picture(str(self.png()), Inches(5), Inches(3))
        presentation.save(path)

        result = self.parse(path)

        codes = self.codes(result)
        self.assertIn('pptx_notes_not_read:1', codes)
        self.assertIn('pptx_tables_not_read:1', codes)
        self.assertIn('pptx_images_not_read:1', codes)
        self.assertEqual(result.payload['parse_status'], 'partial')


class XlsxCoverageTests(OfficeFixture):
    def _workbook(self, build):
        path = self.root / 'sheet.xlsx'
        workbook = openpyxl.Workbook()
        build(workbook)
        workbook.save(path)
        return self.parse(path)

    def test_a_plain_sheet_declares_nothing(self):
        def build(workbook):
            sheet = workbook.active
            sheet['A1'], sheet['B1'] = '项目', '数值'

        result = self._workbook(build)

        self.assertEqual(self.codes(result), [])
        self.assertEqual(result.payload['parse_status'], 'parsed')

    def test_merged_ranges_and_hidden_sheets_are_declared(self):
        def build(workbook):
            sheet = workbook.active
            sheet.title = '可见'
            sheet['A1'] = '甲'
            sheet.merge_cells('A2:B2')
            sheet['A2'] = '合并值'
            hidden = workbook.create_sheet('隐藏')
            hidden['A1'] = '隐藏内容'
            hidden.sheet_state = 'hidden'

        result = self._workbook(build)

        codes = self.codes(result)
        self.assertIn('xlsx_merged_cells_not_read:1', codes)
        self.assertIn('xlsx_hidden_sheets_not_distinguished:1', codes)
        self.assertEqual(result.payload['parse_status'], 'partial')
        self.assertEqual({block['locator']['sheet'] for block in result.payload['blocks']},
                         {'可见', '隐藏'})

    def test_a_formula_without_a_cached_value_is_still_declared(self):
        def build(workbook):
            sheet = workbook.active
            sheet['A1'] = '合计'
            sheet['B1'] = '=1+1'

        result = self._workbook(build)

        self.assertIn('formula_without_cached_value', self.codes(result))

    def test_a_formula_with_a_cached_value_declares_the_dropped_formula_text(self):
        formula = [SimpleNamespace(value='=1+1', data_type='f')]
        cached = [SimpleNamespace(value=2, data_type='n')]

        self.assertEqual(office._formula_counts(formula, cached), (0, 1))
        self.assertEqual(office._formula_counts(formula, []), (1, 0))
        self.assertEqual(office._formula_counts([SimpleNamespace(value='text', data_type='s')],
                                                cached), (0, 0))


def _block(**overrides):
    """A minimal valid contract block, used to exercise the structure checks."""
    payload = {'block_id': 'blk-1', 'document_id': 'doc-1', 'source_version': 'v1',
               'parser_version': 'test-v1', 'block_type': 'table', 'text': 'text',
               'native_attributes': {}, 'reading_order': 0, 'quality': {},
               'content_hash': 'a' * 64,
               'locator': {'locator_kind': 'office_object', 'document_id': 'doc-1',
                           'source_version': 'v1', 'part': 'word/document.xml', 'table': 0}}
    payload.update(overrides)
    return payload


class ContractStructureTests(unittest.TestCase):
    def assert_refused(self, **overrides):
        with self.assertRaises(HTTPException) as caught:
            contract.validate_block(_block(**overrides))
        self.assertEqual(caught.exception.detail['error_code'], 'PARSE_BLOCK_INVALID')
        return caught.exception.detail['details']['reason']

    def test_both_real_table_shapes_are_accepted(self):
        rows = [['项目', '数值'], ['不良率', '0.8%']]
        self.assertEqual(contract.validate_block(_block(table_cells=rows)).payload['table_cells'],
                         rows)
        record = {'n_rows': 2, 'n_cols': 2, 'cells': rows, 'structure_status': 'recovered'}
        self.assertEqual(contract.validate_block(_block(table_cells=record)).payload['table_cells'],
                         record)

    def test_a_ragged_grid_is_accepted_because_a_merge_is_legitimate(self):
        rows = [['合计', None], ['甲', '1']]
        self.assertEqual(contract.validate_block(_block(table_cells=rows)).payload['table_cells'],
                         rows)

    def test_malformed_grids_are_refused(self):
        for cells, reason in (('not a grid', 'table_cells'),
                              ([], 'table_cells'),
                              ([[]], 'table_cells_row'),
                              ([[1, 2]], 'table_cells_cell'),
                              ({'n_rows': 1}, 'table_cells_record'),
                              ({'n_rows': 0, 'n_cols': 1, 'cells': [['a']]}, 'table_cells_record')):
            with self.subTest(cells=cells):
                self.assertEqual(self.assert_refused(table_cells=cells), reason)

    def test_heading_levels_outside_the_real_range_are_refused(self):
        for level in (0, 10, '2', True, 1.5):
            with self.subTest(level=level):
                self.assertEqual(self.assert_refused(heading_level=level), 'heading_level')

    def test_confidence_outside_the_real_range_is_refused(self):
        for confidence in (-0.1, 1.5, True, 'high'):
            with self.subTest(confidence=confidence):
                self.assertEqual(self.assert_refused(ocr_confidence=confidence), 'ocr_confidence')

    def test_a_malformed_box_or_page_number_is_refused(self):
        self.assertEqual(self.assert_refused(bbox=[0, 0, 10]), 'bbox')
        self.assertEqual(self.assert_refused(bbox=[0, 'x', 10, 10]), 'bbox')
        self.assertEqual(self.assert_refused(page_no=0), 'page_no')

    def test_a_non_text_formula_is_refused(self):
        self.assertEqual(self.assert_refused(formula_latex={'latex': 'x'}), 'formula_latex')

    def test_the_valid_block_still_passes(self):
        self.assertEqual(contract.validate_block(_block(heading_level=2, ocr_confidence=0.9,
                                                        bbox=[0, 0, 10, 10], page_no=1,
                                                        formula_latex='x=1')).payload['block_id'],
                         'blk-1')


if __name__ == '__main__':
    unittest.main()
