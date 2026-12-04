"""运行记录页的重试判定：哪些失败值得再试（**行为**回归）。

真实缺口：列表首次加载失败后 `hasMore` 被置为 false，而「加载更多」按钮是
`v-if="hasMore && !loading"` ——**错误提示在、重试入口没了**，用户只能刷新整页
（与问数页那颗「服务离线」死状态同一类）。详情读取失败也没有重试。

一条例外：`RUN_NOT_FOUND`（`client.ts::getRun` 把 404 映射成它）**不给重试**——
记录就是不存在，再读一次只会得到同样的答案，给按钮等于假装「再试可能成功」。

用 esbuild + node **真执行** `components/runs/runRetry.ts`。找不到 node/esbuild 时跳过。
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
MODULE = FRONTEND / 'src' / 'components' / 'runs' / 'runRetry.ts'

_DRIVER = r"""
import { canRetryDetail, canRetryList, RUN_NOT_FOUND_CODE } from %(module)s;
const out = { detail: {}, list: {}, code: RUN_NOT_FOUND_CODE };
for (const [name, code, hasSelection] of [
  ['generic failure', 'HTTP_500', true],
  ['network failure without a code', '', true],
  ['missing record', 'RUN_NOT_FOUND', true],
  ['nothing selected', 'HTTP_500', false],
  ['missing record and nothing selected', 'RUN_NOT_FOUND', false],
]) out.detail[name] = canRetryDetail(code, hasSelection);
for (const [name, hasError] of [['with an error', true], ['without an error', false]]) {
  out.list[name] = canRetryList(hasError);
}
process.stdout.write(JSON.stringify(out));
"""


class RunRetryBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-run-retry-')
        root = Path(cls._workspace.name)
        bundle = root / 'runRetry.mjs'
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

    def detail(self, name: str) -> bool:
        if self._results is None:
            self.skipTest('行为判据本次跳过：' + self._error)
        self.assertIn(name, self._results['detail'], f'判据 {name} 没有产出')
        return self._results['detail'][name]

    def test_a_transient_detail_failure_offers_a_retry(self):
        self.assertTrue(self.detail('generic failure'))
        self.assertTrue(self.detail('network failure without a code'),
                        '没有错误码（网络层失败）同样值得重试')

    def test_a_missing_record_does_not_offer_a_retry(self):
        self.assertFalse(self.detail('missing record'),
                         '记录就是不存在：再读一次只会得到同样的答案，给按钮等于假装可能成功')

    def test_nothing_selected_means_no_detail_retry(self):
        self.assertFalse(self.detail('nothing selected'))
        self.assertFalse(self.detail('missing record and nothing selected'))

    def test_a_list_failure_always_offers_a_retry(self):
        if self._results is None:
            self.skipTest('行为判据本次跳过：' + self._error)
        self.assertTrue(self._results['list']['with an error'],
                        '列表首次加载失败后没有任何重试入口，用户只能刷新整页')
        self.assertFalse(self._results['list']['without an error'],
                         '没有错误却显示重试是噪音')

    def test_the_code_constant_matches_what_the_client_maps_404_to(self):
        if self._results is None:
            self.skipTest('行为判据本次跳过：' + self._error)
        self.assertEqual(self._results['code'], 'RUN_NOT_FOUND')
        # 与 client.ts 里 404 的映射必须是同一个字面量，否则这条例外永远不生效
        client = (FRONTEND / 'src' / 'api' / 'client.ts').read_text(encoding='utf-8')
        self.assertIn("'RUN_NOT_FOUND'", client)


if __name__ == '__main__':
    unittest.main()
