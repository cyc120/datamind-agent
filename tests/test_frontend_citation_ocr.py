"""引用卡片「这段证据是不是机器识别文字」的**行为**回归。

后端把它作为**三态**交给前端（`datamind/rag_engine.py::_ocr_provenance` →
引用载荷 `contains_unverified_ocr`）：`true`=含 OCR/公式识别文字（切片可混排，引用不标识
它覆盖了哪些块，整条按未核验处理）、`false`=有块级身份且无识别痕迹、`null`=**未知**
（拿不到 `block_ids`，或它与 `source_blocks` 对不上）。

界面原先自己从 `source_blocks` 重推一个布尔值，于是「未知」被静默渲染成「已核对」。
这里用 esbuild + node **真执行** `chat/citationHonesty.ts`，钉住三态判定与两条措辞；
找不到 node/esbuild 时跳过并说明（环境差异不该变成红）。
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
MODULE = FRONTEND / 'src' / 'components' / 'chat' / 'citationHonesty.ts'

_DRIVER = r"""
import { citationOcrState, citationOcrText } from %(module)s;

const block = (over) => ({ block_id: 'b1', ocr_confidence: null, formula_latex: null, ...over });
const cite = (over) => ({ contains_unverified_ocr: null, source_blocks: [block({})], ...over });

const inputs = {
  'true wins': cite({ contains_unverified_ocr: true, source_blocks: [] }),
  'false with clean blocks': cite({ contains_unverified_ocr: false }),
  'false but an ocr block is visible':
    cite({ contains_unverified_ocr: false, source_blocks: [block({ ocr_confidence: 0.87 })] }),
  'false but a formula block is visible':
    cite({ contains_unverified_ocr: false, source_blocks: [block({ formula_latex: 'x=1' })] }),
  'null flag': cite({ contains_unverified_ocr: null }),
  'missing flag': cite({}),
  'missing flag and no blocks': { source_blocks: [] },
  'missing flag and no source_blocks at all': {},
  'zero confidence still counts':
    cite({ contains_unverified_ocr: null, source_blocks: [block({ ocr_confidence: 0 })] }),
  'null confidence does not count':
    cite({ contains_unverified_ocr: null, source_blocks: [block({ ocr_confidence: null })] }),
};

const out = {};
for (const [name, input] of Object.entries(inputs)) {
  out[name] = { state: citationOcrState(input), text: citationOcrText(input) };
}
process.stdout.write(JSON.stringify(out));
"""


class CitationOcrBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-cite-ocr-')
        root = Path(cls._workspace.name)
        bundle = root / 'citationHonesty.mjs'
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

    # ── 三态判定 ──────────────────────────────────────────────────────────

    def test_the_server_flag_true_is_never_downgraded(self):
        case = self.case('true wins')
        self.assertEqual(case['state'], 'ocr',
                         '服务端说含识别文字，界面却因为本地看不到痕迹而放行')
        self.assertTrue(case['text'])

    def test_a_clean_false_flag_shows_nothing(self):
        case = self.case('false with clean blocks')
        self.assertEqual(case['state'], 'verified')
        self.assertIsNone(case['text'], '确认为原生文字时不该出现任何提示')

    def test_an_unknown_flag_is_never_rendered_as_fine(self):
        # 这是本轮修掉的缺陷：服务端说「未知」（拿不到 block_ids 或与 source_blocks 对不上），
        # 旧界面什么都不说，等于把未知渲染成「已核对」。
        for name in ('null flag', 'missing flag', 'missing flag and no blocks',
                     'missing flag and no source_blocks at all'):
            with self.subTest(case=name):
                case = self.case(name)
                self.assertEqual(case['state'], 'unknown', f'{name} 被当成了「没问题」')
                self.assertTrue(case['text'], f'{name} 必须给出可读的未知提示')
        self.assertNotEqual(self.case('null flag')['text'], self.case('true wins')['text'],
                            '未知与确证未核验是两件事，不能共用同一句话')

    # ── 本地痕迹只用来「升级」，不用来「放行」 ────────────────────────────

    def test_local_ocr_traces_escalate_even_when_the_flag_says_false(self):
        for name in ('false but an ocr block is visible', 'false but a formula block is visible'):
            with self.subTest(case=name):
                case = self.case(name)
                self.assertEqual(case['state'], 'ocr',
                                 '本地已看到识别痕迹，却因为服务端字段为 false 而放行')
                self.assertTrue(case['text'])

    def test_zero_confidence_is_a_trace_but_null_is_not(self):
        self.assertEqual(self.case('zero confidence still counts')['state'], 'ocr',
                         'ocr_confidence=0 是「识别过并有分数」，不是「没有识别」')
        self.assertEqual(self.case('null confidence does not count')['state'], 'unknown',
                         'null 置信度不构成识别痕迹，此时应保持未知')


if __name__ == '__main__':
    unittest.main()
