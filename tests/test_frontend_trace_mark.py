"""思考步骤的状态标记：**只有真的成功才画 ✓**（行为回归）。

真实来源：在浏览器里跑一次真实问答，DOM 里 9 个步骤中有一个 `class="mark running"`，
字形却是 **✓** —— 因为模板写的是 `failed ? '✕' : warning ? '!' : '✓'`，**兜底就是成功**。
那条 `tool.started`（工具开始调用）没有任何「结束」事件，运行结束后也永久显示 ✓，
看起来像「这一步成功完成」。未来新增或拼错的状态同样会静默变成 ✓。

服务端只给四种状态（`datamind/agent.py`）：succeeded / failed / warning / running。
用 esbuild + node 真执行 `chat/traceMark.ts`。找不到 node/esbuild 时跳过。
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
MODULE = FRONTEND / 'src' / 'components' / 'chat' / 'traceMark.ts'

_DRIVER = r"""
import { traceMark } from %(module)s;
const out = {};
for (const status of ['succeeded', 'failed', 'warning', 'running',
                      'SUCCEEDED', ' succeeded ', 'pending', '', null, undefined, 'skipped', 42]) {
  out[JSON.stringify(status)] = traceMark(status);
}
process.stdout.write(JSON.stringify(out));
"""


class TraceMarkBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-trace-mark-')
        root = Path(cls._workspace.name)
        bundle = root / 'traceMark.mjs'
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

    def mark(self, status) -> dict:
        if self._results is None:
            self.skipTest('行为判据本次跳过：' + self._error)
        key = json.dumps(status)
        self.assertIn(key, self._results, f'判据 {key} 没有产出')
        return self._results[key]

    def test_the_four_real_server_statuses_map_to_four_distinct_marks(self):
        self.assertEqual(self.mark('succeeded')['glyph'], '✓')
        self.assertEqual(self.mark('failed')['glyph'], '✕')
        self.assertEqual(self.mark('warning')['glyph'], '!')
        self.assertEqual(self.mark('running')['glyph'], '…')
        classes = {self.mark(s)['cls'] for s in ('succeeded', 'failed', 'warning', 'running')}
        self.assertEqual(len(classes), 4, '四种状态必须能被区分开（颜色/样式各不同）')

    def test_a_running_step_is_not_shown_as_success(self):
        mark = self.mark('running')
        self.assertNotEqual(mark['glyph'], '✓', '进行中绝不能画成成功')
        self.assertEqual(mark['cls'], 'running')
        self.assertIn('未收到结束事件', mark['label'],
                      '悬停要说清「这条事件没有结束」，而不是含糊的「进行中」')

    def test_an_unknown_status_is_not_shown_as_success(self):
        for status in ('pending', 'skipped', '', None, 42):
            with self.subTest(status=status):
                mark = self.mark(status)
                self.assertNotEqual(mark['glyph'], '✓', f'{status} 不许兜底成成功')
                self.assertEqual(mark['cls'], 'unknown')
                self.assertIn('未知', mark['label'])

    def test_case_and_padding_do_not_change_the_meaning(self):
        self.assertEqual(self.mark('SUCCEEDED')['cls'], 'succeeded')
        self.assertEqual(self.mark(' succeeded ')['glyph'], '✓')

    def test_every_mark_carries_a_readable_label(self):
        for key, mark in self._results.items():
            with self.subTest(status=key):
                self.assertTrue(mark['glyph'])
                self.assertTrue(mark['cls'])
                self.assertTrue(mark['label'], '无障碍/悬停都要有一句话')


if __name__ == '__main__':
    unittest.main()
