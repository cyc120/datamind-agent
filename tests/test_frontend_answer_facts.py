"""答案的「执行事实」：跑过了 ≠ 语义验证过了（**行为**回归）。

服务端一直发这些字段（`sql_engine.semantic_verification` 的 docstring 明确要求把「已执行」与
「语义已验证」分开暴露，弱契约下**不能**声称已验证；`agent.py` 里 `turns_used` 的注释也写明
只统计**真正交给模型**的历史轮数），而前端此前一个都没读——用户只看到「置信度」和数字。

对一个问数应用来说，最坏的情况不是查不出来，而是**数字对了、指标口径错了**却显示成一切正常。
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
MODULE = FRONTEND / 'src' / 'components' / 'chat' / 'answerFacts.ts'

_DRIVER = r"""
import { verificationFact, contextFact, snapshotFact, elapsedFact, shortSnapshotId,
         WEAK_CONTRACT_MARK } from %(module)s;
const out = { verify: {}, context: {}, snapshots: {}, elapsed: {}, shortIds: {}, mark: WEAK_CONTRACT_MARK };
const cases = {
  'strong and verified': { executed: true, semantically_verified: true, verification_contract: 'retail_metric_ast_contract', verification_reasons: [] },
  'strong but findings failed': { executed: true, semantically_verified: false, verification_contract: 'retail_metric_ast_contract', verification_reasons: ['VERIFICATION_FAILED: x'] },
  'weak contract only time scope': { executed: true, semantically_verified: false, verification_contract: 'time_scope_only', verification_reasons: ['SEMANTIC_CONTRACT_WEAK: only the normalized time scope was checked'] },
  'executed without a conclusion': { executed: true },
  'nothing at all': {},
  'null': null,
  'unknown contract name': { executed: true, semantically_verified: true, verification_contract: 'brand_new_contract' },
  'verified flag without executed': { semantically_verified: true, verification_contract: 'time_scope_only' },
  'not executed and nothing else': { executed: false },
};
for (const [name, value] of Object.entries(cases)) out.verify[name] = verificationFact(value);
for (const [name, sent, used] of [
  ['no history sent', 0, 0], ['sent and unused', 4, 0], ['sent and used', 4, 2],
  ['replay with usage', undefined, 2], ['replay without usage', undefined, 0],
  ['nullish', null, null], ['used without sent', 0, 3],
]) out.context[name] = contextFact(sent, used);
for (const [name, value] of Object.entries({
  'full snapshot': { source_snapshot_id: 'snap-demo_retail-e9495c660cd1' },
  'short snapshot': { source_snapshot_id: 'snap-x' },
  'blank snapshot': { source_snapshot_id: '   ' },
  'no snapshot': {},
  'null': null,
})) out.snapshots[name] = snapshotFact(value);
for (const [route, ms] of [['sql', 8], ['sql', 1250.4], ['rag', 3379.3], ['rag', 250],
                           ['industrial', 4200], ['sql', 0], ['rag', null], ['sql', undefined]]) {
  out.elapsed[route + ':' + ms] = elapsedFact(route, ms);
}
out.shortIds = {
  long: shortSnapshotId('snap-demo_retail-e9495c660cd1'),
  short: shortSnapshotId('snap-x'),
  empty: shortSnapshotId(''),
  nullish: shortSnapshotId(null),
};
process.stdout.write(JSON.stringify(out));
"""


class AnswerFactsBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-answer-facts-')
        root = Path(cls._workspace.name)
        bundle = root / 'answerFacts.mjs'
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

    def verify(self, name: str) -> dict:
        self.assertIn(name, self.results()['verify'], f'判据 {name} 没有产出')
        return self.results()['verify'][name]

    def context(self, name: str) -> dict:
        self.assertIn(name, self.results()['context'], f'判据 {name} 没有产出')
        return self.results()['context'][name]

    # ── 语义校验 ─────────────────────────────────────────────────────────

    def test_verified_under_a_strong_contract_reads_as_verified(self):
        fact = self.verify('strong and verified')
        self.assertEqual(fact['tone'], 'ok')
        self.assertIn('语义已校验', fact['text'])
        self.assertIn('零售指标 AST 契约', fact['text'], '契约名要翻成人话')

    def test_a_weak_contract_is_not_sold_as_verified(self):
        for name in ('weak contract only time scope', 'strong but findings failed'):
            with self.subTest(case=name):
                fact = self.verify(name)
                self.assertEqual(fact['tone'], 'warn', '弱校验/未通过必须是警示，不能显示成通过')
                self.assertIn('语义未验证', fact['text'])
                self.assertNotIn('已校验', fact['text'])

    def test_the_weak_reason_reaches_the_reader(self):
        fact = self.verify('weak contract only time scope')
        self.assertIn('只校验了时间范围', fact['title'])
        self.assertIn('执行成功', fact['title'], '要说清「执行成功但语义没验证」的区别')

    def test_an_execution_without_a_conclusion_is_not_called_verified(self):
        fact = self.verify('executed without a conclusion')
        self.assertEqual(fact['tone'], 'warn')
        self.assertIn('语义未校验', fact['text'])
        self.assertNotIn('已校验', fact['text'])

    def test_missing_or_empty_shapes_say_nothing(self):
        for name in ('nothing at all', 'null', 'not executed and nothing else'):
            with self.subTest(case=name):
                self.assertEqual(self.verify(name)['text'], '',
                                 '拿不到字段就什么都不说：不猜、也不默认成通过')

    def test_an_unknown_contract_is_shown_verbatim(self):
        fact = self.verify('unknown contract name')
        self.assertEqual(fact['tone'], 'ok')
        self.assertIn('brand_new_contract', fact['text'],
                      '不认识的契约名要原样带出，别翻译成某个已知结论')

    # ── 上文用量 ─────────────────────────────────────────────────────────

    def test_no_history_and_no_usage_says_nothing(self):
        for name in ('no history sent', 'nullish', 'replay without usage'):
            with self.subTest(case=name):
                self.assertEqual(self.context(name)['text'], '',
                                 '第一次提问没有上文，显示「未使用上文」是噪音')

    def test_history_sent_but_unused_is_stated(self):
        fact = self.context('sent and unused')
        self.assertEqual(fact['tone'], 'warn')
        self.assertIn('没有使用上文', fact['text'])
        self.assertIn('工业核验', fact['title'], '要给出可能的原因，而不是让人以为出了问题')

    def test_usage_is_stated_even_when_the_client_did_not_record_what_it_sent(self):
        # 回放里没有 receipt of historySent，但 used>0 本身就是证明
        fact = self.context('replay with usage')
        self.assertEqual(fact['tone'], 'ok')
        self.assertIn('使用上文 2 轮', fact['text'])

    def test_sent_and_used_names_the_count(self):
        fact = self.context('sent and used')
        self.assertIn('使用上文 2 轮', fact['text'])
        self.assertIn('4 条', fact['title'], '标题里说明客户端带了几条，便于对照')


    # ── 数据快照与耗时 ───────────────────────────────────────────────────

    def test_a_sql_answer_names_the_data_snapshot_it_used(self):
        fact = self.results()['snapshots']['full snapshot']
        self.assertEqual(fact['tone'], 'ok')
        self.assertIn('数据快照', fact['text'])
        # 展示取 id **尾部 8 位**（快照 id 形如 snap-<source>-<12hex>，尾部是区分部分）
        self.assertIn('5c660cd1', fact['text'], '留尾部够区分')
        self.assertIn('snap-demo_retail-e9495c660cd1', fact['title'], '完整 id 放 title')

    def test_no_snapshot_says_nothing(self):
        for name in ('blank snapshot', 'no snapshot', 'null'):
            with self.subTest(case=name):
                self.assertEqual(self.results()['snapshots'][name]['text'], '')

    def test_short_ids(self):
        ids = self.results()['shortIds']
        self.assertEqual(ids['long'], '…5c660cd1')
        self.assertEqual(ids['short'], 'snap-x', '本来就短的原样显示')
        self.assertEqual(ids['empty'], '')
        self.assertEqual(ids['nullish'], '')

    def test_elapsed_labels_differ_by_route(self):
        elapsed = self.results()['elapsed']
        self.assertEqual(elapsed['sql:8']['text'], '查询耗时 8ms')
        self.assertEqual(elapsed['sql:1250.4']['text'], '查询耗时 1.3s', '过一秒换单位')
        self.assertEqual(elapsed['rag:3379.3']['text'], '回答耗时 3.4s')
        self.assertEqual(elapsed['industrial:4200']['text'], '核验耗时 4.2s')
        # SQL 的 elapsed_ms 是库执行时间、RAG 的是生成时间：措辞必须区分，不能混成一句
        self.assertIn('数据库执行', elapsed['sql:8']['title'])
        self.assertIn('检索与生成', elapsed['rag:3379.3']['title'])

    def test_every_route_has_a_usable_label(self):
        # 三条路线各自的耗时字段不同名（SQL 在 sql_result、RAG 单独记、工业在 industrial_result），
        # 所以三条都要能出话；工业那一路此前根本没有值可用（标签是死的）。
        elapsed = self.results()['elapsed']
        for key in ('sql:8', 'rag:3379.3', 'industrial:4200'):
            with self.subTest(case=key):
                self.assertTrue(elapsed[key]['text'], f'{key} 应当有说法')

    def test_no_or_invalid_elapsed_says_nothing(self):
        elapsed = self.results()['elapsed']
        for key in ('sql:0', 'rag:null', 'sql:undefined'):
            with self.subTest(case=key):
                self.assertEqual(elapsed[key]['text'], '',
                                 '0/空/缺失都不显示：0ms 不是「很快」，是没记录')


if __name__ == '__main__':
    unittest.main()
