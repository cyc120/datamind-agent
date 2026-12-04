"""会话与地址栏：状态 vs 一次性命令（**行为**回归）。

大众 AI 应用里当前对话**就是**地址的一部分（ChatGPT `/c/<id>`、DeepSeek 同形）：随时复制地址栏
就能把这段对话发给别人。本页此前的做法是把深链**一次性消费**后立刻 `replace('/app')` 清掉，
理由是「不想让深链在刷新后劫持用户手动切走的会话」——那个担心的真正解法是**让 URL 一直等于
当前会话**，于是 URL 永不过期，刷新回到同一段对话。

由此必须区分两类 query：**状态**（`session`，跟当前会话走）与**命令**（`q`/`mode`/`panel`，
执行一次就该消失，否则刷新会重放那次提问）。

用 esbuild + node **真执行** `chat/sessionUrl.ts`。找不到 node/esbuild 时跳过。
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
MODULE = FRONTEND / 'src' / 'components' / 'chat' / 'sessionUrl.ts'

_DRIVER = r"""
import { sessionRoute, querySession, needsSessionNavigation, stateQuery } from %(module)s;
const out = { routes: {}, queries: {}, nav: {}, state: {} };
for (const [name, value] of Object.entries({
  'a session': 'sess_abc', 'null': null, 'empty': '', 'blank': '   ', 'non string': 42,
})) out.routes[name] = sessionRoute(value);

for (const [name, query] of Object.entries({
  'session present': { session: 'sess_abc' },
  'session absent': {},
  'session blank': { session: '  ' },
  'session wrong type': { session: 7 },
  'null query': null,
  'undefined query': undefined,
})) out.queries[name] = querySession(query);

for (const [name, query, id] of [
  ['already in sync', { session: 'sess_abc' }, 'sess_abc'],
  ['route has none', {}, 'sess_abc'],
  ['route has another', { session: 'sess_other' }, 'sess_abc'],
  ['no session anywhere', {}, null],
  ['must clear the route', { session: 'sess_abc' }, null],
  ['route blank, session set', { session: '   ' }, 'sess_abc'],
  ['both blank', { session: '  ' }, '   '],
]) out.nav[name] = needsSessionNavigation(query, id);

for (const [name, id] of [['with session', 'sess_abc'], ['without session', null]]) {
  out.state[name] = stateQuery(id);
}
process.stdout.write(JSON.stringify(out));
"""


class SessionUrlBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-session-url-')
        root = Path(cls._workspace.name)
        bundle = root / 'sessionUrl.mjs'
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

    # ── 路由目标 ─────────────────────────────────────────────────────────

    def test_a_session_becomes_a_shareable_route(self):
        self.assertEqual(self.results()['routes']['a session'],
                         {'path': '/app', 'query': {'session': 'sess_abc'}})

    def test_no_session_means_a_clean_route(self):
        for name in ('null', 'empty', 'blank', 'non string'):
            with self.subTest(case=name):
                self.assertEqual(self.results()['routes'][name], {'path': '/app', 'query': {}},
                                 '没有会话时要给干净地址，而不是 session= 空值')

    # ── 读取 ─────────────────────────────────────────────────────────────

    def test_only_a_non_blank_string_counts_as_the_session(self):
        queries = self.results()['queries']
        self.assertEqual(queries['session present'], 'sess_abc')
        for name in ('session absent', 'session blank', 'session wrong type',
                     'null query', 'undefined query'):
            with self.subTest(case=name):
                self.assertEqual(queries[name], '')

    # ── 是否需要导航 ─────────────────────────────────────────────────────

    def test_no_navigation_when_the_route_already_matches(self):
        # 这条最重要：`replace` 是写操作，地址已经对了还写一次会反复进历史栈，
        # 还可能把正在处理的 `?q=` 命令参数提前抹掉。
        self.assertFalse(self.results()['nav']['already in sync'])
        self.assertFalse(self.results()['nav']['no session anywhere'])
        self.assertFalse(self.results()['nav']['both blank'])

    def test_navigation_is_required_whenever_they_differ(self):
        nav = self.results()['nav']
        self.assertTrue(nav['route has none'], '地址里没有会话但当前有：要补上')
        self.assertTrue(nav['route has another'], '地址里是另一个会话：要改过来')
        self.assertTrue(nav['must clear the route'], '会话没了（新建/删除）：地址要清干净')
        self.assertTrue(nav['route blank, session set'], '空白的 session 参数不算「已经一致」')

    # ── 命令参数清理后应当保留什么 ───────────────────────────────────────

    def test_clearing_commands_keeps_the_session(self):
        self.assertEqual(self.results()['state']['with session'], {'session': 'sess_abc'})
        self.assertEqual(self.results()['state']['without session'], {})


if __name__ == '__main__':
    unittest.main()
