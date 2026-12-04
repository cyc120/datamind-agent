"""「重新生成」的判定与拒绝理由：**行为**回归。

大众 AI 应用的常规：只允许重新生成**最后一条**回答，而且必须用**原来那次提问的参数**
（模式、限定文件）重跑。本页把参数记在那条用户消息上；历史会话回放不出这些参数，
那时必须**如实拒绝**而不是拿当前模式选择器里的值凑一次（那会变成另一个问题）。

用 esbuild + node **真执行** `chat/regenerate.ts`（无依赖纯模块）。找不到 node/esbuild 时跳过。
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
MODULE = FRONTEND / 'src' / 'components' / 'chat' / 'regenerate.ts'

MODE = 'industrial_sql'
REFS = [{'document_id': 'doc-1', 'document_version': 2, 'source_sha256': 'a' * 64,
         'parser_version': 'p1'}]

_DRIVER = r"""
import { regenerateSource, editSource, regenerateLabel } from %(module)s;

const out = { cases: {} };
const REQ = { question: '2026年9月A102工序30有多少个已测量批次？', mode: %(mode)s, documentRefs: %(refs)s };
const user = (over) => ({ id: 'u1', role: 'user', content: REQ.question, request: REQ, ...over });
const assistant = (over) => ({ id: 'a1', role: 'assistant', content: '答案', ...over });

const cases = {
  'last answer with a recorded request': [[user({}), assistant({})], 'a1', false],
  'while generating': [[user({}), assistant({})], 'a1', true],
  'target is the user message': [[user({}), assistant({})], 'u1', false],
  'unknown id': [[user({}), assistant({})], 'nope', false],
  'an earlier answer': [[user({}), assistant({}), user({ id: 'u2', request: REQ }),
                        assistant({ id: 'a2' })], 'a1', false],
  'history replay without a request': [[{ id: 'u1', role: 'user', content: '旧问题' },
                                        assistant({})], 'a1', false],
  'request with a blank question': [[user({ request: { question: '   ', mode: 'rag' } }),
                                     assistant({})], 'a1', false],
  'request without a mode': [[user({ request: { question: '问题' } }), assistant({})], 'a1', false],
  'nearest preceding user wins': [[user({ id: 'u1', request: { question: '第一问', mode: 'retail' } }),
                                   user({ id: 'u2', request: { question: '第二问', mode: 'rag' } }),
                                   assistant({})], 'a1', false],
  'no preceding user at all': [[assistant({})], 'a1', false],
};
for (const [name, [messages, id, running]] of Object.entries(cases)) {
  out.cases[name] = regenerateSource(messages, id, running);
}
out.cases['original parameters are returned as-is'] = regenerateSource([user({}), assistant({})], 'a1', false);
// 历史回放：没有 request，但有**问题原文** → 用问题原文 + auto 兜底，并标记 assumed
out.cases['history replay falls back to the question text'] =
  regenerateSource([{ id: 'u1', role: 'user', content: '旧问题原文' }, assistant({})], 'a1', false);
// 连问题原文都没有 → 仍然拒绝
out.cases['history replay without any question text'] =
  regenerateSource([{ id: 'u1', role: 'user', content: '   ' }, assistant({})], 'a1', false);
out.cases['edit falls back to the question text'] =
  editSource([{ id: 'u1', role: 'user', content: '旧问题原文' }, assistant({})], 'u1', false);

// ── 编辑已发问题：同一模块、同一套纪律 ──
const edits = {
  'last question with a request and an answer': [[user({}), assistant({})], 'u1', false],
  'while generating': [[user({}), assistant({})], 'u1', true],
  'target is the assistant': [[user({}), assistant({})], 'a1', false],
  'unknown id': [[user({}), assistant({})], 'nope', false],
  'an earlier question': [[user({}), assistant({ id: 'a1' }),
                           user({ id: 'u2', request: REQ }), assistant({ id: 'a2' })], 'u1', false],
  'history replay without a request': [[{ id: 'u1', role: 'user', content: '旧问题' },
                                        assistant({})], 'u1', false],
  'no answer to replace': [[user({})], 'u1', false],
};
out.edits = {};
for (const [name, [messages, id, running]] of Object.entries(edits)) {
  out.edits[name] = editSource(messages, id, running);
}
out.edits['original parameters are returned as-is'] = editSource([user({}), assistant({})], 'u1', false);

