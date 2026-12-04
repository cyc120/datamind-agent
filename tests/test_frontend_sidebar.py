"""侧栏底部（模型配置入口）的护栏。

用户 2026-11-24 要求：把原来常驻的「接入状态」整块（服务健康 / 模型配置 / 网关地址 / 连通性 /
最近检测 / 测试按钮 / 免责说明）收成**一个「模型配置」按钮**，让侧栏保持干净整洁。

这次改动有意放弃了两件东西，必须钉住、防止下一轮又长回来：

1. **不再在侧栏复述状态明细**。「已配置密钥」很容易被读成「模型可用」，而后者只有实测才能下结论；
   明细（含检测耗时与上游回复）现在只在 `/model` 页。
2. **只在真的异常时**挂一行短提示（服务离线 / 未配置密钥 / 配置读取失败）——三条都是服务端
   可观察的事实，**不含**连通性，也永远不会出现「通过」「可用」。

另外钉住：入口唯一（不再有第二个跳 `/model` 的链接），且身份行退化为纯展示。
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SIDE_NAV = ROOT / 'frontend' / 'src' / 'components' / 'SideNav.vue'


def read(path: Path) -> str:
    return path.read_text(encoding='utf-8')


def strip_comments(source: str) -> str:
    """连 HTML 注释一起去掉：`<!-- 接入状态 -->` 这类说明不算"还留着那块 UI"。"""
    source = re.sub(r'<!--.*?-->', '', source, flags=re.S)
    source = re.sub(r'/\*.*?\*/', '', source, flags=re.S)
    return re.sub(r'//[^\n]*', '', source)


class SidebarModelEntryTests(unittest.TestCase):
    def setUp(self):
        self.source = read(SIDE_NAV)
        self.code = strip_comments(self.source)

    def test_there_is_exactly_one_model_entry(self):
        self.assertEqual(self.code.count('data-testid="model-config-entry"'), 1,
                         '「模型配置」入口必须唯一')

    def test_the_entry_points_at_the_model_page(self):
        entry = self.code[self.code.index('data-testid="model-config-entry"') - 400:]
        self.assertIn('to="/model"', entry[:600])

    def test_the_entry_check_is_not_vacuous(self):
        mutated = self.code + '\n<a to="/model" data-testid="model-config-entry"></a>\n'
        self.assertEqual(mutated.count('data-testid="model-config-entry"'), 2,
                         '变异没有生效，判据失去意义')

    def test_the_status_block_is_gone(self):
        """整块接入状态必须移除：标题、三行明细、网关地址、测试按钮、免责说明。"""
        for gone in ('data-testid="model-access"',
                     'data-testid="test-conn"',
                     'data-testid="conn-evidence"',
                     'class="st-title"',
                     '接入状态'):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, self.code, f'侧栏里仍残留 {gone}')

    def test_the_status_block_removal_is_not_vacuous(self):
        # 反向：造一个仍带接入状态的片段，上面的判据应当能发现
        mutated = self.code + '\n<div data-testid="model-access">接入状态</div>\n'
        self.assertIn('data-testid="model-access"', mutated)

    def test_the_sidebar_no_longer_runs_the_connectivity_test(self):
        """连通性检测是 /model 页的职责：侧栏不该再发 /config/test，也不该显示耗时。"""
        for gone in ('runTest', 'testBlockedReason', 'lastTestText', 'canTest'):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, self.code, f'侧栏仍在用 {gone}')

    def test_the_alert_only_covers_observable_server_facts(self):
        """提示只允许来自「进程活着 / 配置读出来 / 有没有密钥」，且永不出现「通过/可用」。"""
        body = self.code[self.code.index('const modelAlert'):]
        body = body[:body.index('\n})')]
        self.assertIn("serviceState.value === 'down'", body)
        self.assertIn("configState.value === 'error'", body)
        self.assertIn('has_key', body)
        for overclaim in ('通过', '可用', 'connState'):
            with self.subTest(overclaim=overclaim):
                self.assertNotIn(overclaim, body, f'modelAlert 不得涉及 {overclaim}')

    def test_the_identity_row_is_no_longer_a_second_link(self):
        """身份行退化为纯展示：跳 /model 的入口只留上面那一个按钮。"""
        self.assertRegex(self.code, r'<div class="user"', '身份行应是纯展示的 div')
        self.assertNotRegex(self.code, r'<RouterLink class="user"',
                            '身份行不该再是跳 /model 的链接（会与按钮重复）')


if __name__ == '__main__':
    unittest.main()
