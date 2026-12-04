"""聊天页的「答案渲染」与「复制」：符合大众 AI 应用的两条基本呈现行为。

两件事此前都没有：

1. **答案是纯文本**（`{{ m.content }}`）：模型返回的表格（`| a | b |` + 分隔行）、列表、
   加粗、行内 code 全部原样显示，看起来像没排版的日志。主流 AI 应用都会渲染 Markdown。
   这里复用仓库里已有的 `components/wiki/markdown.ts`——它的安全模型是「**先把整段源文本
   转义，再插入自己写出的标签**」，因此可以交给 `v-html`，不必为一个渲染器引第三方解析器
   + 净化库。
2. **没有复制**：复制的失败语义必须说清（非安全上下文 / 权限被拒时 `navigator.clipboard`
   不可用），否则用户会去粘贴一个空剪贴板，以为是自己操作错了。

用 esbuild + node **真执行**这两个模块（都无依赖），钉住安全性与行为。找不到 node/esbuild 时跳过。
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
MARKDOWN = FRONTEND / 'src' / 'components' / 'wiki' / 'markdown.ts'
CLIPBOARD = FRONTEND / 'src' / 'components' / 'chat' / 'clipboard.ts'

OCR_WARNING = '以下证据包含未经核验的图片文字识别结果，数值和公式请对照原图核实：'

_DRIVER = r"""
import { renderMarkdown, escapeHtml } from %(markdown)s;
import { copyPlainText } from %(clipboard)s;

const out = { html: {}, copy: {}, writerCalls: {} };

const sources = {
  'plain sentence': '2025 年销售额最高的前三个产品是 A、B、C。 [1]',
  'ocr warning': %(ocr)s,
  'bold': '结论：**必须复核**后再用。',
  'unordered list': '- 第一项\n- 第二项',
  'ordered list': '1. 第一步\n2. 第二步',
  'negative number is not a list': '-1.5 度是本次的最低值。',
  'table': '| 批次 | 温度 |\n|---|---|\n| B001 | 30.2 |',
  'pipe without separator is not a table': '这一行有 | 竖线但没有分隔行。',
  'inline code': '字段 `document_version` 必填。',
  'fenced sql': '结果如下：\n\n```sql\nSELECT count(*) FROM orders WHERE x < 3;\n```\n\n以上。',
  'fenced without language': '```\nplain text\n```',
  'unterminated fence': '被截断的输出：\n```py\nprint(1)',
  'longer closing fence': '```\na\n````\n',
  'html inside a fence': '```html\n<img src=x onerror=alert(1)>\n```',
  'raw html is escaped': '<img src=x onerror=alert(1)>以及 <script>alert(2)</script>',
  'quote': '> 依据：质检报告 第 3 页',
  'empty': '',
  'blank': '   \n  ',
};
for (const [name, source] of Object.entries(sources)) out.html[name] = renderMarkdown(source);
out.html['escape helper'] = escapeHtml('<a href="x">&</a>');

const okWriter = (text) => { out.writerCalls['ok'] = (out.writerCalls['ok'] || 0) + 1; out.copied = text; return Promise.resolve(); };
const badWriter = () => Promise.reject(new Error('CLIPBOARD_UNAVAILABLE'));
const neverWriter = () => { out.writerCalls['never'] = (out.writerCalls['never'] || 0) + 1; return Promise.resolve(); };

