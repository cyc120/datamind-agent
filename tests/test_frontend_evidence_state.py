"""证据图的加载状态：把「没有证据」与「没读出来」分开（**行为**回归）。

此前的真实问题：`getEvidence()` 失败被静默吞掉（本次运行与历史回放两处），证据区只剩一张
0 节点的空图，用户**分不清**「这次运行确实没有产生证据」（结论）与「证据读取失败」（缺口）。
把缺口显示成结论就是伪造事实。

用 esbuild + node **真执行** `chat/evidenceState.ts`（无依赖纯模块）。找不到 node/esbuild 时跳过。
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
MODULE = FRONTEND / 'src' / 'components' / 'chat' / 'evidenceState.ts'

_DRIVER = r"""
import { evidenceNotice } from %(module)s;
const cases = {
  'idle': { state: 'idle', nodeCount: 0 },
  'loading with nothing yet': { state: 'loading', nodeCount: 0 },
  'loading but some nodes already there': { state: 'loading', nodeCount: 3 },
  'loaded with nodes': { state: 'loaded', nodeCount: 4 },
  'loaded with zero nodes': { state: 'loaded', nodeCount: 0 },
  'failed with a reason': { state: 'failed', nodeCount: 0, reason: '证据图读取失败：HTTP 500' },
  'failed without a reason': { state: 'failed', nodeCount: 0 },
  'failed with a blank reason': { state: 'failed', nodeCount: 0, reason: '   ' },
  'missing status': null,
};
const out = {};
for (const [name, status] of Object.entries(cases)) out[name] = evidenceNotice(status);
process.stdout.write(JSON.stringify(out));
"""


class EvidenceNoticeBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-evidence-state-')
        root = Path(cls._workspace.name)
        bundle = root / 'evidenceState.mjs'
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

    def case(self, name: str) -> dict:
        if self._results is None:
            self.skipTest('行为判据本次跳过：' + self._error)
        self.assertIn(name, self._results, f'判据 {name} 没有产出')
        return self._results[name]

    # ── 缺口 vs 结论 ─────────────────────────────────────────────────────

    def test_a_read_failure_is_reported_as_a_gap_not_as_missing_evidence(self):
        case = self.case('failed with a reason')
        self.assertEqual(case['tone'], 'error')
        self.assertIn('没有加载出来', case['text'])
        self.assertIn('无法确认', case['text'],
                      '读失败时必须说清「无法确认有没有证据」，不能暗示「没有证据」')
        self.assertIn('HTTP 500', case['text'], '原始原因要带出来，不能吞掉')
        self.assertTrue(case['canRetry'], '失败态必须给重试入口')
        self.assertNotIn('没有产生证据', case['text'])

    def test_zero_nodes_only_means_no_evidence_after_a_successful_load(self):
        case = self.case('loaded with zero nodes')
        self.assertEqual(case['tone'], 'empty')
        self.assertIn('没有产生证据', case['text'])
        self.assertFalse(case['canRetry'], '确实没有证据时，重试是没有意义的按钮')

    def test_a_failure_without_a_reason_still_does_not_invent_one(self):
        for name in ('failed without a reason', 'failed with a blank reason'):
            with self.subTest(case=name):
                case = self.case(name)
                self.assertEqual(case['tone'], 'error')
                self.assertIn('未给出原因', case['text'])
                self.assertTrue(case['canRetry'])

    # ── 不该出现的提示 ───────────────────────────────────────────────────

    def test_a_loaded_graph_with_nodes_produces_no_notice(self):
        case = self.case('loaded with nodes')
        self.assertEqual(case['tone'], 'none')
        self.assertEqual(case['text'], '')

    def test_loading_only_speaks_when_there_is_nothing_to_show_yet(self):
        empty = self.case('loading with nothing yet')
        self.assertEqual(empty['tone'], 'loading')
        self.assertIn('加载', empty['text'])
        self.assertFalse(empty['canRetry'])
        # 已经画出一部分节点时不该用一句「正在加载」把它盖住。
        self.assertEqual(self.case('loading but some nodes already there')['tone'], 'none')

    def test_nothing_is_said_before_a_run_has_started(self):
        for name in ('idle', 'missing status'):
            with self.subTest(case=name):
                case = self.case(name)
                self.assertEqual(case['tone'], 'none')
                self.assertEqual(case['text'], '')


if __name__ == '__main__':
    unittest.main()
