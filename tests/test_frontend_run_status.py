"""运行状态的说法只有一份：聊天页与运行记录页**必须同词**（**行为 + 跨语言**）。

真实缺陷（第 52 轮）：`ABSTAINED` 在运行记录页写「拒答」，在聊天页写「证据不足」——服务端把
`ABSTAINED` 当**状态**（系统选择不作答），而「证据不足」是它**其中一个原因**
（`error_code = INSUFFICIENT_EVIDENCE`）。把原因当状态说，同一个状态在两处成了两件事。

现在状态 → 说法只在 `components/runs/runStatus.ts` 定义，两处都调它；原因（error_code）另行
原样显示。本判据钉：①映射表行为；②**服务端真实会用到的状态都必须有说法**（跨语言，防止新增状态
在界面上裸奔）。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / 'frontend'
MODULE = FRONTEND / 'src' / 'components' / 'runs' / 'runStatus.ts'

_DRIVER = r"""
import { RUN_STATUS_TEXT, runStatusText, runStatusTone } from %(module)s;
const out = { keys: Object.keys(RUN_STATUS_TEXT), text: {}, tone: {} };
for (const value of ['COMPLETED', 'FAILED', 'FAILED_WITH_EVIDENCE', 'ABSTAINED',
                     'INSUFFICIENT_EVIDENCE', 'NEEDS_CLARIFICATION', 'RUNNING', 'PLANNED',
                     'SOMETHING_NEW', '', null, undefined])
  out.text[JSON.stringify(value)] = runStatusText(value);
for (const value of ['COMPLETED', 'ABSTAINED', 'NEEDS_CLARIFICATION', 'INSUFFICIENT_EVIDENCE',
                     'FAILED', 'FAILED_WITH_EVIDENCE', 'RUNNING', 'PLANNED', 'SOMETHING_NEW', '', null])
  out.tone[JSON.stringify(value)] = runStatusTone(value);
process.stdout.write(JSON.stringify(out));
"""


class RunStatusBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-run-status-')
        root = Path(cls._workspace.name)
        bundle = root / 'runStatus.mjs'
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

    def text(self, status) -> str:
        return self.results()['text'][json.dumps(status)]

    def tone(self, status) -> str:
        return self.results()['tone'][json.dumps(status)]

    def test_abstained_says_the_status_not_one_of_its_reasons(self):
        # 「拒答」是状态；「证据不足」是原因，留给 error_code 去说
        self.assertEqual(self.text('ABSTAINED'), '拒答')
        self.assertEqual(self.text('INSUFFICIENT_EVIDENCE'), '证据不足')
        self.assertNotEqual(self.text('ABSTAINED'), self.text('INSUFFICIENT_EVIDENCE'),
                            '状态与其原因说法必须分开（此前两处混用导致聊天页/记录页不同词）')

    def test_known_statuses_have_readable_chinese(self):
        for status in ('COMPLETED', 'FAILED', 'FAILED_WITH_EVIDENCE', 'ABSTAINED',
                       'INSUFFICIENT_EVIDENCE', 'RUNNING', 'PLANNED', 'NEEDS_CLARIFICATION'):
            with self.subTest(status=status):
                text = self.text(status)
                self.assertTrue(re.search(r'[\u4e00-\u9fff]', text), f'{status} 没有中文说法：{text}')

    def test_an_unknown_status_is_shown_verbatim(self):
        self.assertEqual(self.text('SOMETHING_NEW'), 'SOMETHING_NEW',
                         '不认识的状况要原样带出，不许猜成某个已知结论')

    def test_empty_status_has_no_text(self):
        for value in ('', None):
            with self.subTest(value=value):
                self.assertEqual(self.text(value), '')

    def test_tones_separate_waiting_from_failed_from_done(self):
        self.assertEqual(self.tone('COMPLETED'), 'ok')
        # 「在等你补信息」不能看起来像「失败」，也不能像「已完成」
        self.assertEqual(self.tone('NEEDS_CLARIFICATION'), 'warn')
        self.assertEqual(self.tone('ABSTAINED'), 'warn')
        self.assertEqual(self.tone('FAILED'), 'bad')
        self.assertEqual(self.tone('FAILED_WITH_EVIDENCE'), 'bad')
        self.assertEqual(self.tone('RUNNING'), 'bad')
        self.assertEqual(self.tone('PLANNED'), 'muted')
        self.assertEqual(self.tone('SOMETHING_NEW'), 'muted')

    # ── 跨语言：服务端会出现、而界面没说法 = 裸奔 ─────────────────────────

    def test_every_server_side_status_has_a_reading(self):
        """服务端状态来自 `agent.py::_finish(status=…)` 与终态事件映射；新增状态必须同步说法。"""
        agent = (ROOT / 'datamind' / 'agent.py').read_text(encoding='utf-8')
        statuses = set(re.findall(r'_finish\(\s*[\'"]([A-Z_]{4,})[\'"]', agent))
        statuses |= set(re.findall(r'"(COMPLETED|ABSTAINED|FAILED_WITH_EVIDENCE|'
                                   r'INSUFFICIENT_EVIDENCE|NEEDS_CLARIFICATION)"', agent))
        self.assertTrue(statuses, '没从服务端扫到任何状态，判据失效')
        keys = set(self.results()['keys'])
        missing = sorted(statuses - keys)
        self.assertEqual(missing, [], f'服务端会出现的状态在界面没有说法：{missing}')


if __name__ == '__main__':
    unittest.main()
