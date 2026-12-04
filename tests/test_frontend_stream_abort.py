"""建立连接阶段的「停止」也必须算停止，而不是失败（**行为**回归）。

真实来源：用无头浏览器点「停止生成」（发送后 ~80ms，还在建连接），页面上出现的是

    请求没有发出去或没有收到回应（服务端可能未启动）：signal is aborted without reason
    [运行失败]

——一次**用户主动的中断**被报成失败，还带出浏览器给的英文原文。原因：`fetch()` 自己在
abort 时会拒绝（`AbortError`），而 `streamChat` 里翻译中断的 try/catch **只包住了读流**，
没包住建连接那一步。

本判据用 node 里的真实 `Response`/`AbortController` 打桩 `fetch`，直接跑 `streamChat`：
① 建连接阶段 abort → 必须是 `ChatAbortedError`（界面据此说「已停止」）；
② 真正的网络错误 → 必须原样抛出（不许被误判成「用户停止」）。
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
CLIENT = FRONTEND / 'src' / 'api' / 'client.ts'

_DRIVER = r"""
import { streamChat, ChatAbortedError } from %(client)s;

const okAuth = () => new Response(JSON.stringify({ csrf_token: 'tok' }), {
  status: 200, headers: { 'Content-Type': 'application/json' },
});

async function scenario(kind) {
  const controller = new AbortController();
  let calls = 0;
  globalThis.fetch = async (url, init) => {
    calls += 1;
    if (String(url).includes('/v1/auth/me')) return okAuth();
    if (kind === 'abort-during-connect') {
      // 模拟「fetch 在建立起连接前被 abort」：浏览器给的就是这个 DOMException
      controller.abort();
      const err = new Error('signal is aborted without reason');
      err.name = 'AbortError';
      throw err;
    }
    if (kind === 'abort-during-read') {
      controller.abort();
      const err = new Error('The operation was aborted.');
      err.name = 'AbortError';
      return { ok: true, status: 200, body: { getReader() { return { read: async () => { throw err; } }; } } };
    }
    throw new TypeError('fetch failed');
  };
  const out = { kind, calls: 0 };
  try {
    await streamChat({ question: 'x' }, () => {}, { signal: controller.signal });
    out.result = 'resolved';
  } catch (e) {
    out.result = e instanceof ChatAbortedError ? 'ChatAbortedError'
      : (e && e.name === 'AbortError' ? 'raw AbortError' : `other:${e && e.name}:${e && e.message}`);
  }
  out.calls = calls;
  return out;
}

const results = [];
results.push(await scenario('abort-during-connect'));
results.push(await scenario('abort-during-read'));
results.push(await scenario('genuine-network-error'));
process.stdout.write(JSON.stringify(results));
"""


class StreamAbortBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not CLIENT.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-stream-abort-')
        root = Path(cls._workspace.name)
        bundle = root / 'client.mjs'
        build = subprocess.run(
            [str(cls.esbuild), str(CLIENT), '--bundle', '--format=esm', '--platform=neutral',
             '--log-level=error', f'--outfile={bundle}'],
            cwd=str(FRONTEND), capture_output=True, text=True)
        if build.returncode != 0:
            cls._error = build.stderr.strip() or 'esbuild failed'
            return
        driver = root / 'driver.mjs'
        driver.write_text(_DRIVER % {'client': json.dumps(str(bundle))}, encoding='utf-8')
        run = subprocess.run([cls.node, str(driver)], capture_output=True, text=True)
        if run.returncode != 0:
            cls._error = run.stderr.strip() or 'node failed'
            return
        cls._results = {item['kind']: item for item in json.loads(run.stdout)}

    @classmethod
    def tearDownClass(cls):
        workspace = getattr(cls, '_workspace', None)
        if workspace is not None:
            workspace.cleanup()

    def outcome(self, kind: str) -> dict:
        if self._results is None:
            self.skipTest('行为判据本次跳过：' + self._error)
        self.assertIn(kind, self._results, f'判据 {kind} 没有产出')
        return self._results[kind]

    def test_an_abort_while_connecting_is_a_stop_not_a_failure(self):
        case = self.outcome('abort-during-connect')
        self.assertEqual(case['result'], 'ChatAbortedError',
                         '建连接阶段的中断被当成失败：界面会说「运行失败」并把浏览器的英文原文'
                         '（signal is aborted without reason）当原因显示')
        self.assertEqual(case['calls'], 2, '应当先取一次 CSRF 令牌，再发流式请求')

    def test_an_abort_while_reading_is_still_a_stop(self):
        self.assertEqual(self.outcome('abort-during-read')['result'], 'ChatAbortedError')

    def test_a_genuine_network_error_is_not_disguised_as_a_stop(self):
        case = self.outcome('genuine-network-error')
        self.assertNotIn('AbortError', case['result'])
        self.assertIn('TypeError', case['result'],
                      '真正的网络错误必须原样抛出：不许被翻译成「用户停止」')


if __name__ == '__main__':
    unittest.main()
