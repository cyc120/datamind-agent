"""快捷键提示按平台说话（**行为**回归）。

`Ctrl/⌘+K` 的处理器**两个修饰键都收**，但提示一直写死成「Ctrl K」——macOS 用户看到的是一个
不该按的键。大众应用在这点上都按平台显示。

关键纪律：**判不出来就当非 Mac**（默认 Ctrl K）。宁可让 Mac 用户多看到一个 Ctrl（他按 ⌘ 照样
生效），也不要在 Windows 上显示一个根本按不出来的 ⌘。

用 esbuild + node 真执行 `chat/shortcut.ts`。找不到 node/esbuild 时跳过。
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
MODULE = FRONTEND / 'src' / 'components' / 'chat' / 'shortcut.ts'

_DRIVER = r"""
import { isMacLike, newChatShortcutLabel, editSubmitShortcutLabel,
         NEW_CHAT_SHORTCUT_MAC, NEW_CHAT_SHORTCUT_OTHER } from %(module)s;
const out = { mac: {}, labels: {}, edits: {}, consts: [NEW_CHAT_SHORTCUT_MAC, NEW_CHAT_SHORTCUT_OTHER] };
for (const [name, value] of Object.entries({
  'userAgentData macOS': 'macOS', 'platform MacIntel': 'MacIntel', 'iPhone': 'iPhone', 'iPad': 'iPad',
  'darwin': 'darwin', 'ua macintosh': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)',
  'windows': 'Win32', 'linux': 'Linux x86_64', 'android': 'Android', 'empty': '',
  'null': null, 'undefined': undefined, 'random': 'SomePlatform',
})) out.mac[name] = isMacLike(value);
for (const [name, value] of Object.entries({
  'macOS': 'macOS', 'Win32': 'Win32', 'empty': '', 'null': null,
})) {
  out.labels[name] = newChatShortcutLabel(value);
  out.edits[name] = editSubmitShortcutLabel(value);
}
process.stdout.write(JSON.stringify(out));
"""


class ShortcutLabelBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-shortcut-')
        root = Path(cls._workspace.name)
        bundle = root / 'shortcut.mjs'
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

    def test_mac_like_platforms_are_recognised_from_every_signal(self):
        # 三个信号都要认：userAgentData.platform / navigator.platform / UA 串
        for name in ('userAgentData macOS', 'platform MacIntel', 'iPhone', 'iPad', 'darwin', 'ua macintosh'):
            with self.subTest(case=name):
                self.assertTrue(self.results()['mac'][name], f'{name} 应该判定为 ⌘ 平台')

    def test_other_platforms_are_not_mac(self):
        for name in ('windows', 'linux', 'android', 'empty', 'null', 'undefined', 'random'):
            with self.subTest(case=name):
                self.assertFalse(self.results()['mac'][name], f'{name} 不该显示 ⌘')

    def test_the_label_follows_the_platform(self):
        labels = self.results()['labels']
        self.assertEqual(labels['macOS'], self.results()['consts'][0])
        for name in ('Win32', 'empty', 'null'):
            with self.subTest(case=name):
                self.assertEqual(labels[name], self.results()['consts'][1],
                                 '判不出来时必须退回 Ctrl K（不许在 Windows 上显示 ⌘）')

    def test_the_edit_submit_label_follows_the_same_rule(self):
        edits = self.results()['edits']
        self.assertIn('⌘', edits['macOS'])
        self.assertIn('Ctrl', edits['Win32'])
        self.assertIn('Ctrl', edits['empty'])


if __name__ == '__main__':
    unittest.main()
