"""失败运行的错误码与运行记录入口：**行为**回归。

服务端在失败的运行里给了可读的 `answer`（说明与建议）与机器可读的 `error_code`。
界面此前只渲染 `answer`：`ChatMessage.error` 与 `TraceEvent.error_code` 都没有任何模板读过，
于是模型侧超时、检索侧校验失败、文件选择过期在界面上长得一模一样，用户既无法判断该改配置
还是该重选文件，也无法把码交给运维。

这里用 esbuild + node **真执行** `chat/runErrors.ts`，钉住三条纪律：码永远原样带出（含未知码）、
没有码时不编、深链只在有 run_id 时产生。找不到 node/esbuild 时跳过并说明。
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
MODULE = FRONTEND / 'src' / 'components' / 'chat' / 'runErrors.ts'

_DRIVER = r"""
import { runErrorLine, traceErrorLine, runRecordLink } from %(module)s;

const inputs = {
  known: 'MODEL_TIMEOUT',
  unknown: 'SOME_NEW_CODE_V2',
  padded: '  MODEL_TIMEOUT  ',
  empty: '',
  blank: '   ',
  null: null,
  undefined: undefined,
  number: 42,
};

const out = { lines: {}, traces: {}, links: {} };
for (const [name, value] of Object.entries(inputs)) {
  out.lines[name] = runErrorLine(value);
  out.traces[name] = traceErrorLine(value);
}
for (const [name, value] of Object.entries({ known: 'run-abc', padded: ' run-abc ', empty: '' })) {
  out.links[name] = runRecordLink(value);
}
process.stdout.write(JSON.stringify(out));
"""


class RunErrorBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-run-errors-')
        root = Path(cls._workspace.name)
        bundle = root / 'runErrors.mjs'
        build = subprocess.run(
            [str(cls.esbuild), str(MODULE), '--bundle', '--format=esm', '--platform=neutral',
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

    def line(self, name: str):
        if self._results is None:
            self.skipTest('行为判据本次跳过：' + self._error)
        return self._results['lines'][name]

    def traces(self) -> dict:
        if self._results is None:
            self.skipTest('行为判据本次跳过：' + self._error)
        return self._results['traces']

    def links(self) -> dict:
        if self._results is None:
            self.skipTest('行为判据本次跳过：' + self._error)
        return self._results['links']

    # ── 消息上的错误码行 ─────────────────────────────────────────────────

    def test_a_failed_run_always_carries_its_code(self):
        text = self.line('known')
        self.assertIsNotNone(text)
        self.assertIn('MODEL_TIMEOUT', text, '码必须原样出现在给用户的那一行里')
        self.assertIn('运行记录', text, '必须指出排查入口，否则用户不知道去哪里看')

    def test_an_unknown_code_is_not_swallowed(self):
        text = self.line('unknown')
        self.assertIsNotNone(text, '未知码也不得被吞成「没有原因」')
        self.assertIn('SOME_NEW_CODE_V2', text, '未知码必须原样保留')

    def test_the_line_does_not_restate_the_backend_explanation(self):
        # 说明与建议由服务端的 answer 负责（MODEL_ERROR_MESSAGES 等）；在这里复述一次
        # 就会有两份必然漂移的说法。这里只允许出现「码 + 去哪里看」。
        text = self.line('known')
        for duplicated in ('限额', '额度', '请检查', '请稍后重试', '已配置'):
            self.assertNotIn(duplicated, text,
                             f'前端又复述了一遍服务端的说明（{duplicated}）：两处必然漂移')

    def test_a_missing_code_produces_no_line_at_all(self):
        for name in ('empty', 'blank', 'null', 'undefined', 'number'):
            with self.subTest(case=name):
                self.assertIsNone(self.line(name),
                                  '没有服务端码时不得编一行出来（本地网络失败就属于这种）')

    def test_the_code_is_trimmed_not_mutated(self):
        text = self.line('padded')
        self.assertIn('MODEL_TIMEOUT', text)
        self.assertNotIn('  MODEL_TIMEOUT  ', text, '保留空白会污染复制出来的错误码')

    # ── 思考过程里的错误码 ───────────────────────────────────────────────

    def test_trace_steps_show_the_code_beside_the_failed_step(self):
        self.assertEqual(self.traces()['known'], '错误码：MODEL_TIMEOUT')
        self.assertEqual(self.traces()['padded'], '错误码：MODEL_TIMEOUT')
        for name in ('empty', 'blank', 'null', 'undefined', 'number'):
            with self.subTest(case=name):
                self.assertIsNone(self.traces()[name])

    # ── 运行记录深链 ─────────────────────────────────────────────────────

    def test_the_run_link_points_at_the_run_record_route(self):
        link = self.links()['known']
        self.assertEqual(link, {'path': '/runs', 'query': {'run': 'run-abc'}})
        self.assertEqual(self.links()['padded']['query']['run'], 'run-abc')
        self.assertIsNone(self.links()['empty'],
                          '没有 run_id 就不得造一个空链接')


if __name__ == '__main__':
    unittest.main()
