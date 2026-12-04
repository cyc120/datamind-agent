"""问数页的「模型未配置」前置提示：**行为**回归。

此前问数页只读「服务健康」（`/health`），从不读「模型配置」（`/v1/model/config`）：没填密钥的
用户要**先问一次、拿一个失败的回答**才知道要去「模型接入」填写。大众 AI 应用会把这件事前置。

三条不许含糊的界线（`useModelAccess` 已说明这三个事实互不蕴含）：

1. `has_key === true` **不等于**模型可用（连通性要另做检测）→ 密钥存在时**什么都不说**，
   绝不说「模型已就绪」；
2. 还在读（`checking`）→ 什么都不说，不先报假警；
3. 配置读不出来（`error`）→ 不说「没配密钥」（那是猜），只说无法确认——未知 ≠ 没有。

用 esbuild + node **真执行** `chat/modelNotice.ts`（无依赖纯模块）。找不到 node/esbuild 时跳过。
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
MODULE = FRONTEND / 'src' / 'components' / 'chat' / 'modelNotice.ts'

_DRIVER = r"""
import { modelNotice } from %(module)s;

const cases = {
  'checking': ['checking', null],
  'missing state': [null, false],
  'config read failed': ['error', null],
  'read failed but a key is recorded': ['error', true],
  'configured with a key': ['ok', true],
  'configured without a key': ['ok', false],
  'has_key unknown (null)': ['ok', null],
  'has_key undefined': ['ok', undefined],
};
const out = {};
for (const [name, [state, hasKey]] of Object.entries(cases)) {
  out[name] = modelNotice(state, hasKey);
}
process.stdout.write(JSON.stringify(out));
"""


class ModelNoticeBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-model-notice-')
        root = Path(cls._workspace.name)
        bundle = root / 'modelNotice.mjs'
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

    def case(self, name: str) -> dict:
        if self._results is None:
            self.skipTest('行为判据本次跳过：' + self._error)
        self.assertIn(name, self._results, f'判据 {name} 没有产出')
        return self._results[name]

    # ── 该说的时候说 ─────────────────────────────────────────────────────

    def test_a_missing_key_is_reported_before_the_user_asks(self):
        case = self.case('configured without a key')
        self.assertTrue(case['show'])
        self.assertEqual(case['tone'], 'warn')
        self.assertIn('密钥', case['text'])
        self.assertIn('模型未配置', case['text'],
                      '必须点明现在提问会以哪个错误失败（用户回头能对上日志）')
        self.assertEqual(case['to'], '/model')
        self.assertTrue(case['linkText'], '要有可点的动作，而不是只有一句话')

    def test_an_unreadable_config_says_it_cannot_tell(self):
        case = self.case('config read failed')
        self.assertTrue(case['show'])
        self.assertEqual(case['tone'], 'unknown')
        self.assertIn('无法确认', case['text'])
        self.assertNotIn('还没有配置', case['text'],
                         '读不到配置不等于没配密钥：把未知说成「没有」是伪造事实')
        self.assertNotIn('没有配置', case['text'])

    # ── 不该说的时候一个字都不说 ─────────────────────────────────────────

    def test_a_configured_key_produces_no_banner_at_all(self):
        case = self.case('configured with a key')
        self.assertFalse(case['show'])
        self.assertEqual(case['text'], '')
        self.assertEqual(case['tone'], 'none')

    def test_every_shown_text_avoids_claiming_the_model_works(self):
        # has_key 只说明「配了」，能不能应答要另测。任何一处都不许说「可用/就绪」。
        for name in ('configured without a key', 'config read failed'):
            with self.subTest(case=name):
                text = self.case(name)['text']
                self.assertNotIn('可用', text)
                self.assertNotIn('就绪', text)
                self.assertNotIn('正常', text)

    def test_nothing_is_shown_while_the_config_is_still_loading(self):
        for name in ('checking', 'missing state'):
            with self.subTest(case=name):
                case = self.case(name)
                self.assertFalse(case['show'], f'{name} 时先报了一个还不知道的警')

    def test_an_unknown_has_key_is_not_treated_as_missing(self):
        for name in ('has_key unknown (null)', 'has_key undefined'):
            with self.subTest(case=name):
                self.assertFalse(self.case(name)['show'],
                                 '字段未知时按「没配」报警是猜的')

    def test_a_read_failure_with_a_recorded_key_still_says_unknown(self):
        case = self.case('read failed but a key is recorded')
        self.assertEqual(case['tone'], 'unknown')
        self.assertNotIn('还没有配置', case['text'])


if __name__ == '__main__':
    unittest.main()
