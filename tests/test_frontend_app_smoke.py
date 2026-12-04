"""应用冒烟：**真的把页面渲染出来**（这是唯一能抓住「整页白屏」的判据）。

为什么需要它：第 20 轮把 `watch(sessionId, …)` 写在了 `const { activeId: sessionId } = useSessions()`
**之前**——`<script setup>` 里那是一个**暂时性死区**引用，setup 阶段直接
`ReferenceError: Cannot access 'sessionId' before initialization`，整页白屏。

当时仓库没有 `vue-tsc`：`tsc --noEmit` **不检查 `.vue`**、`vite build` 只转译不检查，
所以那次回归一路通过了我所有的静态判据与构建，直到用真实浏览器打开页面才暴露
（DOM 里只有 `<div id="app"><!----></div>`，一个组件都没渲染）。

现在构建会先执行 `vue-tsc --noEmit`。本判据用无头 Chrome 打开**正在服务**的页面，断言应用容器里确实渲染出了关键交互元素。
环境不具备时**明确跳过**（并说清缺什么），不伪装成通过：

* 找不到 Chrome/Chromium/Edge 可执行文件；
* 服务端没在跑（`DATAMIND_SMOKE_URL` 或默认 `http://127.0.0.1:8000`）。

可用环境变量：
    DATAMIND_SMOKE_BROWSER  —— 浏览器可执行文件绝对路径
    DATAMIND_SMOKE_URL      —— 要打开的地址（默认 http://127.0.0.1:8000/#/app）
"""
from __future__ import annotations

import os
import shutil
import subprocess
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_URL = 'http://127.0.0.1:8000/#/app'
CANDIDATES = (
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/Applications/Chromium.app/Contents/MacOS/Chromium',
    '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
    '/usr/bin/google-chrome',
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
)

#: 渲染成功的证据：这些都是「应用真的挂载并渲染了」才会出现的 testid。
REQUIRED_TESTIDS = (
    'chat-send',          # 输入区的发送键
    'chat-doc-toggle',    # 限定文件选择器
    'service-recheck',    # 顶栏可点的服务状态灯（第 14 轮）
    'tab-graph',          # 对话 / 证据轨迹切换
    # 侧边栏内嵌常驻「会话历史」区块与折叠开关（2026-12-03 改版后首屏常驻渲染）。
    'session-list',
    'history-toggle',
    'nav-link',           # 侧边栏导航
)


def browser_executable() -> str | None:
    explicit = os.environ.get('DATAMIND_SMOKE_BROWSER', '').strip()
    if explicit:
        return explicit if Path(explicit).is_file() else None
    for candidate in CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    return None


def app_container(dom: str) -> str:
    """取出 `<div id="app">…</div>` **整体**（按 div 层级配平）。

    第一版用 `dom.find('</div>')` 取到的是**第一个嵌套 div** 的结束标签，
    于是健康页面也被切成了 309 字符、被判成「白屏」——判据自己成了假警报。
    """
    marker = '<div id="app"'
    if marker not in dom:
        return ''
    start = dom.index(marker)
    depth = 0
    index = start
    while index < len(dom):
        next_open = dom.find('<div', index)
        next_close = dom.find('</div>', index)
        if next_close == -1:
            break
        if next_open != -1 and next_open < next_close:
            depth += 1
            index = next_open + 4
        else:
            depth -= 1
            index = next_close + 6
            if depth == 0:
                return dom[start:index]
    return dom[start:]


def service_reachable(url: str) -> tuple[bool, str]:
    try:
        with urllib.request.urlopen(url, timeout=4) as response:  # noqa: S310 (本机地址)
            return response.status == 200, f'HTTP {response.status}'
    except urllib.error.URLError as exc:
        return False, str(getattr(exc, 'reason', exc))
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


