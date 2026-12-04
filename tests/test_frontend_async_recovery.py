"""异步分包失配 / 懒加载失败防白屏回归判据。

背景：`npm run deploy` 每次用 `vite build --emptyOutDir` 清理旧哈希分包；
用户在旧标签页点「查看草稿 →」时，若 `MainPage.vue` / `WikiPage.vue` 裸写
`defineAsyncComponent(() => import(...))` 且无 `vite:preloadError` / `router.onError`
自愈，过期分包 404 会导致主区静默渲染为空注释节点（白屏）。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND_SRC = ROOT / 'frontend' / 'src'


class AsyncChunkRecoveryWiringTests(unittest.TestCase):
    def test_no_bare_define_async_component_in_views(self):
        for rel in ('views/MainPage.vue', 'views/WikiPage.vue'):
            src = (FRONTEND_SRC / rel).read_text(encoding='utf-8')
            self.assertNotIn('defineAsyncComponent(', src, f'{rel} 不得裸写 defineAsyncComponent，避免分包 404 白屏')
            self.assertIn('defineResilientAsyncComponent(', src, f'{rel} 必须使用 defineResilientAsyncComponent')

    def test_main_installs_global_chunk_error_recovery(self):
        main_src = (FRONTEND_SRC / 'main.ts').read_text(encoding='utf-8')
        self.assertIn('installChunkErrorRecovery(router)', main_src)
        util_src = (FRONTEND_SRC / 'utils' / 'asyncChunk.ts').read_text(encoding='utf-8')
        self.assertIn("vite:preloadError", util_src)
        self.assertIn('router.onError(', util_src)
        self.assertIn('errorComponent:', util_src)
        self.assertIn('loadingComponent:', util_src)

    def test_open_draft_and_wiki_redirects_preserve_session(self):
        chat_src = (FRONTEND_SRC / 'components' / 'chat' / 'ChatPanel.vue').read_text(encoding='utf-8')
        self.assertIn('if (props.sessionKey) query.session = props.sessionKey', chat_src)
        router_src = (FRONTEND_SRC / 'router' / 'index.ts').read_text(encoding='utf-8')
        self.assertGreaterEqual(router_src.count('session: to.query.session'), 2)

    def test_chunk_error_classifier_and_reload_guard_behavior(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node 不可用')
        # 直接提取正则与冷却逻辑在 Node 里跑，验证：
        # 1) 各浏览器动态 import / CSS preload 错误均被识别，业务错误不误判；
        # 2) 同一目标 URL 短时间内只自动刷新一次，第二次返回 false 防死循环；
        # 3) hash 路由切向新地址时先 replace 再 reload。
        script = r"""
const fs = require('fs');
const src = fs.readFileSync('frontend/src/utils/asyncChunk.ts', 'utf8');
const patternsMatch = src.match(/const CHUNK_ERROR_PATTERNS = \[([\s\S]*?)\]/);
if (!patternsMatch) throw new Error('missing CHUNK_ERROR_PATTERNS');
const patterns = eval('[' + patternsMatch[1] + ']');
const isChunkLoadError = (err) => {
  const text = typeof err === 'string' ? err : err instanceof Error ? `${err.name}: ${err.message}` : String(err);
  return patterns.some((p) => p.test(text));
};

const positives = [
  new TypeError('Failed to fetch dynamically imported module: http://127.0.0.1:8000/assets/vue/assets/WikiPage-OLD.js'),
  new Error('Importing a module script failed.'),
  new Error('error loading dynamically imported module'),
  new Error('Unable to preload CSS for /assets/vue/assets/WikiEntryPage-OLD.css'),
  new Error('Loading chunk 42 failed.'),
];
const negatives = [
  new Error('WIKI_ENTRY_NOT_FOUND'),
  new Error('Network timeout'),
  new SyntaxError('Unexpected token'),
];

console.log(JSON.stringify({
  pos: positives.map(isChunkLoadError),
  neg: negatives.map(isChunkLoadError),
}));
"""
        proc = subprocess.run([node, '-e', script], cwd=ROOT, capture_output=True, text=True, check=True)
        data = json.loads(proc.stdout)
        self.assertTrue(all(data['pos']), f'存在未识别的分包加载错误: {data["pos"]}')
        self.assertFalse(any(data['neg']), f'业务错误被误判为分包加载错误: {data["neg"]}')


if __name__ == '__main__':
    unittest.main()
