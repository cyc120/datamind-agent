"""顶栏服务状态灯：**行为**（提示语）+ 接线（可点的重新检测）。

此前的真实缺口：问答页顶栏那颗状态灯是个**死状态**——页面打开时后端没起来，就只能一直看到
「服务离线」，除了刷新整页没有别的办法；`useModelAccess` 早就导出了 `refresh()`，但问数页
从没调过它（同样的「写了能力、忘了入口」）。

三条纪律：

* 点它 = **重新检测**，并如实进入「检测中」（否则点完状态灯纹丝不动，用户以为按钮没生效）；
* 提示语只谈**服务**（`/health`）——密钥是否配了、模型是否能应答是另外两个事实，不在这里冒充；
* 状态未知时不猜「在线/离线」。

用 esbuild + node 真执行 `useModelAccess.ts`（vue 用桩替代，只调用纯函数）。找不到 node/esbuild 时跳过。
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
COMPOSABLE = FRONTEND / 'src' / 'composables' / 'useModelAccess.ts'

_VUE_STUB = """
export const ref = (value) => ({ value })
export const computed = (fn) => ({ value: typeof fn === 'function' ? undefined : fn })
"""

_DRIVER = r"""
import { serviceHint } from %(bundle)s;
// 用稳定的名字做键：JS 里 null 与 undefined 的 String() 都是 'null'/'undefined'，
// 与 Python 的 str(None) = 'None' 对不上（第一版就踩了这个坑）。
const out = {
  ok: serviceHint('ok'),
  down: serviceHint('down'),
  checking: serviceHint('checking'),
  missing: serviceHint(null),
  undefined: serviceHint(undefined),
  weird: serviceHint('weird'),
};
process.stdout.write(JSON.stringify(out));
"""


class ServiceHintBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not COMPOSABLE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-service-hint-')
        root = Path(cls._workspace.name)
        (root / 'vue-stub.mjs').write_text(_VUE_STUB, encoding='utf-8')
        bundle = root / 'useModelAccess.mjs'
        build = subprocess.run(
            [str(cls.esbuild), str(COMPOSABLE), '--bundle', '--format=esm',
             '--platform=neutral', f'--alias:vue={root / "vue-stub.mjs"}',
             '--log-level=error', f'--outfile={bundle}'],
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

    def hint(self, state: str) -> str:
        if self._results is None:
            self.skipTest('行为判据本次跳过：' + self._error)
        self.assertIn(state, self._results, f'判据 {state} 没有产出')
        return self._results[state]

    def test_the_clickable_states_say_they_are_clickable(self):
        # 检测中那颗按钮是 disabled 的（避免连点出一串请求），所以它不该说「点击」。
        for state in ('ok', 'down', 'missing', 'undefined', 'weird'):
            with self.subTest(state=state):
                self.assertIn('点击', self.hint(state),
                              f'{state} 的提示没说可以点（那就还是死状态）')

    def test_offline_says_no_page_reload_is_needed(self):
        self.assertIn('离线', self.hint('down'))
        self.assertIn('不必刷新整页', self.hint('down'))

    def test_checking_is_reported_as_in_progress(self):
        # 提示语说的是「正在检测服务…」；判据钉的是「它如实表达了正在进行」，不是某个具体用词。
        self.assertIn('检测', self.hint('checking'))
        self.assertNotIn('点击', self.hint('checking'),
                         '检测中那颗按钮是 disabled 的，提示不该让人去点')

    def test_the_hint_only_talks_about_the_service(self):
        # 密钥是否配了、模型是否能应答是另外两个事实：这里一个字都不许提。
        for state in ('ok', 'down', 'checking', 'missing', 'undefined', 'weird'):
            with self.subTest(state=state):
                text = self.hint(state)
                for forbidden in ('密钥', '模型可用', '已就绪', '可以提问'):
                    self.assertNotIn(forbidden, text)

    def test_an_unknown_state_does_not_claim_online_or_offline(self):
        for state in ('missing', 'undefined', 'weird'):
            with self.subTest(state=state):
                text = self.hint(state)
                self.assertIn('未知', text)
                self.assertNotIn('在线', text)
                self.assertNotIn('离线', text)


if __name__ == '__main__':
    unittest.main()
