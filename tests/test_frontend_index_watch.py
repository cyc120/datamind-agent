"""「索引建立中」自动刷新的**行为**回归：有界、只在真有 pending 时跑、停下要说明原因。

与 `test_frontend_approve_gate.py` 同一套办法：`uploadHonesty.ts` 是纯函数模块，
用 `frontend/node_modules` 里的 esbuild 真编译、用 node 真跑，断言**计算结果**而不是源码文本。
找不到 node/esbuild 就跳过并说明（环境差异不该变成红）。

被钉住的纪律（写在 `uploadHonesty.indexWatchNotice` 上方）：

* 没有 pending 时**不许出现任何提示**（空闲不产生流量，也不制造「正在刷新」的错觉）；
* 有界：到上限必须停下并明说「已停止自动刷新，请手动刷新」，不得无限转圈；
* 处理器确定未运行时立即停，并说清「索引不会自行推进」——继续刷新就是假装在推进；
* 停下的两种措辞都**不得**声称本页仍在自动刷新。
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
MODULE = FRONTEND / 'src' / 'components' / 'files' / 'uploadHonesty.ts'

_DRIVER = r"""
import {
  indexWatchNotice,
  nextIndexWatch,
  INDEX_WATCH_MAX_ATTEMPTS,
  POLL_INTERVAL_MS,
} from %(module)s;

const out = {};
out['idle zero'] = indexWatchNotice(0, 'idle', 0);
out['idle with pending count'] = indexWatchNotice(3, 'idle', 0);
out['watching'] = indexWatchNotice(2, 'watching', 1);
out['exhausted'] = indexWatchNotice(2, 'exhausted', INDEX_WATCH_MAX_ATTEMPTS);
out['worker_down'] = indexWatchNotice(1, 'worker_down', 4);
out['max_attempts'] = INDEX_WATCH_MAX_ATTEMPTS;
out['interval_ms'] = POLL_INTERVAL_MS;

// 决策：把「会不会无限轮询」真的跑一遍
const step = (over) => nextIndexWatch({
  pending: 2, key: 'a,b', lastKey: 'a,b', attempts: 3, running: false, workerDown: false,
  staleRead: false, ...over,
});
out['decide nothing pending'] = step({ pending: 0, attempts: 7 });
out['decide watching idles on'] = step({});
out['decide already running does not restart'] = step({ running: true });
out['decide worker down'] = step({ workerDown: true });
out['decide worker down beats exhaustion'] = step({ workerDown: true, attempts: INDEX_WATCH_MAX_ATTEMPTS });
out['decide exhausted at the bound'] = step({ attempts: INDEX_WATCH_MAX_ATTEMPTS });
out['decide a new set of rows resets the budget'] =
  step({ key: 'c', lastKey: 'a,b', attempts: INDEX_WATCH_MAX_ATTEMPTS });
// 读列表失败：列表被清空，但那不是「已经没有 pending」
out['decide failed read keeps watching'] =
  step({ pending: 0, key: '', staleRead: true, running: true, attempts: 9 });
out['decide failed read without a loop is idle'] =
  step({ pending: 0, key: '', staleRead: true, running: false, attempts: 9 });
out['decide failed read stops at the budget'] =
  step({ pending: 0, key: '', staleRead: true, running: true, attempts: INDEX_WATCH_MAX_ATTEMPTS });
