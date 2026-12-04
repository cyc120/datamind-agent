"""证据链接必须钉在**登记时的那一版**上（交叉语言镜像）。

两处界面都在展示「这条记录所依据的原文」，而两处都把版本丢了：

* 来源权威规则的「依据」链接（`useAuthority.basisHref` → `basisPageHref`）：规则的 `basis`
  是 `(document_id, document_version, source_sha256, page_no)` 四元组，链接却指向该文档的
  **当前头**——文档一改版，复核/审批人点开看到的是另一版内容，却以为那就是依据原文；
* 字段复核的「定位原页」浮层（`LocatorOverlay` → `pageImageUrl`）：同理，页面图按当前头取。

服务端两个端点都支持 `expected_version` + `expected_sha256`（`api.py::_expected_document`：
两者必须同时给，且与当前头不一致时返回 409），所以正确做法是**钉住**而不是省略。

这里用 esbuild + node **真执行**这两个模块（vue 用桩替代，只调用纯函数），并把客户端产出的
query 参数名与**服务端路由真正声明的** query 参数名对照。找不到 node/esbuild 时跳过。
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
USE_AUTHORITY = FRONTEND / 'src' / 'components' / 'authority' / 'useAuthority.ts'

HEX64 = 'a' * 64

_VUE_STUB = """
export const ref = (value) => ({ value })
export const computed = (fn) => ({ value: typeof fn === 'function' ? undefined : fn })
"""

_DRIVER = r"""
import { basisHref, basisPageHref, selectionFromDraft, pageImageUrl } from %(bundle)s;

const hex = 'a'.repeat(64);
const out = { cases: {}, draft: {} };

out.cases['pinned basis'] = basisHref({
  document_id: 'doc-1', document_version: 2, source_sha256: hex, page_no: 3,
});
out.cases['basis without version'] = basisHref({
  document_id: 'doc-1', source_sha256: hex, page_no: 3,
});
out.cases['basis without sha'] = basisHref({
  document_id: 'doc-1', document_version: 2, page_no: 3,
});
out.cases['basis with page 0'] = basisHref({
  document_id: 'doc-1', document_version: 2, source_sha256: hex, page_no: 0,
});
out.cases['basis page as string'] = basisHref({
  document_id: 'doc-1', document_version: 2, source_sha256: hex, page_no: '3',
});
out.cases['no document id'] = basisHref({ document_version: 2, source_sha256: hex, page_no: 3 });
out.cases['page href pinned'] = basisPageHref('doc/1', '4',
  { version: 5, sha256: hex });
out.cases['page href unpinned'] = basisPageHref('doc-1', 4, {});
out.cases['page href empty selection'] = basisPageHref('doc-1', 4, { version: null, sha256: null });
out.cases['page image pinned'] = pageImageUrl('doc-1', 7, { version: 2, sha256: hex });
out.cases['page image unpinned'] = pageImageUrl('doc-1', 7);
out.cases['page image version only'] = pageImageUrl('doc-1', 7, { version: 2, sha256: null });
out.cases['page image sha only'] = pageImageUrl('doc-1', 7, { version: null, sha256: hex });

