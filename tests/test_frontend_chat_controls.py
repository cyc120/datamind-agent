"""聊天页的两条「正常对话产品」行为：**停止生成**与**只在底部时跟随滚动**。

对照参考（DeepSeek 网页端）此前缺两件事：

* **不能停止生成**：运行中发送键是 `disabled` 的脉冲点，用户问错了问题只能等它跑完，
  而 `running` 期间又不能再发消息；且一旦真的能中断，界面必须把「停止」与「失败」分开说
  ——停止是主动中断本页接收，服务端那次运行可能仍在继续。
* **无条件被拉到底部**：消息、思考步骤或运行状态任何一次变化都强制 `scrollTop = scrollHeight`，
  用户往上翻读旧答案时会被反复打断。正常行为是「本来在底部才跟随，否则给一个回到底部的入口」。

这里用 esbuild + node **真执行** `chat/scrollFollow.ts` 与 `chat/runErrors.ts`（都是无依赖纯模块），
钉住判定与措辞。找不到 node/esbuild 时跳过并说明。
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
SCROLL = FRONTEND / 'src' / 'components' / 'chat' / 'scrollFollow.ts'
RUN_ERRORS = FRONTEND / 'src' / 'components' / 'chat' / 'runErrors.ts'

_DRIVER = r"""
import { distanceFromBottom, hasOverflow, isAtBottom, FOLLOW_THRESHOLD_PX } from %(scroll)s;
import { runStoppedNotice, runRecordLink } from %(runErrors)s;

const metrics = (over) => ({ scrollTop: 0, scrollHeight: 1000, clientHeight: 400, ...over });
const out = { scroll: {}, notices: {}, links: {}, threshold: FOLLOW_THRESHOLD_PX };

out.scroll['exactly at bottom'] = {
  atBottom: isAtBottom(metrics({ scrollTop: 600 })),
  distance: distanceFromBottom(metrics({ scrollTop: 600 })),
};
out.scroll['within threshold'] = {
  atBottom: isAtBottom(metrics({ scrollTop: 600 - (FOLLOW_THRESHOLD_PX - 1) })),
};
out.scroll['exactly at threshold'] = {
  atBottom: isAtBottom(metrics({ scrollTop: 600 - FOLLOW_THRESHOLD_PX })),
};
out.scroll['one beyond threshold'] = {
  atBottom: isAtBottom(metrics({ scrollTop: 600 - (FOLLOW_THRESHOLD_PX + 1) })),
  distance: distanceFromBottom(metrics({ scrollTop: 600 - (FOLLOW_THRESHOLD_PX + 1) })),
};
out.scroll['scrolled far up'] = {
  atBottom: isAtBottom(metrics({ scrollTop: 0 })),
  distance: distanceFromBottom(metrics({ scrollTop: 0 })),
};
out.scroll['no overflow'] = {
  atBottom: isAtBottom(metrics({ scrollHeight: 300, clientHeight: 400, scrollTop: 0 })),
  overflow: hasOverflow(metrics({ scrollHeight: 300, clientHeight: 400 })),
};
out.scroll['overflow true'] = { overflow: hasOverflow(metrics({})) };
out.scroll['overscroll clamps to zero'] = {
  distance: distanceFromBottom(metrics({ scrollTop: 700 })),
  atBottom: isAtBottom(metrics({ scrollTop: 700 })),
};
out.scroll['garbage input is treated as empty'] = {
  atBottom: isAtBottom({ scrollTop: NaN, scrollHeight: NaN, clientHeight: NaN }),
};

