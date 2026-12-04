"""引用角标 `[n]`：点了要能到那条来源（**行为**回归）。

这是本应用最核心的一条诚实性表达——句子后面那个 `[n]` 说明「这句话有据可查」。但此前它只是个
`<span>`：点上去什么也不会发生，用户只能自己在下面的「引用来源」里数序号（主流 AI 应用里角标
是可点的）。用真实浏览器看 DOM 才发现它是**惰性的**。

渲染器（`wiki/markdown.ts`，词条页与聊天页共用）只把 `[n]` 包成 `<span class="wkm-marker">`，
不认识「来源」；所以点击行为归聊天页，本模块只负责解析序号与「找不到来源时该说什么」。

用 esbuild + node 真执行 `chat/citationMarker.ts`。找不到 node/esbuild 时跳过。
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
MODULE = FRONTEND / 'src' / 'components' / 'chat' / 'citationMarker.ts'

_DRIVER = r"""
import { citationNumber, MARKER_MISSING_HINT, markerFoundHint } from %(module)s;
const out = { numbers: {}, missing: MARKER_MISSING_HINT, found: {} };
for (const text of ['[1]', '[12]', '[999]', ' [3] ', '[0]', '[]', '[1234]', '[a]', '1', '',
                    null, undefined, 7, '见 [2] 与 [3]']) {
  out.numbers[JSON.stringify(text)] = citationNumber(text);
}
for (const n of [1, 12, 999]) out.found[String(n)] = markerFoundHint(n);
process.stdout.write(JSON.stringify(out));
"""


class CitationMarkerBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-cite-marker-')
        root = Path(cls._workspace.name)
        bundle = root / 'citationMarker.mjs'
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

    def number(self, text) -> object:
        # ⚠️ ensure_ascii=False：驱动侧是 JS 的 JSON.stringify（保留中文原字符），
        # Python 默认会转成 \uXXXX，键对不上就成了「判据没有产出」——判据自己的坑。
        key = json.dumps(text, ensure_ascii=False)
        self.assertIn(key, self.results()['numbers'], f'判据 {key} 没有产出')
        return self.results()['numbers'][key]

    def test_a_marker_resolves_to_its_citation_number(self):
        self.assertEqual(self.number('[1]'), 1)
        self.assertEqual(self.number('[12]'), 12)
        self.assertEqual(self.number('[999]'), 999)
        self.assertEqual(self.number(' [3] '), 3, '容忍渲染器/浏览器带上的空白')

    def test_anything_that_is_not_a_marker_resolves_to_nothing(self):
        for text in ('[0]', '[]', '[1234]', '[a]', '1', '', None, 7, '见 [2] 与 [3]'):
            with self.subTest(text=text):
                self.assertIsNone(self.number(text),
                                  '不是单个 [n] 形状就不能当成引用序号（否则会跳错来源）')

    def test_the_missing_source_text_explains_the_mismatch(self):
        # 角标说有这条来源、下面却列不出来 → 必须说出来，而不是静默无效
        text = self.results()['missing']
        self.assertIn('不在下方', text)
        self.assertIn('回答与来源不一致', text)

    def test_the_found_hint_names_the_target(self):
        self.assertIn('第 1 条', self.results()['found']['1'])
        self.assertIn('第 999 条', self.results()['found']['999'])


if __name__ == '__main__':
    unittest.main()