// 动作文案：跑过一次运行 → 重新生成；请求根本没跑起来 → 重试
out.labels = {
  'with a run id': regenerateLabel({ runId: 'run-1' }),
  'with a terminal status only': regenerateLabel({ runStatus: 'FAILED_WITH_EVIDENCE' }),
  'network failure (nothing ran)': regenerateLabel({ content: '请求失败，请确认后端服务已启动。' }),
  'empty run id': regenerateLabel({ runId: '' }),
  'null message': regenerateLabel(null),
};
process.stdout.write(JSON.stringify(out));
"""


class _RerunHarness(unittest.TestCase):
    """两个判据类共用的 esbuild+node harness（每个 TestCase 类各自跑 setUpClass）。"""

    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-regenerate-')
        root = Path(cls._workspace.name)
        bundle = root / 'regenerate.mjs'
        build = subprocess.run(
            [str(cls.esbuild), str(MODULE), '--format=esm', '--platform=neutral',
             '--log-level=error', f'--outfile={bundle}'],
            cwd=str(FRONTEND), capture_output=True, text=True)
        if build.returncode != 0:
            cls._error = build.stderr.strip() or 'esbuild failed'
            return
        driver = root / 'driver.mjs'
        driver.write_text(_DRIVER % {'module': json.dumps(str(bundle)),
                                     'mode': json.dumps(MODE),
                                     'refs': json.dumps(REFS)},
                          encoding='utf-8')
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

    def case(self, name: str) -> dict:
        self.assertIn(name, self.results()['cases'], f'判据 {name} 没有产出')
        return self.results()['cases'][name]

    # ── 允许的情况 ───────────────────────────────────────────────────────

    def test_the_last_answer_can_be_regenerated_with_its_original_parameters(self):
        case = self.case('last answer with a recorded request')
        self.assertTrue(case['ok'], case.get('reason'))
        self.assertEqual(case['request']['question'], '2026年9月A102工序30有多少个已测量批次？')
        self.assertEqual(case['request']['mode'], MODE,
                         '重新生成必须用当时的模式，不能用当前选择器里的值')
        self.assertEqual(case['request']['documentRefs'], REFS,
                         '限定文件也必须沿用当时那一组')

    def test_the_nearest_preceding_question_wins(self):
        case = self.case('nearest preceding user wins')
        self.assertTrue(case['ok'])
        self.assertEqual(case['request']['question'], '第二问')
        self.assertEqual(case['request']['mode'], 'rag')

    # ── 拒绝的情况：每条都要有可读理由 ───────────────────────────────────

    def test_while_generating_it_refuses_and_says_to_stop_first(self):
        case = self.case('while generating')
        self.assertFalse(case['ok'])
        self.assertIn('停止生成', case['reason'])

    def test_only_assistant_messages_can_be_regenerated(self):
        for name in ('target is the user message', 'unknown id'):
            with self.subTest(case=name):
                case = self.case(name)
                self.assertFalse(case['ok'])
                self.assertIn('助手', case['reason'])

    def test_an_earlier_answer_is_refused_because_later_turns_depend_on_it(self):
        case = self.case('an earlier answer')
        self.assertFalse(case['ok'])
        self.assertIn('最后一条', case['reason'])
        self.assertIn('前后矛盾', case['reason'], '理由要说清为什么不允许，而不是只说「不行」')

    def test_a_history_replay_falls_back_to_the_question_text_and_says_so(self):
        """契约在 23→24 轮变过一次，理由写在这里。

        原先是「历史回放没有记录参数 → 一律拒绝」。用真实浏览器打开旧会话才发现，那意味着
        **刷新之后重新生成/编辑两个按钮都不见了**（`rebuildMessages` 不回放 `request`）——
        主流用户会直接当成 bug。问题**原文**是可靠的、模式不是，所以改成：用问题原文 +
        `auto` 重跑，并把「参数是兜底的」这件事显式返回（`assumed` + `note`）让界面说出来。
        """
        case = self.case('history replay falls back to the question text')
        self.assertTrue(case['ok'], case.get('reason'))
        self.assertEqual(case['request']['question'], '旧问题原文')
        self.assertEqual(case['request']['mode'], 'auto', '没有记录模式时按 auto 重跑')
        self.assertTrue(case['assumed'], '必须标记「参数是兜底的」')
        self.assertIn('没有记录当时的模式', case['note'])
        self.assertIn('可能与你当时选的不同', case['note'],
                      '要说清检索范围可能不同，而不是含糊带过')

    def test_a_history_replay_with_no_question_text_at_all_is_still_refused(self):
        case = self.case('history replay without any question text')
        self.assertFalse(case['ok'], '连问题原文都没有就真的没有可重跑的落点')
        self.assertIn('提问原文', case['reason'])

    def test_malformed_recorded_requests_fall_back_to_the_question_text(self):
        # 记录里有字段但残缺（问题空白 / 没有 mode）时，退回「问题原文 + auto」这条兜底，
        # 而不是既不拒绝也不兜底地卡住。
        for name in ('request with a blank question', 'request without a mode'):
            with self.subTest(case=name):
                case = self.case(name)
                self.assertTrue(case['ok'], case.get('reason'))
                self.assertTrue(case['assumed'])
                self.assertEqual(case['request']['mode'], 'auto')

    def test_no_preceding_question_is_refused(self):
        case = self.case('no preceding user at all')
        self.assertFalse(case['ok'])
        self.assertTrue(case['reason'])

    def test_the_returned_parameters_are_the_original_object(self):
        case = self.case('original parameters are returned as-is')
        self.assertTrue(case['ok'])
        self.assertEqual(case['request']['documentRefs'], REFS)
        self.assertEqual(case['request']['mode'], MODE)


class RegenerateLabelBehaviourTests(_RerunHarness):
    """同一个按钮在两种处境下说两句不同的话（「重试」不能写成「重新生成」）。"""

    def label(self, name: str) -> str:
        self.assertIn(name, self.results()['labels'], f'判据 {name} 没有产出')
        return self.results()['labels'][name]

    def test_a_run_that_actually_ran_says_regenerate(self):
        self.assertEqual(self.label('with a run id'), '重新生成')
        self.assertEqual(self.label('with a terminal status only'), '重新生成',
                         '有终态就说明跑过（服务端失败也带着终态）')

    def test_a_request_that_never_ran_says_retry(self):
        # 网络失败 / 后端未启动：一个 SSE 事件都没收到，run_id 与终态都没有。
        # 说「重新生成」会让用户以为刚才已经有过一条回答。
        self.assertEqual(self.label('network failure (nothing ran)'), '重试')
        self.assertEqual(self.label('empty run id'), '重试', '空串不是一次运行')
        self.assertEqual(self.label('null message'), '重试')


class EditQuestionBehaviourTests(_RerunHarness):
    """编辑已发问题：与重新生成同一套纪律（只允许最后一条提问、沿用当时的参数）。"""

    def edit(self, name: str) -> dict:
        self.assertIn(name, self.results()['edits'], f'判据 {name} 没有产出')
        return self.results()['edits'][name]

    def test_the_last_question_can_be_edited_and_reuses_its_parameters(self):
        case = self.edit('last question with a request and an answer')
        self.assertTrue(case['ok'], case.get('reason'))
        self.assertEqual(case['request']['mode'], MODE,
                         '编辑重跑必须沿用当时的模式，不能用当前选择器里的值')
        self.assertEqual(case['request']['documentRefs'], REFS)

    def test_editing_is_refused_while_generating(self):
        case = self.edit('while generating')
        self.assertFalse(case['ok'])
        self.assertIn('停止生成', case['reason'])

    def test_only_the_users_own_questions_can_be_edited(self):
        for name in ('target is the assistant', 'unknown id'):
            with self.subTest(case=name):
                case = self.edit(name)
                self.assertFalse(case['ok'])
                self.assertIn('提问', case['reason'])

    def test_an_earlier_question_cannot_be_edited_in_place(self):
        case = self.edit('an earlier question')
        self.assertFalse(case['ok'])
        self.assertIn('最后一条提问', case['reason'])
        self.assertIn('前后矛盾', case['reason'], '要说清为什么只能改最后一条')

    def test_a_history_replay_falls_back_for_editing_too(self):
        # 编辑的兜底与重新生成同一套：这个用例名在 edits 里已经存在（历史回放 + 有原文）。
        case = self.edit('history replay without a request')
        self.assertTrue(case['ok'], case.get('reason'))
        self.assertEqual(case['request']['mode'], 'auto')
        self.assertTrue(case['assumed'])
        self.assertTrue(case['note'])

    def test_a_question_without_an_answer_is_refused(self):
        case = self.edit('no answer to replace')
        self.assertFalse(case['ok'])
        self.assertIn('没有对应的回答', case['reason'])

    def test_the_original_parameters_are_returned_for_the_rerun(self):
        case = self.edit('original parameters are returned as-is')
        self.assertTrue(case['ok'])
        self.assertEqual(case['request']['mode'], MODE)
        self.assertEqual(case['request']['documentRefs'], REFS)


if __name__ == '__main__':
    unittest.main()