for (const [name, draft] of Object.entries({
  'valid': { document_version: '2', source_sha256: hex },
  'version float': { document_version: '2.5', source_sha256: hex },
  'version zero': { document_version: '0', source_sha256: hex },
  'version empty': { document_version: '', source_sha256: hex },
  'sha uppercase': { document_version: '2', source_sha256: hex.toUpperCase() },
  'sha short': { document_version: '2', source_sha256: 'abc' },
  'sha padded': { document_version: '2', source_sha256: '  ' + hex + '  ' },
  'both missing': {},
})) {
  out.draft[name] = selectionFromDraft(draft);
}
process.stdout.write(JSON.stringify(out));
"""


def _route_query_params(path: str) -> set[str]:
    from datamind.api import app
    route = next(r for r in app.routes if getattr(r, 'path', '') == path)
    return {param.name for param in route.dependant.query_params}


def _query_params(url: str) -> set[str]:
    from urllib.parse import parse_qs, urlsplit
    return set(parse_qs(urlsplit(url).query))


class EvidenceLinkBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not USE_AUTHORITY.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-evidence-links-')
        root = Path(cls._workspace.name)
        (root / 'vue-stub.mjs').write_text(_VUE_STUB, encoding='utf-8')
        entry = root / 'entry.ts'
        entry.write_text(
            f"export * from {json.dumps(str(USE_AUTHORITY))}\n"
            f"export {{ pageImageUrl }} from "
            f"{json.dumps(str(FRONTEND / 'src' / 'api' / 'client.ts'))}\n",
            encoding='utf-8')
        bundle = root / 'bundle.mjs'
        build = subprocess.run(
            [str(cls.esbuild), str(entry), '--bundle', '--format=esm', '--platform=neutral',
             f'--alias:vue={root / "vue-stub.mjs"}', '--log-level=error',
             f'--outfile={bundle}'],
            cwd=str(FRONTEND), capture_output=True, text=True)
        if build.returncode != 0:
            cls._error = build.stderr.strip() or 'esbuild failed'
            return
        driver = root / 'driver.mjs'
        driver.write_text(_DRIVER % {'bundle': json.dumps(str(bundle))}, encoding='utf-8')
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

    def case(self, name: str) -> str:
        self.assertIn(name, self.results()['cases'], f'判据 {name} 没有产出')
        return self.results()['cases'][name]

    # ── 钉版本 ───────────────────────────────────────────────────────────

    def test_a_basis_link_carries_the_registered_identity(self):
        url = self.case('pinned basis')
        self.assertTrue(url.startswith('/v1/documents/doc-1/file?'), url)
        self.assertIn('expected_version=2', url)
        self.assertIn(f'expected_sha256={HEX64}', url)
        self.assertTrue(url.endswith('#page=3'), '页码锚点必须保留')

    def test_the_link_still_works_without_an_identity(self):
        # 缺版本或哈希时**不钉**（服务端要求两者同时给，只给一个会 422），
        # 但仍要给出可点的相对链接——不因为钉不上就干脆不给依据入口。
        for name in ('basis without version', 'basis without sha'):
            with self.subTest(case=name):
                url = self.case(name)
                self.assertTrue(url.startswith('/v1/documents/doc-1/file#page=3'), url)
                self.assertNotIn('expected_', url)

    def test_the_document_id_is_escaped_and_the_page_is_required(self):
        self.assertIn('/v1/documents/doc%2F1/file?', self.case('page href pinned'))
        self.assertEqual(self.case('basis with page 0'), '')
        self.assertEqual(self.case('no document id'), '')
        # 页码是字符串 '3' 也要接受（表单字段本来就是字符串）。
        self.assertTrue(self.case('basis page as string').endswith('#page=3'))

    def test_the_page_image_is_pinned_with_the_same_params(self):
        pinned = self.case('page image pinned')
        self.assertIn('expected_version=2', pinned)
        self.assertIn(f'expected_sha256={HEX64}', pinned)
        unpinned = self.case('page image unpinned')
        self.assertNotIn('expected_', unpinned)
        self.assertIn('/pages/7', unpinned)

    def test_a_one_sided_identity_is_never_sent(self):
        # 服务端对「只给一个 expected_*」直接 422（`_expected_document`），
        # 所以单边身份必须**一个参数都不带**，而不是拼出一个必然被拒的地址。
        for name in ('basis without version', 'basis without sha',
                     'page image version only', 'page image sha only'):
            with self.subTest(case=name):
                self.assertNotIn('expected_', self.case(name), name)

    # ── 交叉语言：参数名必须就是服务端声明的那两个 ──────────────────────

    def test_the_client_emits_exactly_the_params_the_server_declares(self):
        for path in ('/v1/documents/{document_id}/file',
                     '/v1/documents/{document_id}/pages/{page_no}'):
            declared = _route_query_params(path)
            self.assertEqual(declared, {'expected_version', 'expected_sha256'},
                             f'{path} 的 query 参数与预期不符，镜像需要同步')
        for name in ('pinned basis', 'page href pinned', 'page image pinned'):
            with self.subTest(case=name):
                self.assertLessEqual(_query_params(self.case(name)), 
                                     {'expected_version', 'expected_sha256'},
                                     '客户端拼出了服务端不认识的 query 参数')

    # ── 草稿里的字符串 → 可钉的版本/哈希 ────────────────────────────────

    def test_a_valid_draft_identity_is_pinned(self):
        self.assertEqual(self.results()['draft']['valid'],
                         {'version': 2, 'sha256': HEX64})

    def test_an_invalid_draft_identity_is_not_guessed(self):
        draft = self.results()['draft']
        for name in ('version float', 'version zero', 'version empty'):
            with self.subTest(case=name):
                self.assertIsNone(draft[name]['version'], f'{name} 的版本被当成有效值')
        for name in ('sha uppercase', 'sha short'):
            with self.subTest(case=name):
                self.assertIsNone(draft[name]['sha256'], f'{name} 的哈希被当成有效值')
        self.assertIsNone(draft['both missing']['version'])
        self.assertIsNone(draft['both missing']['sha256'])
        # 两端空白要去掉：复制粘贴出来的 sha 不能因为空格就钉不上。
        self.assertEqual(draft['sha padded']['sha256'], HEX64)

    def test_a_pinned_link_falls_back_when_the_draft_has_no_identity(self):
        from urllib.parse import urlsplit
        url = self.case('page href unpinned')
        self.assertEqual(urlsplit(url).query, '')
        self.assertEqual(self.case('page href empty selection'), url)


if __name__ == '__main__':
    unittest.main()