class AppRendersSmokeTest(unittest.TestCase):
    """一次真实的「打开页面」——不是解析源码，而是看渲染结果。"""

    @classmethod
    def setUpClass(cls):
        cls.url = os.environ.get('DATAMIND_SMOKE_URL', DEFAULT_URL).strip() or DEFAULT_URL
        cls.browser = browser_executable()
        cls.dom: str | None = None
        cls._skip_reason = ''

        if not cls.browser:
            cls._skip_reason = ('没有找到 Chrome/Chromium/Edge 可执行文件'
                                '（可用 DATAMIND_SMOKE_BROWSER 指定）')
            return
        reachable, detail = service_reachable(cls.url)
        if not reachable:
            cls._skip_reason = f'服务端不可达（{cls.url}）：{detail}；先启动服务再跑本判据'
            return

        # --virtual-time-budget 让页面里的异步渲染推进完再 dump，避免抓到首帧空壳。
        command = [
            cls.browser, '--headless=new', '--disable-gpu', '--no-first-run',
            '--no-default-browser-check', '--disable-extensions',
            '--virtual-time-budget=8000', '--dump-dom', cls.url,
        ]
        try:
            run = subprocess.run(command, capture_output=True, text=True, timeout=90)
        except subprocess.TimeoutExpired:
            cls._skip_reason = '无头浏览器 90 秒内没有返回（环境过慢，不当作通过）'
            return
        if run.returncode != 0 and not run.stdout.strip():
            cls._skip_reason = f'无头浏览器退出码 {run.returncode} 且无输出：{run.stderr.strip()[:200]}'
            return
        cls.dom = run.stdout

    def dom_text(self) -> str:
        if self.dom is None:
            self.skipTest(self._skip_reason or '冒烟判据本次跳过')
        return self.dom

    def test_the_app_container_actually_rendered_something(self):
        container = app_container(self.dom_text())
        self.assertTrue(container, '页面里没有应用挂载点')
        # 白屏的形状：<div id="app" data-v-app=""><!----></div> —— 只有空注释
        self.assertGreater(len(container), 400,
                           '应用容器几乎是空的：setup 阶段很可能抛了异常（整页白屏）')
        self.assertNotEqual(container, '<div id="app" data-v-app=""><!----></div>',
                            '应用只渲染了一个空注释节点：这就是白屏')

    def test_the_key_interactions_are_on_the_page(self):
        dom = self.dom_text()
        missing = [testid for testid in REQUIRED_TESTIDS if f'data-testid="{testid}"' not in dom]
        self.assertEqual(missing, [], f'这些关键交互没有渲染出来：{missing}')

    def test_the_composer_is_usable(self):
        dom = self.dom_text()
        self.assertIn('<textarea', dom, '输入框没有渲染：用户无法提问')
        self.assertIn('发送', dom, '发送键的文案缺失')

    def test_no_component_threw_during_setup(self):
        # Vue 在 setup 抛异常时会整页不渲染；上面的长度/注释断言是主证据，
        # 这里再确认页面里没有把错误文本渲染成页面内容。
        dom = self.dom_text()
        for forbidden in ('Cannot access', 'is not defined', 'is not a function'):
            self.assertNotIn(forbidden, dom)

    def test_the_smoke_check_would_notice_a_blank_page(self):
        # 自证：把真实 DOM 换成白屏形状后，第一条判据必须失败。
        blank = '<!DOCTYPE html><html><body><div id="app" data-v-app=""><!----></div></body></html>'
        container = app_container(blank)
        self.assertEqual(container, '<div id="app" data-v-app=""><!----></div>')
        self.assertLessEqual(len(container), 400, '白屏形状没有被判定为异常')
        # 健康页面必须被完整取出（含嵌套 div）——否则判据会对自己人报警
        healthy = '<div id="app" data-v-app=""><div class="mainpage"><div class="center">' + 'x' * 500 + '</div></div></div>'
        self.assertGreater(len(app_container(healthy)), 400)
        self.assertTrue(app_container(healthy).endswith('</div>'))


if __name__ == '__main__':
    unittest.main()
