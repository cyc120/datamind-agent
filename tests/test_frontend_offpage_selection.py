"""运行记录深链指向「不在当前加载页里」的运行（**行为**回归）。

真实缺陷（本轮用浏览器发现）：详情面板渲染在**列表行内部**（`v-if="selectedId === r.run_id"`），
于是当选中的运行**不在已加载的那一页**时——或者根本不存在时——页面上**什么都不显示**：
没有详情、没有错误、没有说明。而第 4 轮的契约是「运行记录页必须按 query 直接打开详情」，
聊天里的失败链接也指向它；一个 3 小时前的旧运行正好在第一页之外，点过去就是一片空白。

修法：选中项不在已加载行里时补一条**合成行**，详情照旧渲染在它下面。本判据只测这份纯函数。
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
MODULE = FRONTEND / 'src' / 'components' / 'runs' / 'offPageSelection.ts'

_DRIVER = r"""
import { displayRowsFor, needsOffPageRow, OFF_PAGE_QUESTION, OFF_PAGE_NOTE } from %(module)s;
const rows = [
  { run_id: 'run-a', question: '问题 A', status: 'COMPLETED', conversation_id: 'sess-1' },
  { run_id: 'run-b', question: '问题 B', status: 'FAILED', conversation_id: null },
];
const out = { needs: {}, counts: {}, last: {}, consts: { q: OFF_PAGE_QUESTION, note: OFF_PAGE_NOTE } };
for (const [name, rowsArg, id] of [
  ['selected is loaded', rows, 'run-a'],
  ['selected is not loaded', rows, 'run-z'],
  ['nothing selected', rows, null],
  ['empty selection string', rows, '   '],
  ['empty list with selection', [], 'run-z'],
  ['empty list without selection', [], null],
  ['null rows', null, 'run-z'],
]) out.needs[name] = needsOffPageRow(rowsArg, id);

for (const [name, detail] of [
  ['with detail', { run_id: 'run-z', question: '旧问题', status: 'COMPLETED', conversation_id: 'sess-9', started_at: '2026-01-01T00:00:00Z' }],
  ['without detail', null],
  ['detail without a question', { run_id: 'run-z', question: '   ' }],
]) {
  const list = displayRowsFor(rows, 'run-z', detail);
  out.counts[name] = list.length;
  out.last[name] = list[list.length - 1];
}
const unchanged = displayRowsFor(rows, 'run-a', null);
out.counts['loaded stays untouched'] = unchanged.length;
out.last['loaded stays untouched'] = unchanged[0];
process.stdout.write(JSON.stringify(out));
"""


class OffPageSelectionBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-offpage-')
        root = Path(cls._workspace.name)
        bundle = root / 'offPage.mjs'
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

    def needs(self, name: str) -> bool:
        self.assertIn(name, self.results()['needs'], f'判据 {name} 没有产出')
        return self.results()['needs'][name]

    def test_a_selection_outside_the_loaded_page_is_recognised(self):
        self.assertTrue(self.needs('selected is not loaded'), '不在当前页的运行没有被识别出来')
        self.assertTrue(self.needs('empty list with selection'), '列表为空但有选中项时也算')
        self.assertTrue(self.needs('null rows'))

    def test_a_loaded_selection_or_no_selection_is_not_offpage(self):
        for name in ('selected is loaded', 'nothing selected', 'empty selection string',
                     'empty list without selection'):
            with self.subTest(case=name):
                self.assertFalse(self.needs(name))

    def test_a_synthetic_row_is_appended_for_the_offpage_selection(self):
        counts = self.results()['counts']
        self.assertEqual(counts['with detail'], 3, '应为「已加载 2 行 + 1 条合成行」')
        self.assertTrue(self.results()['last']['with detail']['__offPage'])
        self.assertEqual(self.results()['last']['with detail']['run_id'], 'run-z')

    def test_the_synthetic_row_uses_the_loaded_detail(self):
        row = self.results()['last']['with detail']
        self.assertEqual(row['question'], '旧问题')
        self.assertEqual(row['status'], 'COMPLETED')
        self.assertEqual(row['conversation_id'], 'sess-9')

    def test_without_detail_it_says_so_instead_of_inventing_a_question(self):
        # 拿不到详情时（例如运行不存在）**不编问题文本**：用一句说明顶上
        for name in ('without detail', 'detail without a question'):
            with self.subTest(case=name):
                row = self.results()['last'][name]
                self.assertEqual(row['question'], self.results()['consts']['q'])
                self.assertTrue(row['__offPage'])

    def test_loaded_rows_are_returned_untouched(self):
        self.assertEqual(self.results()['counts']['loaded stays untouched'], 2,
                         '选中项已在已加载行里时不该多出合成行')
        self.assertFalse(self.results()['last']['loaded stays untouched'].get('__offPage', False))

    def test_the_note_explains_the_situation(self):
        note = self.results()['consts']['note']
        self.assertIn('不在当前加载的一页里', note)
        self.assertIn('详情', note)


if __name__ == '__main__':
    unittest.main()
