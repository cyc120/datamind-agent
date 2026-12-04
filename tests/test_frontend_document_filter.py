"""限定文件筛选：一次全量返回的列表，本地筛选才是诚实的（**行为**回归）。

真实数据下有 29 份可检索文档，此前是平铺列表、没有搜索。这里可以放心本地筛选，是因为
`GET /v1/documents` **一次返回全部**——「筛完没有结果」确实等于「没有匹配的文档」。
（运行记录页是**分页**的，所以那边至今没加本地筛选：本地筛选必须额外声明「只在已加载里筛」。）

用 esbuild + node 真执行 `chat/documentFilter.ts`。找不到 node/esbuild 时跳过。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / 'frontend'
MODULE = FRONTEND / 'src' / 'components' / 'chat' / 'documentFilter.ts'

_DRIVER = r"""
import { filterDocuments, hiddenSelectedCount, NO_MATCH_TEXT, FILTER_PLACEHOLDER } from %(module)s;
const docs = [
  { document_id: 'doc-1', title: '04_售后服务与退款管理制度', origin: 'curated' },
  { document_id: 'doc-2', title: '09_无线降噪耳机Pro产品手册', origin: 'curated' },
  { document_id: 'doc-3', title: '[ohr-001/OHR-Bench/academic] academic/DUDE_ab p18', origin: 'ohrbench' },
  { document_id: 'doc-4', title: '工程经济学第四章.pdf', origin: 'upload' },
];
const out = { cases: {}, hidden: {}, noMatch: NO_MATCH_TEXT, placeholder: FILTER_PLACEHOLDER };
for (const [name, query] of Object.entries({
  'empty': '', 'blank': '   ', 'title substring': '退款', 'id substring': 'doc-3',
  'origin': 'ohrbench', 'case insensitive': 'DUDE', 'no match': 'zzz',
  'null query': null, 'undefined query': undefined, 'trims': '  耳机  ',
})) out.cases[name] = filterDocuments(docs, query).map((d) => d.document_id);
out.cases['null list'] = filterDocuments(null, 'x');
out.cases['does not mutate'] = (() => { const copy = docs.slice(); filterDocuments(docs, '退'); return docs.length === copy.length; })();
const isSelected = (d) => d.document_id === 'doc-1' || d.document_id === 'doc-2';
out.hidden['hidden one'] = hiddenSelectedCount(docs, '耳机', isSelected);
// `curated` 同时命中两份已选文件（doc-1/doc-2）→ 一份都没被藏起来
out.hidden['hidden none'] = hiddenSelectedCount(docs, 'curated', isSelected);
out.hidden['no filter'] = hiddenSelectedCount(docs, '', isSelected);
process.stdout.write(JSON.stringify(out));
"""


class DocumentFilterBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-doc-filter-')
        root = Path(cls._workspace.name)
        bundle = root / 'documentFilter.mjs'
        build = subprocess.run(
            [str(cls.esbuild), str(MODULE), '--format=esm', '--platform=neutral',
             '--log-level=error', f'--outfile={bundle}'],
            cwd=str(FRONTEND), capture_output=True, text=True)
        if build.returncode != 0:
            cls._error = build.stderr.strip() or 'esbuild failed'
            return
        driver = root / 'driver.mjs'
        driver.write_text(_DRIVER % {'module': json.dumps(str(bundle))}, encoding='utf-8')
        run = subprocess.run([cls.node, str(driver)], capture_output=True, text=True)
        if run.returncode != 0:
            cls._error = run.stderr.strip() or 'node failed'
            return
        cls._results = json.loads(run.stdout)

    @classmethod
    def tearDownClass(cls):
        workspace = getattr(cls, '_workspace', None)
        if workspace is not None:
            workspace.cleanup()

    def results(self) -> dict:
        if self._results is None:
            self.skipTest('行为判据本次跳过：' + self._error)
        return self._results

    def case(self, name: str) -> list:
        self.assertIn(name, self.results()['cases'], f'判据 {name} 没有产出')
        return self.results()['cases'][name]

    def test_an_empty_query_shows_everything(self):
        for name in ('empty', 'blank', 'null query', 'undefined query'):
            with self.subTest(case=name):
                self.assertEqual(len(self.case(name)), 4, '空查询不该过滤掉任何东西')

    def test_it_matches_title_id_and_origin(self):
        self.assertEqual(self.case('title substring'), ['doc-1'])
        self.assertEqual(self.case('id substring'), ['doc-3'])
        self.assertEqual(self.case('origin'), ['doc-3'])
        self.assertEqual(self.case('case insensitive'), ['doc-3'])
        self.assertEqual(self.case('trims'), ['doc-2'], '首尾空白要忽略')

    def test_no_match_is_empty_not_everything(self):
        # 「没有匹配」必须真的空：若返回全部，用户会以为筛选没生效
        self.assertEqual(self.case('no match'), [])
        self.assertEqual(self.case('null list'), [])

    def test_it_does_not_mutate_the_input(self):
        self.assertTrue(self.case('does not mutate'))

    def test_hidden_selected_is_counted_so_the_ui_can_say_it(self):
        hidden = self.results()['hidden']
        self.assertEqual(hidden['hidden one'], 1, '筛掉了一个已选文件，要能说出来')
        self.assertEqual(hidden['hidden none'], 0)
        # 反向确认：筛「耳机」只剩 doc-2，另一份已选（doc-1）被藏起来 → 必须算 1
        self.assertEqual(hidden['hidden one'], 1)
        self.assertEqual(hidden['no filter'], 0)

    def test_the_wording_exists(self):
        self.assertTrue(self.results()['noMatch'])
        self.assertTrue(self.results()['placeholder'])


if __name__ == '__main__':
    unittest.main()