await (async () => {
  out.copy['ok'] = await copyPlainText('答案原文', okWriter);
  out.copy['failed'] = await copyPlainText('答案原文', badWriter);
  out.copy['empty'] = await copyPlainText('', neverWriter);
  out.copy['blank'] = await copyPlainText('   ', neverWriter);
  out.copy['null'] = await copyPlainText(null, neverWriter);
})();
process.stdout.write(JSON.stringify(out));
"""


class AnswerMarkdownBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not MARKDOWN.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-answer-md-')
        root = Path(cls._workspace.name)
        bundles = {}
        for key, source in (('markdown', MARKDOWN), ('clipboard', CLIPBOARD)):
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
        driver.write_text(_DRIVER % {'markdown': json.dumps(str(bundles['markdown'])),
                                     'clipboard': json.dumps(str(bundles['clipboard'])),
                                     'ocr': json.dumps(OCR_WARNING + '“≤0.1”')},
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

    def html(self, name: str) -> str:
        return self.results()['html'][name]

    # ── 安全：源文本先转义 ───────────────────────────────────────────────

    def test_model_output_cannot_inject_markup(self):
        html = self.html('raw html is escaped')
        self.assertNotIn('<img', html)
        self.assertNotIn('<script', html)
        self.assertIn('&lt;img', html)
        self.assertIn('&lt;script&gt;', html)
        # 事件处理器属性也必须只是文本
        self.assertIn('onerror=alert(1)', html)
        self.assertNotIn('onerror=', html.replace('onerror=alert(1)', ''))

    def test_the_escape_helper_covers_the_five_dangerous_characters(self):
        self.assertEqual(self.html('escape helper'),
                         '&lt;a href=&quot;x&quot;&gt;&amp;&lt;/a&gt;')

    # ── 子集：只认文档里声明的那几种语法 ────────────────────────────────

    def test_tables_lists_bold_and_code_render(self):
        table = self.html('table')
        self.assertIn('<table>', table)
        self.assertIn('<th>批次</th>', table)
        self.assertIn('<td>30.2</td>', table)
        self.assertIn('<ul>', self.html('unordered list'))
        self.assertIn('<ol>', self.html('ordered list'))
        self.assertIn('<strong>必须复核</strong>', self.html('bold'))
        self.assertIn('<code>document_version</code>', self.html('inline code'))
        self.assertIn('<blockquote>', self.html('quote'))

    # ── 围栏代码块（本轮补的：模型输出会带它）────────────────────────────

    def test_a_fenced_block_becomes_a_real_code_block(self):
        html = self.html('fenced sql')
        self.assertIn('<pre class="md-pre" data-lang="sql">', html)
        self.assertIn('<code>SELECT count(*) FROM orders WHERE x &lt; 3;</code>', html)
        self.assertIn('<p>结果如下：</p>', html)
        self.assertIn('<p>以上。</p>', html, '围栏之后的段落必须回到正常块')
        # 这是修复前的实际产物：三反引号被当作行内 code 分隔符 → 一串空 <code>。
        self.assertNotIn('<code></code>', html)

    def test_a_fence_without_a_language_has_no_label(self):
        html = self.html('fenced without language')
        self.assertIn('<pre class="md-pre"><code>plain text</code></pre>', html)
        self.assertNotIn('data-lang', html)

    def test_an_unterminated_fence_takes_the_rest_without_inventing_a_closer(self):
        html = self.html('unterminated fence')
        self.assertIn('<pre class="md-pre" data-lang="py"><code>print(1)</code></pre>', html)
        self.assertIn('<p>被截断的输出：</p>', html)

    def test_a_longer_closing_fence_is_accepted(self):
        self.assertIn('<pre class="md-pre"><code>a</code></pre>',
                      self.html('longer closing fence'))

    def test_code_inside_a_fence_is_escaped_not_executed(self):
        html = self.html('html inside a fence')
        self.assertNotIn('<img', html)
        self.assertIn('&lt;img src=x onerror=alert(1)&gt;', html)

    def test_a_lone_pipe_is_not_a_table(self):
        self.assertNotIn('<table>', self.html('pipe without separator is not a table'))

    def test_a_negative_number_is_not_a_list_item(self):
        # 列表标记要求标记后有空白：'-1.5 度' 是数据，不是列表项。
        html = self.html('negative number is not a list')
        self.assertNotIn('<ul>', html)
        self.assertIn('-1.5 度是本次的最低值。', html)

    def test_citation_markers_get_their_own_span(self):
        self.assertIn('<span class="wkm-marker">[1]</span>',
                      self.html('plain sentence'))

    def test_nothing_to_render_means_no_html(self):
        self.assertEqual(self.html('empty'), '')
        self.assertEqual(self.html('blank'), '')

    # ── 诚实性：渲染不得改写正文（数字与警示句必须原样）────────────────

    def test_the_ocr_warning_survives_rendering_verbatim(self):
        html = self.html('ocr warning')
        self.assertIn(OCR_WARNING, html, '警示句被渲染改写了')
        self.assertIn('“≤0.1”', html, '引用里的数值必须原样出现')

    # ── 复制：成功/失败/空 ───────────────────────────────────────────────

    def test_a_successful_copy_reports_success_and_writes_the_raw_text(self):
        outcome = self.results()['copy']['ok']
        self.assertTrue(outcome['ok'])
        self.assertEqual(outcome['text'], '已复制')
        self.assertEqual(self.results()['copied'], '答案原文',
                         '复制必须是**原文**，不能是渲染后的 HTML')

    def test_a_rejected_clipboard_says_so_instead_of_claiming_success(self):
        outcome = self.results()['copy']['failed']
        self.assertFalse(outcome['ok'])
        self.assertIn('复制失败', outcome['text'])
        self.assertIn('手动选中', outcome['text'], '失败时必须给出可执行的替代做法')
        self.assertNotEqual(outcome['text'], '已复制')

    def test_an_empty_answer_never_touches_the_clipboard(self):
        for name in ('empty', 'blank', 'null'):
            with self.subTest(case=name):
                outcome = self.results()['copy'][name]
                self.assertFalse(outcome['ok'])
                self.assertIn('没有可复制的内容', outcome['text'])
        self.assertNotIn('never', self.results()['writerCalls'],
                         '空内容仍然调用了剪贴板：会覆盖用户已有的剪贴板内容')


if __name__ == '__main__':
    unittest.main()
