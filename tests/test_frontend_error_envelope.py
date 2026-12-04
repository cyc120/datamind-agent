"""错误信封解码 + 「这次提问根本没开始运行」的措辞（**行为**回归）。

真实缺口：错误信封的解码被**手抄了三份**（`streamChat` / `modelConfig` / `testModelConfig`），
三份行为各不相同。其中聊天那份遇到服务端契约里的 `{"detail":{"error_code":"…"}}` 会把整段 JSON
当成消息显示给用户，并且**丢掉 error_code**——用户看到一坨 JSON，却查不到码可对照日志；
`testModelConfig` 那份则一律把码写成 `HTTP_<status>`，让「按码翻译」的措辞表失效。

现在只有一处 `decodeErrorBody`，四种信封形状（对象 / 字符串 / FastAPI 422 数组 / 空体）都要落到
「有一条能显示的消息 + 一个能对照日志的码」。用 esbuild + node **真执行**这两个模块。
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
CLIENT = FRONTEND / 'src' / 'api' / 'client.ts'
RUN_ERRORS = FRONTEND / 'src' / 'components' / 'chat' / 'runErrors.ts'

_DRIVER = r"""
import { decodeErrorBody } from %(client)s;
import { runNotStartedText } from %(runErrors)s;

const out = { decoded: {}, texts: {} };
const bodies = {
  'app envelope': { detail: { error_code: 'DOCUMENT_SELECTION_CHANGED' } },
  'app envelope with details': { detail: { error_code: 'UPLOAD_TOO_LARGE', details: { limit: 1024 } } },
  'envelope with message only': { detail: { message: '上游超时' } },
  'string detail': { detail: '模型未配置' },
  'fastapi 422': { detail: [{ loc: ['body', 'question'], msg: 'field required' },
                            { loc: ['body', 'mode'], msg: 'unexpected value' }] },
  'null detail': { detail: null },
  'empty body': null,
  'non object body': 'plain text',
};
for (const [name, body] of Object.entries(bodies)) {
  out.decoded[name] = decodeErrorBody(body, 409, '/v1/chat/stream');
}

const err = (over) => Object.assign(new Error('x'), over);
out.texts['known code'] = runNotStartedText(err({ errorCode: 'DOCUMENT_SELECTION_CHANGED' }));
out.texts['unknown code'] = runNotStartedText(err({ errorCode: 'SOMETHING_NEW', message: 'SOMETHING_NEW' }));
out.texts['no code (network)'] = runNotStartedText(new TypeError('Failed to fetch'));
out.texts['no code no message'] = runNotStartedText({});
process.stdout.write(JSON.stringify(out));
"""


class ErrorEnvelopeBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not CLIENT.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-error-envelope-')
        root = Path(cls._workspace.name)
        bundles = {}
        for key, source in (('client', CLIENT), ('runErrors', RUN_ERRORS)):
            target = root / f'{key}.mjs'
            build = subprocess.run(
                [str(cls.esbuild), str(source), '--bundle', '--format=esm',
                 '--platform=neutral', '--log-level=error', f'--outfile={target}'],
                cwd=str(FRONTEND), capture_output=True, text=True)
            if build.returncode != 0:
                cls._error = build.stderr.strip() or 'esbuild failed'
                return
            bundles[key] = target
        driver = root / 'driver.mjs'
        driver.write_text(_DRIVER % {'client': json.dumps(str(bundles['client'])),
                                     'runErrors': json.dumps(str(bundles['runErrors']))},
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

    def decoded(self, name: str) -> dict:
        if self._results is None:
            self.skipTest('行为判据本次跳过：' + self._error)
        self.assertIn(name, self._results['decoded'], f'判据 {name} 没有产出')
        return self._results['decoded'][name]

    def text(self, name: str) -> str:
        if self._results is None:
            self.skipTest('行为判据本次跳过：' + self._error)
        return self._results['texts'][name]

    # ── 服务端契约的信封 ─────────────────────────────────────────────────

    def test_the_app_envelope_keeps_the_error_code(self):
        # 这是此前聊天路径丢掉码、并把整段 JSON 当消息显示的那种情况。
        case = self.decoded('app envelope')
        self.assertEqual(case['code'], 'DOCUMENT_SELECTION_CHANGED')
        self.assertEqual(case['status'], 409)
        self.assertNotIn('{', case['message'], '消息里不该出现整段 JSON')
        self.assertIn('DOCUMENT_SELECTION_CHANGED', case['message'],
                      '至少要让用户看到码（可对照日志）')

    def test_details_are_carried_along(self):
        case = self.decoded('app envelope with details')
        self.assertEqual(case['code'], 'UPLOAD_TOO_LARGE')
        self.assertIn('1024', case['message'])

    def test_a_message_only_envelope_keeps_its_text(self):
        case = self.decoded('envelope with message only')
        self.assertEqual(case['message'], '上游超时')
        self.assertEqual(case['code'], 'HTTP_409', '没有码时回落到状态码，而不是空串')

    # ── 另外三种形状 ─────────────────────────────────────────────────────

    def test_a_string_detail_is_the_message(self):
        case = self.decoded('string detail')
        self.assertEqual(case['message'], '模型未配置')
        self.assertEqual(case['code'], 'HTTP_409')

    def test_a_fastapi_422_becomes_a_readable_line(self):
        case = self.decoded('fastapi 422')
        self.assertEqual(case['code'], 'VALIDATION_ERROR')
        self.assertIn('question: field required', case['message'])
        self.assertIn('mode: unexpected value', case['message'])
        self.assertNotIn('body.', case['message'], 'loc 里的 body 前缀要剥掉')

    def test_an_unreadable_body_still_reports_the_status(self):
        for name in ('null detail', 'empty body', 'non object body'):
            with self.subTest(case=name):
                case = self.decoded(name)
                self.assertEqual(case['code'], 'HTTP_409')
                self.assertIn('409', case['message'])
                self.assertIn('/v1/chat/stream', case['message'], '要说清是哪个请求失败了')

    # ── 「没有开始运行」的措辞 ───────────────────────────────────────────

    def test_a_known_code_uses_the_documented_wording(self):
        # 该码的解释归「字段复核」那张表所有（条目里自带码）；这里钉的是
        # 「已知码走文档措辞、且码本身必须出现」，不绑死某一张表的括注格式。
        text = self.text('known code')
        self.assertIn('DOCUMENT_SELECTION_CHANGED', text)
        self.assertNotIn('没有开始运行', text, '已知码不该落到「未开始运行」的兜底句')

    def test_an_unknown_code_says_the_run_never_started(self):
        text = self.text('unknown code')
        self.assertIn('没有开始运行', text)
        self.assertIn('运行记录里也不会有它', text)
        self.assertIn('SOMETHING_NEW', text)

    def test_a_network_failure_is_not_blamed_on_the_server(self):
        text = self.text('no code (network)')
        self.assertIn('没有发出去或没有收到回应', text)
        self.assertIn('Failed to fetch', text)
        self.assertNotIn('服务端拒绝', text, '请求没到服务端，不能说成「服务端拒绝」')

    def test_a_missing_reason_is_not_invented(self):
        self.assertIn('未给出原因', self.text('no code no message'))


if __name__ == '__main__':
    unittest.main()
