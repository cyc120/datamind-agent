"""「限定文件」的选择规则：**行为** + 与服务端 `document_selection` 的**跨语言镜像**。

三件此前没被守住的事：

1. 文件列表是**缓存读取**，刷新入口（`loadDocuments(force)` 的 `force`）写了却没有调用点
   ——刚复核通过的文件在本页永远选不到；
2. 刷新时只按 `document_id` 判断「还在不在」，**不看版本**：一次上传会让同一个 id 变成新
   版本，选择被悄悄换掉（用户以为在问 v1，提交的是 v2 的身份）；
3. `selectable()` 只检查 `parser_version` 非空，却写着「四元组必须齐全」——`doc_version`
   为 null、`sha256` 少一位这类行**可以勾选**，提交后被服务端 422
   `DOCUMENT_SELECTION_INVALID` 拒绝。

第 3 条用跨语言镜像钉住：**同一组探针同时喂给两侧**——前端 `selectionProblem()` 与服务端
`datamind/knowledge.py::document_selection()`——逐条断言结论相同。找不到 node/esbuild 时跳过。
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
MODULE = FRONTEND / 'src' / 'components' / 'chat' / 'documentSelection.ts'

HEX64 = 'a' * 64
HEX64_B = 'b' * 64

#: 探针：(document_id, doc_version, sha256, parser_version)。两侧读同一份，避免两套 fixture。
PROBES: dict[str, tuple] = {
    'valid': ('doc-1', 1, HEX64, 'p1'),
    'id with space': ('doc 1', 1, HEX64, 'p1'),
    'id leading dash': ('-doc', 1, HEX64, 'p1'),
    'id empty': ('', 1, HEX64, 'p1'),
    'id 65 chars': ('d' * 65, 1, HEX64, 'p1'),
    'id 64 chars': ('d' * 64, 1, HEX64, 'p1'),
    'version zero': ('doc-1', 0, HEX64, 'p1'),
    'version negative': ('doc-1', -1, HEX64, 'p1'),
    'version bool': ('doc-1', True, HEX64, 'p1'),
    'version string': ('doc-1', '1', HEX64, 'p1'),
    'version missing': ('doc-1', None, HEX64, 'p1'),
    'sha 63 hex': ('doc-1', 1, 'a' * 63, 'p1'),
    'sha uppercase': ('doc-1', 1, 'A' * 64, 'p1'),
    'sha non hex': ('doc-1', 1, 'z' * 64, 'p1'),
    'sha missing': ('doc-1', 1, None, 'p1'),
    'parser empty': ('doc-1', 1, HEX64, ''),
    'parser 65 chars': ('doc-1', 1, HEX64, 'p' * 65),
    'parser 64 chars': ('doc-1', 1, HEX64, 'p' * 64),
}

_DRIVER = r"""
import { selectionProblem, pruneSelection, selectionPruneNotice, identityOf } from %(module)s;

const HEX = 'a'.repeat(64);
const HEX_B = 'b'.repeat(64);
const doc = (over) => ({ document_id: 'doc-1', doc_version: 1, sha256: HEX, parser_version: 'p1', ...over });
const snap = (over) => ({ doc_version: 1, sha256: HEX, parser_version: 'p1', ...over });

const probes = %(probes)s;
const out = { probes: {}, cases: {}, notices: {}, identity: identityOf(doc({})) };
for (const [name, [id, version, sha, parser]] of Object.entries(probes)) {
  out.probes[name] =
    selectionProblem({ document_id: id, doc_version: version, sha256: sha, parser_version: parser });
}

