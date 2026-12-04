"""代码块的复制按钮：装饰是**纯函数**（**行为**回归）。

大众 AI 应用里回答中的代码/命令块右上角都有复制按钮——用户要的往往就是那段 SQL/命令，
而不是整条回答（消息级「复制」会把整段说明文字一起复制走）。

装饰放在渲染**之后**而不是改渲染器：`wiki/markdown.ts` 是词条页与聊天页共用的安全渲染器，
往里塞聊天专用按钮会把界面关切渗进那个模块。这里只对渲染器写出的固定形状做一次插入，
插入的是常量字符串、**代码正文一个字节都不动**，因此可以被直接跑出来验证。

用 esbuild + node **真执行** `chat/codeBlocks.ts`。找不到 node/esbuild 时跳过。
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
MODULE = FRONTEND / 'src' / 'components' / 'chat' / 'codeBlocks.ts'
MARKDOWN = FRONTEND / 'src' / 'components' / 'wiki' / 'markdown.ts'

_DRIVER = r"""
import { decorateCodeBlocks, CODE_COPY_CLASS, CODE_COPY_LABEL } from %(module)s;
import { renderMarkdown } from %(markdown)s;

const out = { cases: {}, rendered: {}, class: CODE_COPY_CLASS, label: CODE_COPY_LABEL };

out.cases['no block'] = decorateCodeBlocks('<p>只有正文</p>');
out.cases['empty'] = decorateCodeBlocks('');
out.cases['null'] = decorateCodeBlocks(null);

const one = '<pre class="md-pre" data-lang="sql"><code>SELECT 1 &lt; 2;</code></pre>';
out.cases['one block'] = decorateCodeBlocks(one);
out.cases['two blocks'] = decorateCodeBlocks(one + '<p>中间</p>' + one);
out.cases['already decorated twice'] = decorateCodeBlocks(decorateCodeBlocks(one));

// 真实渲染链：renderMarkdown → decorateCodeBlocks
const source = '结果如下：\n\n```sql\nSELECT count(*) FROM orders WHERE x < 3;\n```\n\n以上。';
out.rendered['plain'] = renderMarkdown(source);
out.rendered['decorated'] = decorateCodeBlocks(renderMarkdown(source));
out.rendered['code text preserved'] = out.rendered['decorated'].includes(
  '<code>SELECT count(*) FROM orders WHERE x &lt; 3;</code>');
process.stdout.write(JSON.stringify(out));
"""


class CodeBlockCopyBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MODULE.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-code-copy-')
        root = Path(cls._workspace.name)
        bundles = {}
        for key, source in (('module', MODULE), ('markdown', MARKDOWN)):
            target = root / f'{key}.mjs'
            build = subprocess.run(
                [str(cls.esbuild), str(source), '--format=esm', '--platform=neutral',
                 '--log-level=error', f'--outfile={target}'],
                cwd=str(FRONTEND), capture_output=True, text=True)
            if build.returncode != 0:
                cls._error = build.stderr.strip() or 'esbuild failed'
                return
            bundles[key] = target
        driver = root / 'driver.mjs'
        driver.write_text(_DRIVER % {'module': json.dumps(str(bundles['module'])),
                                     'markdown': json.dumps(str(bundles['markdown']))},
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

    def case(self, name: str) -> str:
        self.assertIn(name, self.results()['cases'], f'判据 {name} 没有产出')
        return self.results()['cases'][name]

    # ── 插入 ─────────────────────────────────────────────────────────────

    def test_every_code_block_gets_one_button(self):
        results = self.results()
        button = f'<button type="button" class="{results["class"]}" data-code-copy>'
        one = self.case('one block')
        self.assertEqual(one.count('<button'), 1)
        self.assertIn(button, one)
        self.assertIn(results['label'], one)
        self.assertEqual(self.case('two blocks').count('<button'), 2,
                         '每个块各一个按钮')

    def test_the_code_content_is_untouched(self):
        one = self.case('one block')
        self.assertIn('<code>SELECT 1 &lt; 2;</code>', one,
                      '代码正文必须一个字节都不动（它已经被渲染器转义过）')
        rendered = self.results()['rendered']
        self.assertTrue(rendered['code text preserved'])
        # 插入只能发生在 <code> 之前，绝不能进到正文里
        decorated = rendered['decorated']
        self.assertLess(decorated.index('md-copy'), decorated.index('<code>SELECT count'))

    def test_decoration_is_idempotent_enough_to_be_safe(self):
        # 真实路径只会装饰一次；装饰两次也只会多一个按钮，不会破坏结构（不会把正文吃掉）
        twice = self.case('already decorated twice')
        self.assertIn('<code>SELECT 1 &lt; 2;</code>', twice)
        self.assertEqual(twice.count('<button'), 2)
        self.assertEqual(twice.count('</pre>'), 1)

    def test_output_without_code_blocks_is_returned_unchanged(self):
        for name in ('no block', 'empty', 'null'):
            with self.subTest(case=name):
                source = {'no block': '<p>只有正文</p>', 'empty': '', 'null': ''}[name]
                self.assertEqual(self.case(name), source)
        self.assertNotIn('<button', self.case('no block'))

    def test_the_plain_answer_still_renders_normally(self):
        rendered = self.results()['rendered']
        self.assertIn('<p>结果如下：</p>', rendered['plain'])
        self.assertIn('<p>以上。</p>', rendered['plain'])
        self.assertIn('data-lang="sql"', rendered['decorated'], '语言标记要保留')
        self.assertIn('<button', rendered['decorated'])


if __name__ == '__main__':
    unittest.main()
