"""多轮上文：裁剪规则（**行为**）+ 服务端契约镜像（**跨语言**）。

`POST /v1/chat/stream` 早就接受 `history`（`sql_engine.normalize_history`），但前端从来不发送它
——每个追问都在真空里问，模型看不到上一轮。现在前端按**同一套常量**组装上文。

两条判据缺一不可：

1. 行为：保最新、单条截断、合计封顶、「丢/截」如实计数；失败与停止的回答不进上文。
2. 镜像：把前端真实组装出来的 `history` **交给服务端的 `history_error()`**，必须条条通过
   （返回 None）。只比对常量是不够的——形状、角色、空白内容都会被服务端拒。

用 esbuild + node **真执行** `chat/history.ts`。找不到 node/esbuild 时跳过。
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
MODULE = FRONTEND / 'src' / 'components' / 'chat' / 'history.ts'

_DRIVER = r"""
import { buildHistory, historyNotice, HISTORY_MAX_TURNS, HISTORY_MAX_ENTRY_CHARS,
         HISTORY_MAX_TOTAL_CHARS } from %(module)s;

const out = { plans: {}, notices: {}, limits: {
  turns: HISTORY_MAX_TURNS, entry: HISTORY_MAX_ENTRY_CHARS, total: HISTORY_MAX_TOTAL_CHARS } };

const u = (id, content) => ({ id, role: 'user', content });
const a = (id, content, status = 'done') => ({ id, role: 'assistant', content, status });

// 基本信息：成对、正序、可排除
out.plans['pairs'] = buildHistory([u('u1', '第一问'), a('a1', '第一答'),
                                   u('u2', '第二问'), a('a2', '第二答')]);
out.plans['exclude current'] = buildHistory([u('u1', '第一问'), a('a1', '第一答'),
                                             u('u2', '第二问'), a('a2', '')],
                                            { excludeIds: ['u2', 'a2'] });

// 失败 / 停止 / 空白不进上文；空白的用户消息也不进
out.plans['skip unusable'] = buildHistory([
  u('u1', '正常一问'), a('a1', '正常一答'),
  u('u2', '失败的一问'), a('a2', '这次请求被服务端拒绝…', 'error'),
  u('u3', '停止的一问'), a('a3', '', 'stopped'),
  u('u4', '   '), a('a4', '没有对应问题的回答'),
]);

// 条数上限：21 对可用 → 只装得下最近 10 对（20 条），其余 11 对＝22 条丢弃
{
  const many = [];
  for (let i = 1; i <= 21; i += 1) { many.push(u('u' + i, '第' + i + '问')); many.push(a('a' + i, '第' + i + '答')); }
  out.plans['turn cap'] = buildHistory(many);
}

// 单条截断
out.plans['entry truncation'] = buildHistory([u('u1', '问'), a('a1', 'x'.repeat(HISTORY_MAX_ENTRY_CHARS + 500))]);

// 合计封顶：5 对问答（各 2000 字符 → 每对 4000）→ 只装得下 2 对
{
  const big = [];
  for (let i = 1; i <= 5; i += 1) {
    big.push(u('u' + i, String(i).repeat(HISTORY_MAX_ENTRY_CHARS)));
    big.push(a('a' + i, String(i).repeat(HISTORY_MAX_ENTRY_CHARS)));
  }
  out.plans['total cap'] = buildHistory(big);
}

// 空输入
out.plans['nothing'] = buildHistory([]);
out.plans['null'] = buildHistory(null);

// 恰好卡在边界上：10 对 × (200+200 字符) = 8000、20 条 → 全部带上
{
  const edge = [];
  for (let i = 1; i <= 10; i += 1) {
    edge.push(u('u' + i, 'y'.repeat(200)));
    edge.push(a('a' + i, 'z'.repeat(200)));
  }
  out.plans['exact budget'] = buildHistory(edge);
}

