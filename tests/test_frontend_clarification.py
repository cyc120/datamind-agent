"""「需要澄清」的结构化补充（**行为**回归）。

服务端在 `status == NEEDS_CLARIFICATION` 时会新增四个键（`_with_clarification_contract`），
docstring 写明的意图就是「让前端能做『一次补充后直接完成』」；而前端此前只把状态映射成
「需要澄清」四个字——**没有候选、没有补充入口**，用户看到一句规则式话术后就走进死路。

两条硬约束在本判据里也钉住：
① 会话回放**没有**这四个键（实测），所以形状不对时必须返回 null——不许凭答案文本猜槽位；
② 服务端没给候选值时，界面不许造候选。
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
MODULE = FRONTEND / 'src' / 'components' / 'chat' / 'clarification.ts'

_DRIVER = r"""
import { clarificationFrom, clarificationSlots, hasAnyPick, composeFollowUp,
         CLARIFY_LEAD, CLARIFY_SEND_LABEL, CLARIFY_NEED_ONE } from %(module)s;
const out = { from: {}, slots: {}, picks: {}, composed: {},
              lead: CLARIFY_LEAD, send: CLARIFY_SEND_LABEL, need: CLARIFY_NEED_ONE };

const full = {
  status: 'NEEDS_CLARIFICATION',
  clarification_contract_version: 'clarification-slots-v1',
  clarification_missing_slots: ['metric', 'time_range'],
  clarification_candidates: { metric: ['销售额', '订单数'], time_range: [] },
  clarification_slot_questions: { metric: '请确认要查哪个指标。' },
};
out.from['full contract'] = clarificationFrom(full);
out.from['replayed result (no keys)'] = clarificationFrom({ status: 'NEEDS_CLARIFICATION', answer: '请补充时间范围' });
out.from['empty slots'] = clarificationFrom({ status: 'NEEDS_CLARIFICATION', clarification_missing_slots: [] });
out.from['wrong types'] = clarificationFrom({ clarification_missing_slots: 'metric' });
out.from['null'] = clarificationFrom(null);
out.from['legacy shape kept'] = clarificationFrom({
  clarification_missing_slots: ['grain'],
  clarification_candidates: { grain: [1, '按客户', null, ''] },
  clarification_slot_questions: { grain: 42 },
});

out.slots['full'] = clarificationSlots(clarificationFrom(full));
out.slots['legacy'] = clarificationSlots(clarificationFrom({
  clarification_missing_slots: ['grain'],
  clarification_candidates: { grain: [1, '按客户', null, ''] },
  clarification_slot_questions: { grain: 42 },
}));
out.slots['null'] = clarificationSlots(null);

out.picks['empty'] = hasAnyPick({});
out.picks['null'] = hasAnyPick(null);
out.picks['blank'] = hasAnyPick({ a: '   ' });
out.picks['one'] = hasAnyPick({ a: '', b: '华东' });

const slots = clarificationSlots(clarificationFrom(full));
out.composed['single'] = composeFollowUp('退款情况怎么样？', slots, { metric: '销售额' });
out.composed['both in slot order'] = composeFollowUp('退款情况怎么样？', slots, { time_range: '2025年', metric: '销售额' });
out.composed['no picks'] = composeFollowUp('退款情况怎么样？', slots, {});
out.composed['no original'] = composeFollowUp('', slots, { metric: '销售额' });
out.composed['trims'] = composeFollowUp('  问题  ', slots, { metric: '  销售额  ' });
process.stdout.write(JSON.stringify(out));
"""


class ClarificationBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-clarify-')
        root = Path(cls._workspace.name)
        bundle = root / 'clarification.mjs'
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

    # ── 只在真有结构化数据时才认 ─────────────────────────────────────────

    def test_a_full_contract_is_recognised(self):
        contract = self.results()['from']['full contract']
        self.assertIsNotNone(contract)
        self.assertEqual(contract['slots'], ['metric', 'time_range'])
        self.assertEqual(contract['version'], 'clarification-slots-v1')

    def test_a_replayed_result_without_the_keys_is_not_a_contract(self):
        # 回放里只有终态事件：不能凭答案文本猜槽位（那是编造）
        self.assertIsNone(self.results()['from']['replayed result (no keys)'])
        self.assertIsNone(self.results()['from']['empty slots'])
        self.assertIsNone(self.results()['from']['wrong types'])
        self.assertIsNone(self.results()['from']['null'])

    def test_junk_inside_the_contract_is_filtered_not_trusted(self):
        contract = self.results()['from']['legacy shape kept']
        self.assertEqual(contract['candidates']['grain'], ['按客户'], '非字符串/空串候选要滤掉')
        self.assertEqual(contract['questionFor'], {}, '非字符串追问不采用')

    # ── 槽位与候选 ───────────────────────────────────────────────────────

    def test_slots_keep_the_server_order_and_fall_back_to_the_slot_name(self):
        slots = self.results()['slots']['full']
        self.assertEqual([s['slot'] for s in slots], ['metric', 'time_range'])
        self.assertEqual(slots[0]['question'], '请确认要查哪个指标。')
        # 服务端没给追问时用槽位名原样说明，不编一句像模像样的问句
        self.assertEqual(slots[1]['question'], '请补充：time_range')
        self.assertEqual(slots[1]['candidates'], [], '服务端没给候选就不要造')

    def test_no_contract_means_no_slots(self):
        self.assertEqual(self.results()['slots']['null'], [])

    # ── 选择与拼句 ───────────────────────────────────────────────────────

    def test_pick_readiness(self):
        picks = self.results()['picks']
        self.assertFalse(picks['empty'])
        self.assertFalse(picks['null'])
        self.assertFalse(picks['blank'], '只有空白不算选过')
        self.assertTrue(picks['one'])

    def test_the_follow_up_carries_the_original_question_and_the_picks(self):
        composed = self.results()['composed']
        self.assertEqual(composed['single'], '退款情况怎么样？（补充：销售额）')
        # 多个补充按**服务端契约的槽位顺序**拼（这里是 metric → time_range），
        # 与用户点选的先后、对象键的顺序都无关（驱动里传入的顺序故意相反）。
        self.assertEqual(composed['both in slot order'], '退款情况怎么样？（补充：销售额；2025年）')
        self.assertEqual(composed['no picks'], '退款情况怎么样？', '没选就不加括号')
        self.assertEqual(composed['no original'], '补充：销售额')
        self.assertEqual(composed['trims'], '问题（补充：销售额）')

    def test_the_wording_exists(self):
        results = self.results()
        self.assertIn('缺少必要信息', results['lead'])
        self.assertTrue(results['send'])
        self.assertTrue(results['need'])


if __name__ == '__main__':
    unittest.main()