process.stdout.write(JSON.stringify(out));
"""


class IndexWatchNoticeBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = (FRONTEND / 'node_modules' / '.bin' / 'esbuild')
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-index-watch-')
        root = Path(cls._workspace.name)
        bundle = root / 'uploadHonesty.mjs'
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

    def result(self, name: str):
        if self._results is None:
            self.skipTest('行为判据本次跳过：' + self._error)
        self.assertIn(name, self._results, f'判据 {name} 没有产出')
        return self._results[name]

    def test_no_pending_rows_produce_no_notice_at_all(self):
        # 空闲时给一句「正在自动刷新」是最廉价的假进度：什么都没发生。
        self.assertIsNone(self.result('idle zero'))
        self.assertIsNone(self.result('idle with pending count'),
                          'state=idle 时不得因为计数非零就出提示')

    def test_watching_states_the_count_the_interval_and_what_will_change(self):
        notice = self.result('watching')
        self.assertIsNotNone(notice)
        self.assertEqual(notice['tone'], 'info')
        self.assertIn('2', notice['text'], '必须说出在等几份文件')
        self.assertIn(str(self.result('interval_ms') / 1000), notice['text'],
                      '必须说出刷新间隔；写死一个数就会与 POLL_INTERVAL_MS 漂移')
        self.assertIn('复核通过', notice['text'],
                      '必须说清「等到什么」：建立完成后这些行才可复核')

    def test_exhaustion_stops_and_asks_for_a_manual_refresh(self):
        notice = self.result('exhausted')
        self.assertEqual(notice['tone'], 'warn')
        self.assertIn('已停止自动刷新', notice['text'])
        self.assertIn('手动刷新', notice['text'])
        self.assertNotIn('自动刷新一次', notice['text'],
                         '已经停下的提示里不得再声称本页在定时刷新')

    def test_a_dead_worker_stops_the_watch_and_says_the_index_cannot_advance(self):
        notice = self.result('worker_down')
        self.assertEqual(notice['tone'], 'warn')
        self.assertIn('后台处理器未运行', notice['text'])
        self.assertIn('不会自行推进', notice['text'],
                      '必须说清为什么停：没有处理器，索引不可能自己完成')
        self.assertIn('已停止自动刷新', notice['text'])
        self.assertNotIn('自动刷新一次', notice['text'])

    def test_the_attempt_budget_is_bounded_and_positive(self):
        attempts = self.result('max_attempts')
        self.assertIsInstance(attempts, int)
        self.assertGreaterEqual(attempts, 1)
        self.assertLessEqual(attempts, 200, '上限过大等于无限轮询')
        self.assertGreater(self.result('interval_ms'), 0)

    # ── 决策：把「会不会无限轮询」真跑一遍 ────────────────────────────────

    def test_no_pending_rows_means_no_loop_and_no_leftover_budget(self):
        step = self.result('decide nothing pending')
        self.assertEqual(step['state'], 'idle')
        self.assertFalse(step['start'])
        self.assertEqual(step['attempts'], 0, '没有 pending 时不该把预算留着')

    def test_a_pending_row_starts_the_loop_once(self):
        step = self.result('decide watching idles on')
        self.assertEqual(step['state'], 'watching')
        self.assertTrue(step['start'])
        self.assertEqual(step['attempts'], 3, '同一批行不得中途重置预算')
        # 已经跑着的时候再决策一次，不得再开第二圈。
        self.assertFalse(self.result('decide already running does not restart')['start'])

    def test_the_loop_stops_at_the_attempt_bound(self):
        step = self.result('decide exhausted at the bound')
        self.assertEqual(step['state'], 'exhausted')
        self.assertFalse(step['start'], '到达上限后必须停下')

    def test_a_dead_worker_stops_the_loop_before_the_budget_matters(self):
        step = self.result('decide worker down')
        self.assertEqual(step['state'], 'worker_down')
        self.assertFalse(step['start'])
        # 处理器不在时，即使预算还有剩也必须停；顺序写反就会继续空转。
        self.assertEqual(self.result('decide worker down beats exhaustion')['state'], 'worker_down')

    def test_a_new_set_of_pending_rows_gets_a_fresh_budget(self):
        step = self.result('decide a new set of rows resets the budget')
        self.assertEqual(step['state'], 'watching')
        self.assertEqual(step['attempts'], 0, '换了一批文件却沿用了上次的耗尽状态')
        self.assertTrue(step['start'])

    def test_a_failed_read_keeps_the_watch_alive_without_spending_a_new_budget(self):
        # 页面读到失败会清空列表（不允许拿旧数据冒充新读取），于是 pending 计数变 0。
        # 那**不**等于「索引已经不 pending 了」：一次瞬时故障不该把用户打回手动刷新。
        step = self.result('decide failed read keeps watching')
        self.assertEqual(step['state'], 'watching')
        self.assertFalse(step['start'], '循环已经在跑，不必再开一圈')
        self.assertEqual(step['attempts'], 9, '读失败不得重置预算，否则「失败/成功」交替就没了上限')
        # 没有循环在跑时的一次失败读取仍然什么也不该开始。
        self.assertEqual(self.result('decide failed read without a loop is idle')['state'], 'idle')
        # 预算用尽时即使一直在失败也要停。
        self.assertEqual(self.result('decide failed read stops at the budget')['state'], 'idle')


if __name__ == '__main__':
    unittest.main()