for (const [name, plan] of Object.entries(out.plans)) out.notices[name] = historyNotice(plan);
out.notices['null plan'] = historyNotice(null);
process.stdout.write(JSON.stringify(out));
"""


class HistoryBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-history-')
        root = Path(cls._workspace.name)
        bundle = root / 'history.mjs'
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

    def plan(self, name: str) -> dict:
        self.assertIn(name, self.results()['plans'], f'判据 {name} 没有产出')
        return self.results()['plans'][name]

    # ── 组装 ─────────────────────────────────────────────────────────────

    def test_pairs_are_kept_in_chronological_order(self):
        entries = self.plan('pairs')['history']
        self.assertEqual([e['role'] for e in entries], ['user', 'assistant', 'user', 'assistant'])
        self.assertEqual([e['content'] for e in entries], ['第一问', '第一答', '第二问', '第二答'])
        self.assertEqual(self.plan('pairs')['droppedEntries'], 0)

    def test_this_turn_is_excluded(self):
        entries = self.plan('exclude current')['history']
        self.assertEqual([e['content'] for e in entries], ['第一问', '第一答'],
                         '本次这一轮不能被当成上文（问题会重复出现）')

    def test_only_complete_and_healthy_pairs_are_sent(self):
        # 只带「一问一答都在、且都正常」的对：失败/停止/空白的回答、以及没有对应问题的
        # 孤立回答都不进上文（它们是错误提示或半截话，当上下文只会污染模型）。
        plan = self.plan('skip unusable')
        self.assertEqual([e['role'] for e in plan['history']], ['user', 'assistant'],
                         '留下的必须是完整的一对')

    def test_failed_stopped_and_blank_turns_are_not_sent_as_context(self):
        entries = self.plan('skip unusable')['history']
        self.assertEqual([e['content'] for e in entries], ['正常一问', '正常一答'],
                         '失败/停止/空白的内容进上文只会污染模型上下文')

    def test_an_empty_conversation_produces_no_history(self):
        for name in ('nothing', 'null'):
            with self.subTest(case=name):
                plan = self.plan(name)
                self.assertEqual(plan['history'], [])
                self.assertEqual(plan['droppedEntries'], 0)

    # ── 上限 ─────────────────────────────────────────────────────────────

    def test_the_turn_cap_keeps_the_newest_and_reports_the_rest(self):
        plan = self.plan('turn cap')
        self.assertEqual(len(plan['history']), 20, '20 条 = 最近 10 对')
        self.assertEqual(plan['droppedEntries'], 22, '11 对 = 22 条被丢')
        self.assertEqual(plan['history'][0]['content'], '第12问',
                         '丢掉最早的：留下第 12..21 问')
        self.assertEqual(plan['history'][-1]['content'], '第21答')

    def test_an_over_long_entry_is_truncated_and_counted(self):
        plan = self.plan('entry truncation')
        self.assertEqual(len(plan['history']), 2, '问题+回答两条')
        self.assertEqual(len(plan['history'][1]['content']), 2000, '过长的回答被截到上限')
        self.assertEqual(plan['truncatedEntries'], 1)

    def test_the_total_budget_drops_the_oldest_entries(self):
        plan = self.plan('total cap')
        self.assertEqual(len(plan['history']), 4, '每对 4000 字符：只留最近 2 对')
        self.assertEqual(plan['droppedEntries'], 6, '3 对 = 6 条被丢')
        self.assertEqual(plan['history'][0]['content'][0], '4', '最早那对（第 1 对）被丢掉')

    def test_an_exact_budget_is_fully_kept(self):
        plan = self.plan('exact budget')
        self.assertEqual(len(plan['history']), 20)
        self.assertEqual(plan['droppedEntries'], 0)

    # ── 跨语言镜像：组装结果必须被服务端接受 ─────────────────────────────

    def test_every_built_history_is_accepted_by_the_server_contract(self):
        from datamind.sql_engine import (
            HISTORY_MAX_ENTRY_CHARS, HISTORY_MAX_TOTAL_CHARS, HISTORY_MAX_TURNS, history_error,
        )
        limits = self.results()['limits']
        self.assertEqual(limits['turns'], HISTORY_MAX_TURNS)
        self.assertEqual(limits['entry'], HISTORY_MAX_ENTRY_CHARS)
        self.assertEqual(limits['total'], HISTORY_MAX_TOTAL_CHARS)

        for name, plan in self.results()['plans'].items():
            with self.subTest(case=name):
                self.assertIsNone(history_error(plan['history']),
                                  f'{name} 组装出的 history 被服务端契约拒绝')
        # 空历史与服务端「None = 没有历史」等价：不传比传 [] 更保守，两种都不算违规
        self.assertIsNone(history_error(None))

    def test_the_builder_never_exceeds_the_contract_on_a_hostile_input(self):
        # 20 条上限 × 2000 字符上限 vs 8000 合计上限：三者互相约束，必须同时成立。
        for name, plan in self.results()['plans'].items():
            with self.subTest(case=name):
                total = sum(len(entry['content']) for entry in plan['history'])
                self.assertLessEqual(len(plan['history']), 20)
                self.assertLessEqual(total, 8000)
                self.assertTrue(all(entry['content'].strip() for entry in plan['history']))

    # ── 说明 ─────────────────────────────────────────────────────────────

    def test_a_trimmed_context_is_explained(self):
        capped = self.results()['notices']['turn cap']
        self.assertIn('只带了最近 20 条', capped)
        self.assertIn('更早的 22 条', capped)
        self.assertIn('看不到', capped, '必须说清「这部分内容本次回答看不到」')
        truncated = self.results()['notices']['entry truncation']
        self.assertIn('截短', truncated)

    def test_an_untrimmed_context_says_nothing(self):
        for name in ('pairs', 'exact budget', 'nothing', 'null plan'):
            with self.subTest(case=name):
                self.assertEqual(self.results()['notices'][name], '',
                                 '没有裁剪却给提示是噪音')


if __name__ == '__main__':
    unittest.main()
