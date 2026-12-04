"""Large slide fonts should not split sentences into unrelated retrieval hits."""
import unittest

from ingestion.ingest import build_chunks, heading_like


def block(key, text, page=1, *, bbox=None, kind='title', level=1):
    return {'block_id': key, 'text': text, 'page_no': page, 'bbox': bbox,
            'block_type': kind, 'heading_level': level,
            'table_cells': {'cells': [['数据']]} if kind == 'table' else None}


class SlideChunkingTests(unittest.TestCase):
    def test_wrapped_list_sentence_is_one_page_local_citable_chunk(self):
        blocks = [
            block('heading', '4.1 资金时间价值的概念', bbox=[40, 50, 400, 90]),
            block('first', '◼资金时间价值的含义：资金在周转使用过程中随着时间',
                  bbox=[56, 150, 659, 182]),
            block('continued', '推移而发生的增值称为资金的时间价值',
                  bbox=[60, 193, 469, 225]),
            block('next-page', '4.2 利率', page=2, bbox=[40, 50, 400, 90]),
        ]
        result = build_chunks(blocks, 'doc-slide')
        first = result[0]
        self.assertEqual(first['section_path'], ['4.1 资金时间价值的概念'])
        self.assertEqual(first['block_ids'], ['heading', 'first', 'continued'])
        self.assertIn('随着时间\n推移而发生的增值', first['exact_text'])
        self.assertEqual((first['page_start'], first['page_end']), (1, 1))
        self.assertEqual(result[1]['section_path'], ['4.2 利率'])
        self.assertEqual(result[1]['block_ids'], ['next-page'])
        # Chunk interpretation does not mutate the stored parser result.
        self.assertEqual(blocks[1]['block_type'], 'title')
        self.assertEqual(blocks[2]['heading_level'], 1)

    def test_numbered_sections_and_bulleted_headings_keep_distinct_paths(self):
        blocks = [
            block('chapter', '第4章 资金的时间价值'),
            block('section', '一、利息的含义'),
            block('subject', '◼伊斯兰教对利息的否定态度：'),
            block('sentence', '➢钱只是交易中介，不能由于借贷本身而获得利息。'),
            block('new-section', '二、利息的来源'),
            block('table', '利息 | 本金', kind='table', level=None),
        ]
        result = build_chunks(blocks, 'doc-sections')
        paths = [item['section_path'] for item in result]
        self.assertIn(['第4章 资金的时间价值'], paths)
        self.assertIn(['一、利息的含义'], paths)
        item = next(c for c in result if 'sentence' in c['block_ids'])
        self.assertEqual(item['section_path'], ['◼伊斯兰教对利息的否定态度：'])
        self.assertIn('subject', item['block_ids'])
        table = next(c for c in result if c['chunk_type'] == 'table')
        self.assertEqual(table['section_path'], ['二、利息的来源'])
        self.assertEqual(table['block_ids'], ['table'])

    def test_indented_numbered_heading_and_non_page_formats_are_not_demoted(self):
        blocks = [
            block('head', '4.1 资金概念', bbox=[40, 50, 400, 90]),
            block('sentence', '◼资金在周转中随着时间', bbox=[56, 150, 600, 182]),
            block('section', '一、第二个独立章节', bbox=[80, 184, 400, 216]),
            block('office1', '文档标题', page=None),
            block('office2', '➢重要章节。', page=None),
        ]
        result = build_chunks(blocks, 'doc-mixed')
        self.assertEqual(next(c for c in result if 'section' in c['block_ids'])['section_path'],
                         ['一、第二个独立章节'])
        self.assertEqual(next(c for c in result if 'office2' in c['block_ids'])['section_path'],
                         ['➢重要章节。'])

    def test_empty_text_and_invalid_or_missing_geometry_are_safe(self):
        blocks = [
            block('head', '4.1 资金概念', bbox=[40, 50, 400, 90]),
            block('empty', None, bbox=None),
            block('candidate', '◼资料尚未结束', bbox=[1, 2, 3]),
            block('next', '独立章节', bbox='not-a-rectangle'),
        ]
        result = build_chunks(blocks, 'doc-missing-metadata')
        self.assertEqual([c['block_ids'] for c in result], [['head'], ['candidate'], ['next']])
        self.assertEqual(result[1]['section_path'], ['◼资料尚未结束'])
        self.assertEqual(result[2]['section_path'], ['独立章节'])