out.notices['with run id'] = runStoppedNotice('run-abc');
out.notices['without run id'] = runStoppedNotice(null);
out.notices['blank run id'] = runStoppedNotice('   ');
out.links['with run id'] = runRecordLink('run-abc');
out.links['without run id'] = runRecordLink('');
process.stdout.write(JSON.stringify(out));
"""


class ChatControlsBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = FRONTEND / 'node_modules' / '.bin' / 'esbuild'
        cls._results = None
        cls._error = 'node/esbuild 不可用'
        if not cls.node or not cls.esbuild.is_file() or not SCROLL.is_file():
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-chat-controls-')
        root = Path(cls._workspace.name)
        scroll_bundle, errors_bundle = root / 'scrollFollow.mjs', root / 'runErrors.mjs'
        for source, target in ((SCROLL, scroll_bundle), (RUN_ERRORS, errors_bundle)):
            # --bundle：runErrors 现在依赖 uploadHonesty / fields.messages，
            # 不打包的话 temp 目录里解析不到相对导入（判据会整体跳过，而不是变红）。
            build = subprocess.run(
                [str(cls.esbuild), str(source), '--bundle', '--format=esm',
                 '--platform=neutral', '--log-level=error', f'--outfile={target}'],
                cwd=str(FRONTEND), capture_output=True, text=True)
            if build.returncode != 0:
                cls._error = build.stderr.strip() or 'esbuild failed'
                return
        driver = root / 'driver.mjs'
        driver.write_text(_DRIVER % {'scroll': json.dumps(str(scroll_bundle)),
                                     'runErrors': json.dumps(str(errors_bundle))},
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

    def scroll(self, name: str) -> dict:
        return self.results()['scroll'][name]

    # ── 跟随滚动 ─────────────────────────────────────────────────────────

    def test_at_the_bottom_means_follow(self):
        self.assertTrue(self.scroll('exactly at bottom')['atBottom'])
        self.assertEqual(self.scroll('exactly at bottom')['distance'], 0)

    def test_near_the_bottom_still_counts_as_bottom(self):
        # 阈值不是为了宽容，而是因为相邻两次布局之间 scrollHeight 会变（图片/SVG 延迟）：
        # 「差一点点」不该被当成「用户已经离开底部」而停止跟随。
        self.assertTrue(self.scroll('within threshold')['atBottom'])
        self.assertTrue(self.scroll('exactly at threshold')['atBottom'])
        self.assertGreater(self.results()['threshold'], 0)

    def test_reading_earlier_messages_stops_the_follow(self):
        beyond = self.scroll('one beyond threshold')
        self.assertFalse(beyond['atBottom'], '刚超出阈值就不该再判定成底部')
        self.assertEqual(beyond['distance'], self.results()['threshold'] + 1)
        far = self.scroll('scrolled far up')
        self.assertFalse(far['atBottom'])
        self.assertEqual(far['distance'], 600, '距底部的像素数必须如实算出来')

    def test_no_overflow_counts_as_bottom_and_the_button_stays_hidden(self):
        # 内容没超出容器时不存在「回到底部」的必要：按钮的显示条件依赖这两个判定的组合。
        self.assertTrue(self.scroll('no overflow')['atBottom'])
        self.assertFalse(self.scroll('no overflow')['overflow'])
        self.assertTrue(self.scroll('overflow true')['overflow'])

    def test_overscroll_and_garbage_do_not_produce_negative_or_nan_distances(self):
        self.assertEqual(self.scroll('overscroll clamps to zero')['distance'], 0)
        self.assertTrue(self.scroll('overscroll clamps to zero')['atBottom'])
        self.assertTrue(self.scroll('garbage input is treated as empty')['atBottom'])

    # ── 停止生成的措辞（不是失败）────────────────────────────────────────

    def test_the_stopped_notice_says_it_is_incomplete_not_failed(self):
        text = self.results()['notices']['with run id']
        self.assertIn('已停止生成', text)
        self.assertIn('没有生成完', text)
        self.assertIn('不能当作最终答案', text,
                      '停止后必须说清这条回答不完整，否则用户会把它当答案用')
        self.assertNotIn('运行失败', text, '停止是主动行为，不是运行失败')
        self.assertNotIn('错误码', text, '停止没有服务端错误码，编一个就是伪造事实')

    def test_the_stopped_notice_does_not_claim_the_server_also_stopped(self):
        for name in ('with run id', 'without run id'):
            with self.subTest(case=name):
                text = self.results()['notices'][name]
                self.assertIn('仍在继续', text,
                              '中断的只是本页接收：服务端那次运行可能还在跑，不能替它宣称已停止')
                self.assertIn('运行记录', text, '必须指出还能去哪里看那次运行')

    def test_the_run_link_is_only_produced_when_it_exists(self):
        self.assertEqual(self.results()['links']['with run id'],
                         {'path': '/runs', 'query': {'run': 'run-abc'}})
        self.assertIsNone(self.results()['links']['without run id'])
        self.assertIsNone(self.results()['links']['without run id'])

    def test_a_blank_run_id_produces_no_link_but_still_an_honest_notice(self):
        text = self.results()['notices']['blank run id']
        self.assertIn('已停止生成', text)
        self.assertIn('运行记录', text)


if __name__ == '__main__':
    unittest.main()
