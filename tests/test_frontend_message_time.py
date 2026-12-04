"""消息时间：两个时钟必须说清来源（**行为**回归）。

主流对话界面每条消息都带时间。这里此前完全没有——回答下面只有「置信度 + run id」。
难点不在格式化，而在**时间有两个来源**：

  * 回放出来的历史消息带服务端的 `started_at`（权威）；
  * 实时跑出来的消息服务端**没有**返回时间（`FinalResult` 里没有时间字段），只能用本机时钟。

本机时间可能与服务端差几分钟甚至更多，所以用本机时间时**必须标出来源**，不能装作服务端时间。
用 esbuild + node 真执行 `chat/messageTime.ts`。找不到 node/esbuild 时跳过。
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
MODULE = FRONTEND / 'src' / 'components' / 'chat' / 'messageTime.ts'

_DRIVER = r"""
import { messageTime, formatCompact, SERVER_TIME_TITLE, LOCAL_TIME_TITLE } from %(module)s;
const now = new Date('2026-11-23T15:00:00');
const out = { cases: {}, formats: {}, serverTitle: SERVER_TIME_TITLE, localTitle: LOCAL_TIME_TITLE };
// 同一天（本机时区）：只显示 HH:MM
out.cases['today from server'] = messageTime(new Date('2026-11-23T09:05:00').toISOString(), null, now);
// 同一年但不是今天：MM-DD HH:MM
out.cases['this year'] = messageTime(new Date('2026-03-04T08:07:00').toISOString(), null, now);
// 更早：YYYY-MM-DD HH:MM
out.cases['older'] = messageTime(new Date('2025-12-31T23:59:00').toISOString(), null, now);
// 服务端时间优先于本机时间
out.cases['server wins'] = messageTime(new Date('2026-11-23T09:05:00').toISOString(),
                                       new Date('2026-11-23T14:00:00').getTime(), now);
// 没有服务端时间 → 本机时间（并标出来源）
out.cases['local fallback'] = messageTime(null, new Date('2026-11-23T14:30:00').getTime(), now);
out.cases['empty server string'] = messageTime('   ', new Date('2026-11-23T14:30:00').getTime(), now);
// 服务端给了坏时间 → 退回本机时间（不当作有效）
out.cases['bad server iso'] = messageTime('not-a-date', new Date('2026-11-23T14:30:00').getTime(), now);
// 两边都没有 → 不显示（宁可不显示也不编一个）
out.cases['nothing'] = messageTime(null, null, now);
out.cases['bad local'] = messageTime(null, Number.NaN, now);
out.cases['zero local'] = messageTime(null, 0, now);
process.stdout.write(JSON.stringify(out));
"""


class MessageTimeBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-message-time-')
        root = Path(cls._workspace.name)
        bundle = root / 'messageTime.mjs'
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
        self.assertIn(name, self._results['cases'], f'判据 {name} 没有产出')
        return self._results['cases'][name]

    # ── 来源 ─────────────────────────────────────────────────────────────

    def test_a_server_time_is_used_and_named_as_such(self):
        case = self.case('today from server')
        self.assertEqual(case['source'], 'server')
        self.assertEqual(case['title'], self._title('serverTitle'))

    def test_the_local_clock_is_only_a_fallback_and_is_labelled(self):
        for name in ('local fallback', 'empty server string', 'bad server iso'):
            with self.subTest(case=name):
                case = self.case(name)
                self.assertEqual(case['source'], 'local',
                                 '本机时钟只能在服务端没给时间时兜底')
                self.assertEqual(case['title'], self._title('localTitle'),
                                 '用本机时间必须标出来源（两个时钟不能混着装）')

    def test_the_server_time_wins_when_both_exist(self):
        case = self.case('server wins')
        self.assertEqual(case['source'], 'server')
        self.assertEqual(case['text'], '09:05', '同时存在时必须用服务端时间')
        self.assertNotEqual(case['text'], '14:00')

    def test_without_any_usable_time_nothing_is_shown(self):
        for name in ('nothing', 'bad local', 'zero local'):
            with self.subTest(case=name):
                case = self.case(name)
                self.assertEqual(case['text'], '', '没有可用时间就什么都不显示，不许编')
                self.assertEqual(case['source'], 'none')

    def _title(self, key: str) -> str:
        if self._results is None:
            self.skipTest('行为判据本次跳过：' + self._error)
        return self._results[key]

    # ── 粒度 ─────────────────────────────────────────────────────────────

    def test_today_shows_only_the_clock(self):
        self.assertEqual(self.case('today from server')['text'], '09:05')
        self.assertEqual(self.case('local fallback')['text'], '14:30')

    def test_other_days_carry_the_date(self):
        self.assertEqual(self.case('this year')['text'], '03-04 08:07')
        self.assertEqual(self.case('older')['text'], '2025-12-31 23:59')

    def test_the_two_sources_have_different_wording(self):
        # 措辞不同才有意义：用户能看出「这条时间是服务端记的，还是本机记的」
        self.assertNotEqual(self._title('serverTitle'), self._title('localTitle'))
        self.assertIn('服务端', self._title('serverTitle'))
        self.assertIn('本机', self._title('localTitle'))
        self.assertIn('差异', self._title('localTitle'))


if __name__ == '__main__':
    unittest.main()