class HeadingFragmentTests(unittest.TestCase):
    """Chart axes and formula symbols are labelled as titles; they are not sections.

    A real 72-page slide deck produced 281 of 576 chunks shorter than 12 characters — one
    per `【A】` / `【P】` / `【1】` / `【38】` — and 106 chunks whose `section_path` named a
    stray glyph. Nothing may be dropped: a fragment stays a block and is read as body text.
    """

    def test_a_stray_glyph_is_not_a_heading(self):
        for fragment in ('A', 'P', '1', '38', '()()', '+=', 'iAPn', 'enr', 'AF', 'ii', '-', '() ()'):
            self.assertFalse(heading_like(fragment), fragment)

    def test_real_headings_are_still_headings(self):
        for heading in ('利率', '一、利息的含义', '4.1 资金时间价值的概念',
                        '第4章 资金的时间价值', '◼伊斯兰教对利息的否定态度：',
                        'Introduction', 'Chapter 1', 'F（终值）', '文档标题'):
            self.assertTrue(heading_like(heading), heading)

    def test_a_fragment_title_merges_into_content_instead_of_naming_a_section(self):
        blocks = [
            block('h', '4.1 资金时间价值的概念'),
            block('frag-a', 'A'),
            block('frag-1', '1'),
            block('body', '资金的时间价值是指资金在周转使用中产生的增值。',
                  kind='paragraph', level=None),
            block('next', '4.2 利率'),
        ]
        result = build_chunks(blocks, 'doc-fragments')
        for chunk in result:
            for name in chunk['section_path']:
                self.assertNotIn(name, ('A', '1'),
                                 'a chart/formula glyph named a section')
            self.assertFalse(chunk['exact_text'].startswith(('【A】', '【1】')),
                             'a fragment became its own chunk')
        # The fragment is still carried as content — interpretation never drops a block.
        joined = '\n'.join(chunk['exact_text'] for chunk in result)
        self.assertIn('A', joined)
        self.assertIn('1', joined)
        self.assertIn('frag-a', [bid for c in result for bid in c['block_ids']])


class TableCaptionTests(unittest.TestCase):
    """A caption belongs to its table **once**, not to the following text as well.

    The table chunk absorbs a `表 …` caption on the same page so the table and its title stay
    one citable unit. Before this, the caption block was still read again as body text: the
    same sentence landed in two chunks, a query on it matched both, and the index carried a
    duplicate.
    """

    def test_the_caption_is_not_read_twice(self):
        blocks = [
            block('h', '4.1 资金时间价值的概念'),
            block('t', '项目 | 金额\n差旅 | 1000', kind='table', level=None),
            block('cap', '表 4-1 差旅费明细', kind='paragraph', level=None),
            block('p', '以上为差旅费用明细。', kind='paragraph', level=None),
        ]
        chunks = build_chunks(blocks, 'doc-caption')
        table = next(c for c in chunks if c['chunk_type'] == 'table')
        self.assertEqual(table['block_ids'], ['t', 'cap'])
        self.assertIn('表 4-1 差旅费明细', table['exact_text'])
        ids = [bid for c in chunks for bid in c['block_ids']]
        self.assertEqual(len(ids), len(set(ids)), 'a block was indexed twice')
        following = next(c for c in chunks if 'p' in c['block_ids'])
        self.assertNotIn('cap', following['block_ids'])

    def test_a_caption_on_another_page_is_not_absorbed(self):
        blocks = [
            block('t', '项目 | 金额', kind='table', level=None),
            block('cap', '表 4-1 差旅费明细', page=2, kind='paragraph', level=None),
        ]
        chunks = build_chunks(blocks, 'doc-caption-page')
        table = next(c for c in chunks if c['chunk_type'] == 'table')
        self.assertEqual(table['block_ids'], ['t'])
        self.assertIn('cap', [bid for c in chunks for bid in c['block_ids']],
                      'a caption the table did not absorb must still be indexed')


if __name__ == '__main__':
    unittest.main()
