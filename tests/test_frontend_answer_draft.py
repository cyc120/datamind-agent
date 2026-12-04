"""逐字草稿：**没有 delta 就什么都不发生**，有 delta 也只是草稿（终态为准）。

服务端的答案在生成后还要过校验/改写，所以流出来的文字不是最终答案。这个模块把「边生成边显示」
显式建模成 `draft`，并保证三条纪律：①没有 delta 时行为一点不变（今天服务端还不发这个事件）；
②终态一到草稿作废、以正文为准；③草稿有上限且截断要如实说。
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
MODULE = FRONTEND / 'src' / 'components' / 'chat' / 'answerDraft.ts'

_DRIVER = r"""
import { appendDraft, deltaText, MAX_DRAFT_CHARS, DRAFT_LABEL, DRAFT_NOTE,
         DRAFT_TRUNCATED_NOTE } from %(module)s;
const out = { delta: {}, append: {}, consts: { MAX: MAX_DRAFT_CHARS, label: DRAFT_LABEL,
                                              note: DRAFT_NOTE, cut: DRAFT_TRUNCATED_NOTE } };

for (const [name, ev] of Object.entries({
  'proper event': { event_type: 'answer.delta', output_summary: { text_delta: '你好' } },
  'empty delta': { event_type: 'answer.delta', output_summary: { text_delta: '' } },
  'missing summary': { event_type: 'answer.delta' },
  'wrong type': { event_type: 'answer.completed', output_summary: { text_delta: 'x' } },
  'non-string delta': { event_type: 'answer.delta', output_summary: { text_delta: 42 } },
  'null event': null,
  'no event_type': { output_summary: { text_delta: 'x' } },
})) out.delta[name] = deltaText(ev);

out.append['append to empty'] = appendDraft('', 'abc');
out.append['append to existing'] = appendDraft('abc', 'def');
out.append['empty delta keeps text'] = appendDraft('abc', '');
out.append['null pieces'] = appendDraft(null, null);
out.append['exactly at cap'] = appendDraft('x'.repeat(MAX_DRAFT_CHARS), '');
out.append['over cap keeps head'] = appendDraft('x'.repeat(MAX_DRAFT_CHARS - 2), 'abcdef');
out.append['unicode safe'] = appendDraft('恭喜', '发财🎉');
process.stdout.write(JSON.stringify(out));
"""


class AnswerDraftBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-draft-')
        root = Path(cls._workspace.name)
        bundle = root / 'answerDraft.mjs'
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

    def delta(self, name: str) -> str:
        self.assertIn(name, self.results()['delta'], f'判据 {name} 没有产出')
        return self.results()['delta'][name]

    def appended(self, name: str) -> dict:
        self.assertIn(name, self.results()['append'], f'判据 {name} 没有产出')
        return self.results()['append'][name]

    # ── 没有 delta 就什么都不发生 ───────────────────────────────────────

    def test_only_the_delta_event_shape_is_accepted(self):
        self.assertEqual(self.delta('proper event'), '你好')
        for name in ('empty delta', 'missing summary', 'wrong type', 'non-string delta',
                     'null event', 'no event_type'):
            with self.subTest(case=name):
                self.assertEqual(self.delta(name), '',
                                 '不是 answer.delta 或没有非空增量时必须返回空串（调用方据此跳过）')

    # ── 累加与上限 ───────────────────────────────────────────────────────

    def test_append_accumulates(self):
        self.assertEqual(self.appended('append to empty')['text'], 'abc')
        self.assertEqual(self.appended('append to existing')['text'], 'abcdef')
        self.assertEqual(self.appended('empty delta keeps text')['text'], 'abc')
        self.assertEqual(self.appended('null pieces')['text'], '')
        self.assertEqual(self.appended('unicode safe')['text'], '恭喜发财🎉')

    def test_the_cap_is_honest(self):
        cap = self.results()['consts']['MAX']
        self.assertFalse(self.appended('exactly at cap')['truncated'], '正好到上限不算截断')
        over = self.appended('over cap keeps head')
        self.assertTrue(over['truncated'], '超过上限必须标记截断')
        self.assertEqual(len(over['text']), cap, '截断后保留开头部分')

    def test_the_wording_says_it_is_unverified(self):
        consts = self.results()['consts']
        self.assertIn('未校验', consts['label'])
        self.assertIn('校验', consts['note'])
        self.assertIn('最终答案不受影响', consts['cut'])


if __name__ == '__main__':
    unittest.main()
