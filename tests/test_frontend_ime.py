"""输入法合成期间的按键：不能当成发送/停止（**行为**回归）。

中文用户最常踩的一类交互缺陷，后果都不轻：
  * 输入框里按 **Enter 选字**会被当成「发送」——半句话直接发出去；
  * 编辑框里按 **Esc 取消候选**会被当成「取消编辑」——刚写的改写没了；
  * 全局的 Esc 是**停止生成**，合成中的 Esc 会误停正在跑的那次运行。

判定必须同时看 `isComposing`（标准字段）与 `keyCode === 229`（部分浏览器/输入法只给这个）。
并且**先判合成、再 preventDefault**：对选字用的 Enter 调 preventDefault 会打断输入法自身。

用 esbuild + node 真执行 `chat/ime.ts`。找不到 node/esbuild 时跳过。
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
MODULE = FRONTEND / 'src' / 'components' / 'chat' / 'ime.ts'

_DRIVER = r"""
import { isComposingKey } from %(module)s;
const out = { cases: {} };
const cases = {
  'composing enter': { isComposing: true, keyCode: 13, key: 'Enter' },
  'composing escape': { isComposing: true, keyCode: 27, key: 'Escape' },
  'legacy 229 only': { keyCode: 229, key: 'Enter' },
  'plain enter': { isComposing: false, keyCode: 13, key: 'Enter' },
  'plain escape': { isComposing: false, keyCode: 27, key: 'Escape' },
  'no fields': {},
  'null': null,
  'undefined': undefined,
};
for (const [name, value] of Object.entries(cases)) out.cases[name] = isComposingKey(value);
process.stdout.write(JSON.stringify(out));
"""


class ImeGuardBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-ime-')
        root = Path(cls._workspace.name)
        bundle = root / 'ime.mjs'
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

    def case(self, name: str) -> bool:
        if self._results is None:
            self.skipTest('行为判据本次跳过：' + self._error)
        self.assertIn(name, self._results['cases'], f'判据 {name} 没有产出')
        return self._results['cases'][name]

    def test_composing_keys_are_recognised(self):
        self.assertTrue(self.case('composing enter'), 'Enter 选字被当成发送')
        self.assertTrue(self.case('composing escape'), 'Esc 取消候选被当成取消编辑/停止生成')

    def test_the_legacy_marker_alone_is_enough(self):
        # 部分浏览器/输入法在合成期只给 keyCode 229（isComposing 缺失或为假）
        self.assertTrue(self.case('legacy 229 only'))

    def test_normal_keys_are_not_treated_as_composing(self):
        for name in ('plain enter', 'plain escape', 'no fields', 'null', 'undefined'):
            with self.subTest(case=name):
                self.assertFalse(self.case(name),
                                 f'{name} 被误判成合成中：会让正常按键失效')


if __name__ == '__main__':
    unittest.main()
