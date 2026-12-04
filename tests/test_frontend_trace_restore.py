"""历史会话里的「读取这次运行的过程」：按需、可见、失败有退路（**行为**回归）。

事实：`thinking` 只由**实时 SSE** 填，`rebuildMessages` 从不设置它 → **刷新之后每条回答的
「思考过程」都不声不响地不见了**（模板只写 `v-if="m.thinking && m.thinking.length"`）。
过程并没丢：`GET /v1/runs/{run_id}/events` 返回同源的 `trace_events`，客户端也早就导出
`getEvents()`——**但全仓没有任何地方调用它**（与多轮上文同型：能力写了、入口忘了）。

本判据跑纯模块 `chat/traceRestore.ts`。找不到 node/esbuild 时跳过。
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
MODULE = FRONTEND / 'src' / 'components' / 'chat' / 'traceRestore.ts'

_DRIVER = r"""
import { canLoadTrace, traceErrorText, TRACE_LOAD_LABEL, TRACE_LOAD_HINT } from %(module)s;
const out = { can: {}, errors: {}, label: TRACE_LOAD_LABEL, hint: TRACE_LOAD_HINT };
const base = { status: 'done', runId: 'run-1', thinking: [] };
const cases = {
  'finished without a trace': base,
  'live trace already there': { ...base, thinking: [{ event_id: 'e1' }] },
  'still running': { ...base, status: 'running' },
  'no runId': { ...base, runId: null },
  'loading': { ...base, traceLoading: true },
  'failed before': { ...base, traceError: '读取运行过程失败：x' },
  'stopped turn': { ...base, status: 'stopped' },
  'error turn': { ...base, status: 'error' },
  'nothing': null,
  'missing thinking field': { status: 'done', runId: 'run-1' },
};
for (const [name, value] of Object.entries(cases)) out.can[name] = canLoadTrace(value);
for (const reason of ['HTTP 500', '', null, undefined, '   ']) {
  out.errors[JSON.stringify(reason)] = traceErrorText(reason);
}
process.stdout.write(JSON.stringify(out));
"""


class TraceRestoreBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-trace-restore-')
        root = Path(cls._workspace.name)
        bundle = root / 'traceRestore.mjs'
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

    def can(self, name: str) -> bool:
        self.assertIn(name, self.results()['can'], f'判据 {name} 没有产出')
        return self.results()['can'][name]

    # ── 什么时候给入口 ───────────────────────────────────────────────────

    def test_a_finished_run_without_a_trace_offers_the_entry(self):
        self.assertTrue(self.can('finished without a trace'))
        self.assertTrue(self.can('missing thinking field'),
                        '没有 thinking 字段也该给入口（回放出来的消息就是这样）')

    def test_the_entry_is_not_offered_when_it_would_be_wrong(self):
        for name in ('live trace already there', 'still running', 'no runId',
                     'loading', 'failed before', 'stopped turn', 'error turn', 'nothing'):
            with self.subTest(case=name):
                self.assertFalse(self.can(name),
                                 f'{name} 不该给「读取过程」入口')

    # ── 措辞 ─────────────────────────────────────────────────────────────

    def test_the_entry_explains_why_it_is_needed(self):
        # 用户是「先看到过程、刷新后不见了」，所以要讲清：没随会话回放 + 过程没丢 + 还有别的入口
        hint = self.results()['hint']
        self.assertIn('没有随会话一起回放', hint)
        self.assertIn('运行记录', hint)
        self.assertTrue(self.results()['label'])

    def test_every_failure_text_keeps_a_way_out(self):
        for key, text in self.results()['errors'].items():
            with self.subTest(reason=key):
                self.assertIn('读取运行过程失败', text)
                self.assertIn('运行记录', text, '失败必须给出退路，不能只说失败')
        self.assertIn('服务端没有给出原因', self.results()['errors']['null'],
                      '没有原因时要说「没有原因」，而不是留空')


if __name__ == '__main__':
    unittest.main()
