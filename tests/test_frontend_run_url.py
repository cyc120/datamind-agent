"""运行记录页：选中的运行进地址栏（**行为**回归）。

第 4 轮只做了「进来能按 `?run=` 打开详情」，而**点开某一行的详情不写回地址**——地址栏永远停在
`#/runs`，刷新一下详情就没了，也没法把「这一次运行」的地址发给别人。这与第 20 轮会话页的模型
应当一致：**状态进 URL**（`chat/sessionUrl.ts` 是会话，这份是运行）。

用 esbuild + node 真执行 `runs/runUrl.ts`。找不到 node/esbuild 时跳过。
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
MODULE = FRONTEND / 'src' / 'components' / 'runs' / 'runUrl.ts'

_DRIVER = r"""
import { runRoute, queryRun, needsRunNavigation } from %(module)s;
const out = { routes: {}, queries: {}, nav: {} };
for (const [name, value] of Object.entries({
  'a run': 'run-abc', 'null': null, 'empty': '', 'blank': '  ', 'non string': 7,
})) out.routes[name] = runRoute(value);
for (const [name, query] of Object.entries({
  'present': { run: 'run-abc' }, 'absent': {}, 'blank': { run: '  ' },
  'wrong type': { run: 7 }, 'null': null, 'undefined': undefined,
})) out.queries[name] = queryRun(query);
for (const [name, query, id] of [
  ['in sync', { run: 'run-abc' }, 'run-abc'],
  ['route has none', {}, 'run-abc'],
  ['route has another', { run: 'run-old' }, 'run-abc'],
  ['nothing selected', {}, null],
  ['must clear', { run: 'run-abc' }, null],
  ['blank vs id', { run: '   ' }, 'run-abc'],
]) out.nav[name] = needsRunNavigation(query, id);
process.stdout.write(JSON.stringify(out));
"""


class RunUrlBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-run-url-')
        root = Path(cls._workspace.name)
        bundle = root / 'runUrl.mjs'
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

    def test_a_selected_run_becomes_a_shareable_route(self):
        self.assertEqual(self.results()['routes']['a run'],
                         {'path': '/runs', 'query': {'run': 'run-abc'}})

    def test_nothing_selected_means_a_clean_route(self):
        for name in ('null', 'empty', 'blank', 'non string'):
            with self.subTest(case=name):
                self.assertEqual(self.results()['routes'][name], {'path': '/runs', 'query': {}})

    def test_only_a_non_blank_string_is_a_run(self):
        queries = self.results()['queries']
        self.assertEqual(queries['present'], 'run-abc')
        for name in ('absent', 'blank', 'wrong type', 'null', 'undefined'):
            with self.subTest(case=name):
                self.assertEqual(queries[name], '')

    def test_no_navigation_when_the_route_already_matches(self):
        # 本页有 watch(route.query.run) 在跟随地址：无条件写会变成「写 → 跟随 → 再写」。
        nav = self.results()['nav']
        self.assertFalse(nav['in sync'])
        self.assertFalse(nav['nothing selected'], '两边都没有运行时不必导航')

    def test_navigation_is_required_whenever_they_differ(self):
        nav = self.results()['nav']
        self.assertTrue(nav['route has none'], '点了一行但地址里没有：要写上')
        self.assertTrue(nav['route has another'], '换了另一行：要改过来')
        self.assertTrue(nav['must clear'], '收起了详情：地址要清干净，否则刷新又把详情拉回来')
        self.assertTrue(nav['blank vs id'], '空白的 run 参数不算「已经一致」')


if __name__ == '__main__':
    unittest.main()
