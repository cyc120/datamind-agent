"""侧栏交互改版（2026-12-03）：内嵌常驻可折叠「会话历史」+ 悬停直显行操作 + 跨页直达 + 规整收起轨。

本次改版取代 2026-11-24 的「单按钮 → 整栏替换视图」形态，按用户反馈重做整个侧栏交互：
  1. 会话历史改为侧栏内嵌常驻区块（默认展开、一键切换，不顶掉主导航），支持折叠并落盘；
  2. 行内重命名与删除改为悬停/聚焦直显图标（免去先点 ⋯ 再点菜单的二次点击），删除保留清晰双行二次确认；
  3. 跨页修复：在 /runs、/files、/governance、/model 点历史会话直接跳回 /app?session=…，点「新对话」真正新建会话；
  4. 收起态重做：折叠按钮锁定左上角不跳位、统一 40×40 图标轨、即时浮层 Tooltip、异常告警角标点；
  5. 顶部品牌 Logo 回到 /app 工作台，导航合并零散单条目「我的」分组。
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / 'frontend'
SIDE_NAV = FRONTEND / 'src' / 'components' / 'SideNav.vue'
SESSIONS = FRONTEND / 'src' / 'composables' / 'useSessions.ts'
MAIN_PAGE = FRONTEND / 'src' / 'views' / 'MainPage.vue'
LANDING = FRONTEND / 'src' / 'views' / 'LandingPage.vue'


def read(path: Path) -> str:
    return path.read_text(encoding='utf-8')


def strip_comments(source: str) -> str:
    source = re.sub(r'<!--.*?-->', '', source, flags=re.S)
    source = re.sub(r'/\*.*?\*/', '', source, flags=re.S)
    return re.sub(r'//[^\n]*', '', source)


def function_body(source: str, name: str) -> str:
    """花括号配平取出函数体（与 test_frontend_views.py 同一实现口径）。"""
    match = re.search(r'(?:export\s+)?(?:async\s+)?function\s+' + re.escape(name) + r'\s*\(', source)
    if not match:
        return ''
    start = source.index('{', match.end() - 1)
    depth = 0
    for position in range(start, len(source)):
        character = source[position]
        if character == '{':
            depth += 1
        elif character == '}':
            depth -= 1
            if depth == 0:
                return source[start:position + 1]
    return source[start:]


class InlineHistoryLayoutTests(unittest.TestCase):
    """会话历史与主导航共存于侧栏，支持折叠收回空间，不再整栏顶掉导航。"""

    def setUp(self):
        self.source = read(SIDE_NAV)
        self.code = strip_comments(self.source)

    def test_nav_and_history_coexist_without_mutually_exclusive_rail_swap(self):
        self.assertIn('<nav class="nav"', self.code)
        self.assertIn('data-testid="session-list"', self.code)
        self.assertNotIn('<template v-if="!historyView">', self.code)
        self.assertLess(self.code.index('<nav class="nav"'), self.code.index('data-testid="session-list"'),
                        '会话历史应位于主导航下方，与主导航共存')

    def test_history_section_has_collapsible_toggle_and_reclaims_height(self):
        self.assertEqual(self.code.count('data-testid="history-toggle"'), 1)
        self.assertIn(':aria-expanded="!historyCollapsed"', self.code)
        self.assertIn('data-testid="session-search"', self.code)
        self.assertRegex(self.code, r'\.sessions\.is-collapsed\s*\{[^}]*min-height:\s*0',
                         '折叠态必须取消 min-height，把空间真实还给侧栏')

    def test_the_collapse_guard_is_not_vacuous(self):
        mutated = re.sub(r'\.sessions\.is-collapsed\s*\{[^}]*\}', '', self.code)
        self.assertNotEqual(mutated, self.code, '变异没有生效')
        self.assertNotRegex(mutated, r'\.sessions\.is-collapsed\s*\{[^}]*min-height:\s*0')

    def test_session_rows_expose_direct_hover_actions_and_two_step_delete(self):
        self.assertIn('data-testid="session-rename"', self.code)
        self.assertIn('data-testid="session-delete"', self.code)
        self.assertIn('data-testid="session-delete-confirm"', self.code)
        self.assertIn('class="sess-confirm-card"', self.code,
                      '删除二次确认应使用清晰双行确认卡，避免把会话标题压成几个字')


class HistoryStateAndCrossPageTests(unittest.TestCase):
    """折叠偏好持久化、跨页点会话直达对话、跨页点新对话真正新建、运行中守卫不吞错。"""

    def setUp(self):
        self.composable = read(SESSIONS)
        self.code = strip_comments(self.composable)
        self.sidenav = strip_comments(read(SIDE_NAV))
        self.main_page = strip_comments(read(MAIN_PAGE))

    def test_collapse_preference_lives_in_singleton_and_persists(self):
        self.assertIn("COLLAPSED_STORAGE_KEY = 'datamind.sessions.collapsed'", self.code)
        self.assertIn('historyCollapsed', self.code)
        self.assertIn('localStorage.setItem(COLLAPSED_STORAGE_KEY', self.code)
        for name in ('openHistory', 'closeHistory', 'toggleHistoryCollapsed', 'revealHistory'):
            self.assertTrue(function_body(self.code, name), f'{name} 缺失')

    def test_reveal_history_expands_then_focuses(self):
        body = function_body(self.code, 'revealHistory')
        self.assertIn('openHistory()', body)
        self.assertIn('historyFocusSeq.value += 1', body)
        self.assertLess(body.index('openHistory()'), body.index('historyFocusSeq.value += 1'),
                        '必须先展开历史区再聚焦搜索框')

    def test_clicking_a_session_from_other_pages_navigates_back_to_app(self):
        body = function_body(self.sidenav, 'onRowClick')
        self.assertIn('await selectSession(id)', body)
        self.assertIn('if (!ok) return', body, '运行中守卫拦截时不得假装切换或关闭抽屉')
        self.assertIn("route.path !== '/app'", body,
                      '从 /runs、/files、/governance、/model 点击历史会话必须跳转回 /app')
        self.assertIn('router.push(sessionRoute(id))', body)

    def test_new_chat_from_other_pages_queues_real_session_creation(self):
        side_body = function_body(self.sidenav, 'newChat')
        self.assertIn('isBusy()', side_body, '生成中点击新对话应给出阻塞反馈而非静默忽略')
        self.assertIn('requestNewChat()', side_body, '非 /app 页点新对话必须标记新建意图')
        self.assertIn('consumePendingNewChat()', self.main_page, 'MainPage 挂载时必须消费跨页新建请求')

    def test_escape_clears_inline_edit_then_delete_confirm_then_mobile_drawer(self):
        body = function_body(self.sidenav, 'onKeydown')
        esc_branch = body[body.index("e.key !== 'Escape'"):]
        self.assertIn('editingId.value', esc_branch)
        self.assertIn('armedId.value', esc_branch)
        self.assertIn('navOpen.value', esc_branch)
        self.assertLess(esc_branch.index('editingId.value'), esc_branch.index('armedId.value'))
        self.assertLess(esc_branch.index('armedId.value'), esc_branch.index('navOpen.value'))


class SidebarErgonomicsTests(unittest.TestCase):
    """收起态固定不跳位、浮层 Tooltip、异常告警角标点、品牌回工作台、单一分组。"""

    def setUp(self):
        self.sidenav = strip_comments(read(SIDE_NAV))

    def test_logo_returns_to_workspace_not_marketing_landing(self):
        body = function_body(self.sidenav, 'goWorkspace')
        self.assertIn("navTarget('/app')", body)
        self.assertNotIn("router.push('/')", self.sidenav,
                         '点击侧栏 Logo 不应把用户踢回宣传落地页')

    def test_single_workspace_group_without_lonely_mine_group(self):
        titles = re.findall(r"title:\s*'([^']*)'", self.sidenav)
        self.assertEqual(titles, ['工作台'], f'应合并孤立的「我的」分组，当前分组：{titles}')

    def test_compact_rail_has_non_jumping_fold_tooltip_and_alert_dot(self):
        self.assertIn('data-testid="nav-fold"', self.sidenav)
        self.assertIn('data-testid="rail-history"', self.sidenav)
        self.assertIn('data-testid="model-alert-dot"', self.sidenav)
        self.assertIn('<Teleport to="body">', self.sidenav,
                      '收起态悬浮提示应挂载到 body，避免被侧栏 overflow-x 裁切')
        self.assertLess(
            self.sidenav.index('data-testid="nav-fold"'),
            self.sidenav.index('data-testid="brand-home"'),
            '折叠按钮锁定在顶栏最左位，展开/收起保持同坐标零跳位',
        )


class DeepLinkEntryTests(unittest.TestCase):
    """落地页 → `?panel=history` 这条通道不许因为改版断掉。"""

    def test_main_page_still_reveals_history_from_the_query(self):
        main = read(MAIN_PAGE)
        self.assertIn("route.query.panel === 'history'", main)
        self.assertIn('revealHistory()', main)

    def test_the_landing_entry_still_only_jumps(self):
        landing = read(LANDING)
        self.assertIn('data-testid="landing-history"', landing)
        self.assertIn("panel: 'history'", landing)
        code = strip_comments(landing)
        for forbidden in ('useSessions', 'listSessions', 'session_id'):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, code, f'落地页不得出现 {forbidden}')

    def test_the_wording_is_unified_with_the_sidebar(self):
        self.assertIn('会话历史', read(LANDING))
        self.assertIn('会话历史', read(SIDE_NAV))


class DesignDocChangeRecordTests(unittest.TestCase):
    """设计文档必须记录 2026-12-03 的交互改版。"""

    def test_the_design_doc_records_the_inline_history_redesign(self):
        doc = read(ROOT / 'docs' / 'CONVERSATION_HISTORY_DESIGN.md')
        self.assertIn('变更记录', doc, '设计文档缺少变更记录')
        self.assertIn('2026-12-03', doc)
        self.assertIn('会话历史', doc)


if __name__ == '__main__':
    unittest.main()
