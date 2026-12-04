"""图标按钮必须有可读的名字（`aria-label` / `title`）——大众应用的无障碍底线。

为什么值得一条判据：应用里有 ☰、⋯、■/↑ 这类**只靠符号表达**的按钮，屏幕阅读器只能念出
「按钮」两个字；键盘/读屏用户因此不知道它做什么。第 46 轮我自己新增的 ☰ 就属于这一类
（当时加了 `aria-label`），所以这条既是对既有代码的巡检，也是防止以后新按钮漏掉。

本判据只查**静态可判**的那部分：一个 `<button>` 去掉子元素标签后，**可见文本里没有任何
字母/数字/汉字**（或干脆为空，纯图标），就必须有 `aria-label`（含 `:aria-label`）或 `title`
（含 `:title`）。反过来，有文字的按钮**不**要求额外的 label——避免把判据变成噪音。

⚠️ **反空转**：本判据必须证明自己真的扫到了按钮（本轮实测：135 个按钮、其中 9 个是图标按钮），
否则「全绿」可能只是没匹配到（第 34 轮的教训）。
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND_SRC = ROOT / 'frontend' / 'src'

_LABEL_RE = re.compile(r'aria-label|:aria-label|v-bind:aria-label|title=|:title')
_HAS_TEXT_RE = re.compile(r'[\u4e00-\u9fffA-Za-z0-9]')


def buttons_in(text: str) -> list[tuple[str, str]]:
    """深度感知地取出 (属性, 内部 HTML)。嵌套 `<button>` 不会漏（虽然合法 HTML 里不该有）。"""
    found: list[tuple[str, str]] = []
    cursor = 0
    while True:
        start = text.find('<button', cursor)
        if start < 0:
            return found
        depth, pos = 1, start + 7
        while depth and pos < len(text):
            next_open = text.find('<button', pos)
            next_close = text.find('</button>', pos)
            if next_close < 0:
                return found
            if 0 <= next_open < next_close:
                depth += 1
                pos = next_open + 7
            else:
                depth -= 1
                pos = next_close + 9
        if depth:
            return found
        attrs = text[start + 7:text.find('>', start)]
        inner = text[text.find('>', start) + 1:pos - 9]
        found.append((attrs, inner))
        cursor = pos


def visible_text(inner: str) -> str:
    stripped = re.sub(r'<[^>]*>', '', inner)          # 去掉子元素标签（图标 svg/span）
    stripped = re.sub(r'\{\{[^}]*\}\}', 'X', stripped)  # 插值视为「有内容」
    return stripped.replace('&nbsp;', ' ').strip()


def is_icon_like(inner: str) -> bool:
    """可见文本里没有任何字母/数字/汉字（含只有符号、或完全空）＝ 靠图标表达。"""
    return not _HAS_TEXT_RE.search(visible_text(inner))


def unlabeled_icon_buttons(source: str) -> list[str]:
    bad: list[str] = []
    for attrs, inner in buttons_in(source):
        if not is_icon_like(inner):
            continue
        if _LABEL_RE.search(attrs):
            continue
        shown = visible_text(inner) or '(纯图标)'
        head = attrs.strip()[:40]
        bad.append(f'<button{(" " + head) if head else ""}> → 「{shown}」')
    return bad


class IconButtonLabelTests(unittest.TestCase):
    def sources(self) -> list[Path]:
        return sorted(FRONTEND_SRC.rglob('*.vue'))

    def test_every_icon_button_has_a_readable_label(self):
        total = 0
        icon_like = 0
        problems: list[str] = []
        for path in self.sources():
            text = path.read_text(encoding='utf-8', errors='replace')
            for _attrs, inner in buttons_in(text):
                total += 1
                if is_icon_like(inner):
                    icon_like += 1
            for bad in unlabeled_icon_buttons(text):
                problems.append(f'{path.relative_to(FRONTEND_SRC)}: {bad}')
        # 反空转：真的扫到了按钮，且真的存在图标按钮
        self.assertGreater(total, 80, f'只扫到 {total} 个按钮，判据可能失效')
        self.assertGreater(icon_like, 4, f'只认出 {icon_like} 个图标按钮，判据可能失效')
        self.assertEqual(problems, [], '这些图标按钮没有可读名字：\\n' + '\\n'.join(problems))

    def test_the_check_catches_an_unlabeled_icon_button(self):
        self.assertEqual(unlabeled_icon_buttons('<button class="x" @click="f">☰</button>'),
                         ['<button class="x" @click="f"> → 「☰」'])
        self.assertEqual(unlabeled_icon_buttons('<button><svg viewBox="0 0 1 1"></svg></button>'),
                         ['<button> → 「(纯图标)」'])

    def test_a_labeled_or_textual_button_is_fine(self):
        # 有 aria-label / title 都算；有文字的按钮不要求额外 label（避免判据变噪音）
        for ok in ('<button aria-label="打开会话列表">☰</button>',
                   '<button :title="tip">⋯</button>',
                   '<button>发送</button>',
                   '<button><span>更多操作</span></button>',
                   '<button>{{ label }}</button>'):
            with self.subTest(case=ok):
                self.assertEqual(unlabeled_icon_buttons(ok), [])


if __name__ == '__main__':
    unittest.main()
