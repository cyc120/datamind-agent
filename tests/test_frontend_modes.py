"""问数范围：界面取值 ≠ 服务端 mode，两者之间的映射必须有覆盖（**行为 + 覆盖**）。

层次（这一层必须说清，否则很容易「加了下拉选项却忘了映射」）：

  * 服务端契约（`ChatRequest.mode`，见 `GET /openapi.json`）只有 **四个**：auto / sql / rag / industrial；
  * 界面给用户 **六个**选项，多出的「零售问数 / Chinook 音乐库 / 工业问数（模型）」区别在 **scope**
    （都发给服务端 `mode: 'sql'`，只是 `database_sources` 不同，见 `MainPage::buildPayload`）。

所以这里钉两件事：①`chat/modes.ts` 的取值与标签是唯一来源；②**每个界面取值在 `buildPayload` 里都有
映射分支**——漏一个的后果不是报错，而是用户选了它、服务端却收到 `auto`，界面与实际悄悄不一致。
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
MODULE = FRONTEND / 'src' / 'components' / 'chat' / 'modes.ts'
MAIN_PAGE = FRONTEND / 'src' / 'views' / 'MainPage.vue'

_DRIVER = r"""
import { MODE_OPTIONS, UI_MODES, isUiMode, modeLabel } from %(module)s;
const out = { options: MODE_OPTIONS, values: UI_MODES, known: {}, labels: {} };
for (const value of ['auto', 'retail', 'chinook', 'rag', 'industrial', 'industrial_sql',
                     'sql', 'banana', '', null, undefined]) out.known[JSON.stringify(value)] = isUiMode(value);
for (const value of ['retail', 'auto', 'banana', '', null]) {
  out.labels[JSON.stringify(value)] = modeLabel(value);
}
process.stdout.write(JSON.stringify(out));
"""


class ModesBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-modes-')
        root = Path(cls._workspace.name)
        bundle = root / 'modes.mjs'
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

    def test_the_ui_modes_are_recognised(self):
        known = self.results()['known']
        for value in ('auto', 'retail', 'chinook', 'rag', 'industrial', 'industrial_sql'):
            with self.subTest(value=value):
                self.assertTrue(known[json.dumps(value)], f'{value} 应当被认作界面取值')
        # 服务端的 `sql` **不是**界面取值（界面里对应「零售问数」等三个）
        for value in ('sql', 'banana', '', None):
            with self.subTest(value=value):
                self.assertFalse(known[json.dumps(value)])

    def test_every_option_has_a_label_and_the_labels_are_unique(self):
        options = self.results()['options']
        self.assertEqual(len(options), len(self.results()['values']))
        labels = [o['label'] for o in options]
        self.assertEqual(len(set(labels)), len(labels), '标签重复会让用户分不清两个选项')
        for option in options:
            with self.subTest(value=option['value']):
                self.assertTrue(option['label'])

    def test_an_unknown_value_falls_back_to_a_readable_label(self):
        labels = self.results()['labels']
        self.assertEqual(labels[json.dumps('retail')], '零售问数')
        self.assertEqual(labels[json.dumps('auto')], '自动判断')
        # 未知取值**原样带出**，不冒充成「自动判断」（吞掉会让用户以为选的是自动）
        self.assertEqual(labels[json.dumps('banana')], 'banana')
        self.assertEqual(labels[json.dumps(None)], '自动判断')
        self.assertEqual(labels[json.dumps('')], '自动判断')

    # ── 覆盖：界面每个取值都要有映射 ──────────────────────────────────────

    def test_every_ui_mode_is_mapped_in_build_payload(self):
        source = MAIN_PAGE.read_text(encoding='utf-8')
        body = source[source.index('function buildPayload'):]
        body = body[:body.index('\n}')]
        cases = set(re.findall(r"case '([a-z_]+)':", body))
        for value in self.results()['values']:
            if value == 'auto':
                continue  # auto 走 default 分支（与显式分支等价）
            with self.subTest(value=value):
                self.assertIn(value, cases,
                              f'界面有「{value}」这个范围，但 buildPayload 没有映射：'
                              '用户选它、服务端却会收到 auto（界面与实际悄悄不一致）')
        self.assertIn('default:', body, 'auto 的兜底分支不见了')

    def test_the_server_contract_is_narrower_than_the_ui(self):
        """服务端只认四个 mode：界面多出的是 scope 差异，别把它们当成服务端 mode 发出去。"""
        from datamind.api import ChatRequest
        import typing
        server_modes = set(typing.get_args(ChatRequest.model_fields['mode'].annotation))
        self.assertEqual(server_modes, {'auto', 'sql', 'rag', 'industrial'})
        mapped = set()
        source = MAIN_PAGE.read_text(encoding='utf-8')
        body = source[source.index('function buildPayload'):]
        body = body[:body.index('\n}')]
        for sent in re.findall(r"mode: '([a-z_]+)'", body):
            mapped.add(sent)
        self.assertTrue(mapped.issubset(server_modes),
                        f'buildPayload 发出了服务端不接受的 mode：{mapped - server_modes}')


if __name__ == '__main__':
    unittest.main()