const cases = {
  'unchanged': [['doc-1'], [doc({})], { 'doc-1': snap({}) }],
  'version bumped': [['doc-1'], [doc({ doc_version: 2 })], { 'doc-1': snap({}) }],
  'source hash changed': [['doc-1'], [doc({ sha256: HEX_B })], { 'doc-1': snap({}) }],
  'parser changed': [['doc-1'], [doc({ parser_version: 'p2' })], { 'doc-1': snap({}) }],
  'identity became incomplete': [['doc-1'], [doc({ doc_version: null })], { 'doc-1': snap({}) }],
  'vanished': [['doc-1'], [], { 'doc-1': snap({}) }],
  'vanished among several': [['doc-1', 'doc-2'], [doc({})],
    { 'doc-1': snap({}), 'doc-2': snap({}) }],
  'no snapshot keeps the selection': [['doc-1'], [doc({ doc_version: 9 })], {}],
  'nothing selected': [[], [doc({})], {}],
  'order is preserved': [['doc-2', 'doc-1'], [doc({}), doc({ document_id: 'doc-2' })],
    { 'doc-1': snap({}), 'doc-2': snap({}) }],
  'both reasons': [['doc-1', 'doc-2'], [doc({ doc_version: 2 })],
    { 'doc-1': snap({}), 'doc-2': snap({}) }],
};
for (const [name, [ids, docs, snapshot]] of Object.entries(cases)) {
  const result = pruneSelection(ids, docs, snapshot);
  out.cases[name] = result;
  out.notices[name] = selectionPruneNotice(result);
}
out.notices['null input'] = selectionPruneNotice(null);
process.stdout.write(JSON.stringify(out));
"""


class DocumentSelectionBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-doc-selection-')
        root = Path(cls._workspace.name)
        bundle = root / 'documentSelection.mjs'
        build = subprocess.run(
            [str(cls.esbuild), str(MODULE), '--format=esm', '--platform=neutral',
             '--log-level=error', f'--outfile={bundle}'],
            cwd=str(FRONTEND), capture_output=True, text=True)
        if build.returncode != 0:
            cls._error = build.stderr.strip() or 'esbuild failed'
            return
        driver = root / 'driver.mjs'
        driver.write_text(_DRIVER % {'module': json.dumps(str(bundle)),
                                     'probes': json.dumps(PROBES, ensure_ascii=False)},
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

    # ── 与服务端逐条镜像（本轮核心，缺陷 3）──────────────────────────────

    def test_the_identity_rule_mirrors_the_server_field_by_field(self):
        from datamind.knowledge import document_selection
        problems = self.results()['probes']
        mismatches = []
        for name, (doc_id, version, sha, parser) in PROBES.items():
            ref = {'document_id': doc_id, 'document_version': version,
                   'source_sha256': sha, 'parser_version': parser}
            try:
                document_selection([ref])
                server_accepts = True
            except ValueError:
                server_accepts = False
            client_accepts = problems[name] == ''
            if client_accepts != server_accepts:
                mismatches.append((name, client_accepts, server_accepts, problems[name]))
        self.assertEqual(
            mismatches, [],
            '本地「能不能选」与服务端「会不会收」不一致：'
            '客户端要么放行一份会被 422 拒的来源，要么拦下服务端本来接受的来源')

    def test_every_incomplete_identity_is_refused_with_a_reason(self):
        problems = self.results()['probes']
        for name in ('id with space', 'id leading dash', 'id empty', 'id 65 chars',
                     'version zero', 'version negative', 'version bool', 'version string',
                     'version missing', 'sha 63 hex', 'sha uppercase', 'sha non hex',
                     'sha missing', 'parser empty', 'parser 65 chars'):
            with self.subTest(probe=name):
                self.assertNotEqual(problems[name], '', f'{name} 在本地被放行了')
                self.assertIn('DOCUMENT_SELECTION_INVALID', problems[name],
                              '原因里要带上服务端的码，便于对照日志')

    def test_the_boundary_values_are_accepted_on_both_sides(self):
        problems = self.results()['probes']
        self.assertEqual(problems['valid'], '')
        self.assertEqual(problems['id 64 chars'], '')
        self.assertEqual(problems['parser 64 chars'], '')

    # ── 刷新时的选择处理（缺陷 1、2）─────────────────────────────────────

    def test_an_unchanged_selection_is_kept(self):
        self.assertEqual(self.case('unchanged'),
                         {'keep': ['doc-1'], 'vanished': [], 'changed': [], 'unusable': []})

    def test_a_new_version_is_dropped_from_the_selection(self):
        for name in ('version bumped', 'source hash changed', 'parser changed'):
            with self.subTest(case=name):
                result = self.case(name)
                self.assertEqual(result['keep'], [], f'{name} 之后仍然沿用旧选择')
                self.assertEqual(result['changed'], ['doc-1'])

    def test_an_identity_that_became_incomplete_is_reported_as_unusable(self):
        result = self.case('identity became incomplete')
        self.assertEqual(result['keep'], [])
        self.assertEqual(result['unusable'], ['doc-1'])
        self.assertEqual(result['changed'], [],
                         '缺字段与「换了版本」要说成两件事：前者连是哪一版都说不清')

    def test_a_vanished_document_is_dropped(self):
        self.assertEqual(self.case('vanished')['vanished'], ['doc-1'])
        both = self.case('vanished among several')
        self.assertEqual(both['keep'], ['doc-1'])
        self.assertEqual(both['vanished'], ['doc-2'])

    def test_unknown_is_not_treated_as_changed(self):
        # 没有快照时无从判断：保留选择，由服务端在提交时最终裁决。
        self.assertEqual(self.case('no snapshot keeps the selection')['keep'], ['doc-1'])

    def test_the_order_of_the_kept_selection_is_stable(self):
        self.assertEqual(self.case('order is preserved')['keep'], ['doc-2', 'doc-1'])

    def test_an_empty_selection_stays_empty(self):
        self.assertEqual(self.case('nothing selected'),
                         {'keep': [], 'vanished': [], 'changed': [], 'unusable': []})

    # ── 措辞 ─────────────────────────────────────────────────────────────

    def test_the_notice_says_what_was_cancelled_and_why(self):
        changed = self.results()['notices']['version bumped']
        self.assertIn('换了版本', changed)
        self.assertIn('已自动取消', changed)
        self.assertIn('1', changed, '必须说出有几个文件被取消')
        self.assertIn('消失', self.results()['notices']['vanished among several'])
        self.assertIn('缺少完整身份', self.results()['notices']['identity became incomplete'])

    def test_no_change_produces_no_notice(self):
        for name in ('unchanged', 'nothing selected', 'no snapshot keeps the selection'):
            with self.subTest(case=name):
                self.assertIsNone(self.results()['notices'][name],
                                  '什么都没变却给出一句提示：这是噪音，不是诚实')
        self.assertIsNone(self.results()['notices']['null input'])

    def test_a_version_change_and_a_vanished_file_are_both_reported(self):
        result = self.case('both reasons')
        self.assertEqual(result['changed'], ['doc-1'])
        self.assertEqual(result['vanished'], ['doc-2'])
        notice = self.results()['notices']['both reasons']
        self.assertIn('换了版本', notice)
        self.assertIn('消失', notice)

    def test_the_identity_helper_normalises_missing_values(self):
        self.assertEqual(self.results()['identity'],
                         {'doc_version': 1, 'sha256': HEX64, 'parser_version': 'p1'})


if __name__ == '__main__':
    unittest.main()
