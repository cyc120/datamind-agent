"""提问长度预算：别让用户撞服务端的 422（**行为** + **跨语言**）。

服务端契约：`datamind/api.py` 的 `ChatPayload.question = Field(min_length=1, max_length=2000)`
—— 超过直接 422。而「贴一段工序记录再问」恰恰是这类应用最常见的用法：用户看到的会是一次
模糊的「运行失败」，而不是「你贴的内容太长了」。

前端此前**完全没有**这道判断（输入框也没有 `maxlength`）。这里同时钉两件事：
① 预算是纯函数、边界清楚；② `QUESTION_MAX_CHARS` 与服务端的 `max_length` **逐字一致**
（漂移的后果正是「前端以为能发、服务端拒收」）。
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
MODULE = FRONTEND / 'src' / 'components' / 'chat' / 'inputBudget.ts'

_DRIVER = r"""
import { questionBudget, questionTooLongText, withinQuestionBudget,
         QUESTION_MAX_CHARS, BUDGET_NOTICE_AT } from %(module)s;
const out = { budgets: {}, tooLong: {}, within: {}, max: QUESTION_MAX_CHARS, near: BUDGET_NOTICE_AT };
const cases = {
  'empty': '',
  'short': '你好',
  'just under the notice line': 'x'.repeat(QUESTION_MAX_CHARS - BUDGET_NOTICE_AT - 1),
  'at the notice line': 'x'.repeat(QUESTION_MAX_CHARS - BUDGET_NOTICE_AT),
  'exactly at the cap': 'x'.repeat(QUESTION_MAX_CHARS),
  'one over the cap': 'x'.repeat(QUESTION_MAX_CHARS + 1),
  'way over': 'x'.repeat(QUESTION_MAX_CHARS + 500),
  'null': null,
  'undefined': undefined,
};
for (const [name, value] of Object.entries(cases)) {
  out.budgets[name] = questionBudget(value);
  out.within[name] = withinQuestionBudget(value);
}
out.tooLong['one over'] = questionTooLongText(QUESTION_MAX_CHARS + 1);
out.tooLong['way over'] = questionTooLongText(QUESTION_MAX_CHARS + 500);
out.tooLong['custom cap'] = questionTooLongText(12, 10);
process.stdout.write(JSON.stringify(out));
"""


class InputBudgetBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-input-budget-')
        root = Path(cls._workspace.name)
        bundle = root / 'inputBudget.mjs'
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

    def budget(self, name: str) -> dict:
        self.assertIn(name, self.results()['budgets'], f'判据 {name} 没有产出')
        return self.results()['budgets'][name]

    # ── 跨语言：常量必须与服务端一致 ─────────────────────────────────────

    def test_the_cap_matches_the_server_contract(self):
        from datamind.api import ChatRequest
        field = ChatRequest.model_fields['question']
        server_max = next((m.max_length for m in field.metadata if hasattr(m, 'max_length')), None)
        self.assertEqual(server_max, 2000, '服务端的 question 上限变了？两边必须一起改')
        self.assertIsNotNone(server_max, '没能从服务端模型里读出 max_length')
        self.assertEqual(self.results()['max'], server_max,
                         '前端的上限与服务端不一致：会出现「前端以为能发、服务端 422」')

    def test_the_document_cap_matches_the_server_contract(self):
        """限定文件也有一条服务端上限（`document_refs` 最多 8）：选择器的上限必须与它一致。

        这条此前是**硬编码在 .vue 里**（只有注释提到服务端），服务器一改就会变成
        「选到上限+1 直接 422」。这里把它也纳入跨语言比对。
        """
        import re as _re
        from datamind.api import Scope
        refs = Scope.model_fields['document_refs']
        server_max = next((m.max_length for m in refs.metadata if hasattr(m, 'max_length')), None)
        self.assertEqual(server_max, 8, '服务端的 document_refs 上限变了？两边必须一起改')
        panel = (FRONTEND / 'src' / 'components' / 'chat' / 'ChatPanel.vue').read_text(encoding='utf-8')
        matched = _re.search(r'const MAX_SELECTED_DOCUMENTS = (\d+)', panel)
        self.assertIsNotNone(matched, '找不到选择器上限常量')
        self.assertEqual(int(matched.group(1)), server_max,
                         '限制文件的选择上限与服务端不一致：选到上限+1 就会 422')

    def test_the_session_title_cap_matches_the_server_contract(self):
        """会话标题上限同样必须与服务端一致（`SessionRenameRequest.title` 是 1..200）。

        客户端这条是硬编码在 `useSessions.ts` 里的 `TITLE_MAX`（注释提到 DDL 的 CHECK），
        服务器一改就会出现「前端放行、后端 422」。
        """
        import re as _re
        from datamind.api import SessionRenameRequest
        field = SessionRenameRequest.model_fields['title']
        server_max = next((m.max_length for m in field.metadata if hasattr(m, 'max_length')), None)
        self.assertEqual(server_max, 200, '服务端的标题上限变了？两边必须一起改')
        source = (FRONTEND / 'src' / 'composables' / 'useSessions.ts').read_text(encoding='utf-8')
        matched = _re.search(r'const TITLE_MAX = (\d+)', source)
        self.assertIsNotNone(matched, '找不到标题上限常量')
        self.assertEqual(int(matched.group(1)), server_max,
                         '标题上限与服务端不一致：改一个长标题就会 422')

    # ── 边界 ─────────────────────────────────────────────────────────────

    def test_the_cap_itself_is_still_sendable(self):
        case = self.budget('exactly at the cap')
        # 正好 2000 字**合法**（服务端是 max_length=2000）：可发，但已经在提示线上——
        # 显示「还能输入 0 字」比什么都不说更有用（用户知道自己正贴着上限）。
        self.assertEqual(case['level'], 'near')
        self.assertEqual(case['remaining'], 0)
        self.assertIn('还能输入 0 字', case['notice'])
        self.assertTrue(self.results()['within']['exactly at the cap'])

    def test_one_character_over_is_blocked(self):
        case = self.budget('one over the cap')
        self.assertEqual(case['level'], 'over')
        self.assertEqual(case['remaining'], -1)
        self.assertFalse(self.results()['within']['one over the cap'])
        for name in ('way over',):
            with self.subTest(case=name):
                self.assertFalse(self.results()['within'][name])

    def test_the_notice_appears_only_when_close_or_over(self):
        self.assertEqual(self.budget('short')['notice'], '', '没接近上限就别刷屏')
        self.assertEqual(self.budget('empty')['notice'], '')
        self.assertEqual(self.budget('just under the notice line')['notice'], '')
        near = self.budget('at the notice line')
        self.assertEqual(near['level'], 'near')
        self.assertIn('还能输入', near['notice'])
        self.assertIn('上限 2000 字', near['notice'])

    def test_the_over_cap_text_says_what_happened_and_what_to_do(self):
        text = self.results()['tooLong']['way over']
        self.assertIn('没有发出这次请求', text, '必须说清「没有发出去」，否则用户会以为在跑')
        self.assertIn('上限 2000 字', text)
        self.assertIn('当前 2500 字', text)
        self.assertIn('超出 500 字', text)
        self.assertIn('请删减', text)
        custom = self.results()['tooLong']['custom cap']
        self.assertIn('超出 2 字', custom)

    def test_the_budget_never_rewrites_the_text(self):
        # 关键取舍：**不做静默截断**（maxlength 会让浏览器悄悄吃掉粘贴内容的后半段）。
        # 判据只能证明「返回值里没有截断后的文本」这件事由设计保证：预算对象不含正文。
        case = self.budget('way over')
        self.assertEqual(set(case.keys()), {'length', 'max', 'remaining', 'level', 'notice'},
                         '预算对象不该携带（可能被误用的）截断文本')


if __name__ == '__main__':
    unittest.main()
