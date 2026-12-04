"""输入草稿：按会话隔离、空白不落盘、存储不可用不算错（**行为**回归）。

此前问数页的输入框是纯组件内状态：点一下侧边栏的另一个会话，正在写的那段问题就没了
（写了一半的长问题很常见——尤其要贴一段工序/批次描述时）。大众 AI 应用的常规行为是
**每个会话各存各的草稿**。

用 esbuild + node **真执行** `chat/draft.ts`（存储可注入，因此这些规则可以被直接跑出来）。
找不到 node/esbuild 时跳过。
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
MODULE = FRONTEND / 'src' / 'components' / 'chat' / 'draft.ts'

_DRIVER = r"""
import { draftKey, readDraft, writeDraft, clearDraft, DRAFT_PREFIX, MAX_DRAFT_CHARS } from %(module)s;

class FakeStore {
  constructor() { this.data = new Map(); this.calls = []; }
  getItem(key) { this.calls.push(['get', key]); return this.data.has(key) ? this.data.get(key) : null; }
  setItem(key, value) { this.calls.push(['set', key]); this.data.set(key, value); }
  removeItem(key) { this.calls.push(['remove', key]); this.data.delete(key); }
}
const throwing = {
  getItem() { throw new Error('SECURITY_ERR'); },
  setItem() { throw new Error('SECURITY_ERR'); },
  removeItem() { throw new Error('SECURITY_ERR'); },
};

const out = { keys: {}, cases: {}, throwing: {}, constants: { prefix: DRAFT_PREFIX, max: MAX_DRAFT_CHARS } };

for (const [name, value] of Object.entries({
  'session id': 'sess_abc123',
  'empty': '',
  'null': null,
  'undefined': undefined,
  'weird chars': 'a/b c#d%%$',
  'very long': 'x'.repeat(200),
})) out.keys[name] = draftKey(value);

// 隔离：两个会话各存各的
{
  const store = new FakeStore();
  writeDraft('s1', '第一问没写完', store);
  writeDraft('s2', '第二会话的草稿', store);
  out.cases['isolated'] = { s1: readDraft('s1', store), s2: readDraft('s2', store), size: store.data.size };
}

// 新对话共享同一格
{
  const store = new FakeStore();
  writeDraft('', '新对话的草稿', store);
  out.cases['new slot'] = { viaNull: readDraft(null, store), viaEmpty: readDraft('', store), size: store.data.size };
}

// 空白 → 删除键，而不是存空串
{
  const store = new FakeStore();
  writeDraft('s1', '有点内容', store);
  writeDraft('s1', '   ', store);
  const blankLastCall = store.calls[store.calls.length - 1][0];   // 在读取之前记，否则读到的是 get
  out.cases['blank removes'] = { size: store.data.size, value: readDraft('s1', store),
                                 lastCall: blankLastCall };
}

// 发送成功后清掉
{
  const store = new FakeStore();
  writeDraft('s1', '要发出去的问题', store);
  clearDraft('s1', store);
  out.cases['cleared'] = { size: store.data.size, value: readDraft('s1', store) };
}

// 长度上限
{
  const store = new FakeStore();
  writeDraft('s1', 'y'.repeat(MAX_DRAFT_CHARS + 500), store);
  out.cases['capped'] = { length: readDraft('s1', store).length, max: MAX_DRAFT_CHARS };
}

// 存的不是字符串（被别的脚本写坏）→ 当没有
{
  const store = new FakeStore();
  store.setItem(draftKey('s1'), 12345);
  out.cases['not a string'] = { value: readDraft('s1', store) };
}

// 存储整体不可用：读写清都不许抛
{
  const results = [];
  try { results.push(readDraft('s1', throwing)); writeDraft('s1', 'x', throwing); clearDraft('s1', throwing); out.throwing.threw = false; }
  catch (e) { out.throwing.threw = true; }
  out.throwing.read = results[0];
}

// 不传 store 且没有 localStorage：同样不许抛
{
  const before = typeof globalThis.localStorage;
  delete globalThis.localStorage;
  try { out.throwing.noStorage = { read: readDraft('s1'), threw: false }; writeDraft('s1', 'x'); clearDraft('s1'); }
  catch (e) { out.throwing.noStorage = { read: '', threw: true }; }
  if (before !== 'undefined') globalThis.localStorage = before;
}
process.stdout.write(JSON.stringify(out));
"""


class DraftBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-draft-')
        root = Path(cls._workspace.name)
        bundle = root / 'draft.mjs'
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

    def key(self, name: str) -> str:
        return self.results()['keys'][name]

    def case(self, name: str) -> dict:
        return self.results()['cases'][name]

    # ── 键 ───────────────────────────────────────────────────────────────

    def test_a_session_id_gets_its_own_key(self):
        self.assertEqual(self.key('session id'), 'datamind.chat.draft.sess_abc123')

    def test_a_missing_session_id_falls_into_the_new_slot(self):
        for name in ('empty', 'null', 'undefined'):
            with self.subTest(case=name):
                self.assertEqual(self.key(name), 'datamind.chat.draft.new')

    def test_the_key_is_sanitised_and_bounded(self):
        weird = self.key('weird chars')
        self.assertNotIn(' ', weird)
        self.assertNotIn('/', weird)
        self.assertNotIn('#', weird)
        self.assertNotIn('%', weird)
        self.assertNotIn('%', weird)
        self.assertNotIn('$', weird)
        # 200 个字符的 id 不能原样进键（键本身要有上界）
        self.assertLessEqual(len(self.key('very long')), len('datamind.chat.draft.') + 64)

    # ── 隔离与生命周期 ───────────────────────────────────────────────────

    def test_two_conversations_keep_their_own_drafts(self):
        case = self.case('isolated')
        self.assertEqual(case['s1'], '第一问没写完')
        self.assertEqual(case['s2'], '第二会话的草稿')
        self.assertEqual(case['size'], 2, '两个会话应当各占一个键')

    def test_new_conversations_share_one_slot(self):
        case = self.case('new slot')
        self.assertEqual(case['viaNull'], '新对话的草稿')
        self.assertEqual(case['viaEmpty'], '新对话的草稿')
        self.assertEqual(case['size'], 1)

    def test_a_blank_draft_removes_the_key_instead_of_storing_emptiness(self):
        case = self.case('blank removes')
        self.assertEqual(case['size'], 0, '全是空白应当删除键，而不是留一个空串')
        self.assertEqual(case['value'], '')
        self.assertEqual(case['lastCall'], 'remove')

    def test_sending_clears_the_draft(self):
        case = self.case('cleared')
        self.assertEqual(case['size'], 0)
        self.assertEqual(case['value'], '')

    def test_a_too_long_draft_is_capped(self):
        case = self.case('capped')
        self.assertEqual(case['length'], case['max'])
        self.assertGreater(case['max'], 0)

    # ── 坏数据与不可用存储 ───────────────────────────────────────────────

    def test_a_non_string_stored_value_reads_as_no_draft(self):
        self.assertEqual(self.case('not a string')['value'], '')

    def test_an_unavailable_store_never_throws(self):
        throwing = self.results()['throwing']
        self.assertFalse(throwing['threw'], '存储抛错时读取/写入/清除都不许把异常抛给界面')
        self.assertEqual(throwing['read'], '')
        self.assertFalse(throwing['noStorage']['threw'],
                         '环境中没有 localStorage 时同样不许抛')


if __name__ == '__main__':
    unittest.main()
