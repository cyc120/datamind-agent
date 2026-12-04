"""前端「本地预检」与服务端**准入表**的镜像守卫。

`uploadHonesty.ts` 里自己写着一句纪律：「本地先检一遍只是为了让用户少等一个往返；
服务端仍会独立按同一组上限拒绝（UPLOAD_TOO_LARGE / UPLOAD_EMPTY），所以这里的数字改了
就必须同步。」——但此前**没有任何测试**在守它。数字一旦漂移，用户看到的就是两种假话之一：
本地拦下了服务端本来接受的文件（功能消失），或者本地放行、上传完才 413/415（白等一场）。

这里把两边都读出来比：服务端读**活的对象**（插件注册表与 `UPLOAD_LIMITS`），
前端读源码常量。字面量断言在这里不够用——要证明的是「两侧相等」，所以每一条都配一个
**变异**：把前端源码文本改掉一处，同一个解析函数必须给出不同的值（否则它只是恰好为真）。
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPLOAD_HONESTY = ROOT / 'frontend' / 'src' / 'components' / 'files' / 'uploadHonesty.ts'
CHAT_PANEL = ROOT / 'frontend' / 'src' / 'components' / 'chat' / 'ChatPanel.vue'

MIB = 1024 * 1024
SUFFIX_LITERAL = re.compile(r"'(\.[a-z0-9]+)'")


def parse_allowed_suffixes(source: str) -> set[str]:
    match = re.search(r'ALLOWED_SUFFIXES\s*=\s*\[([^\]]*)\]', source)
    if not match:
        raise AssertionError('未找到 ALLOWED_SUFFIXES')
    return set(SUFFIX_LITERAL.findall(match.group(1)))


def parse_size_limits(source: str) -> dict[str, int]:
    match = re.search(r'SIZE_LIMITS[^=]*=\s*\{(.*?)\n\}', source, re.S)
    if not match:
        raise AssertionError('未找到 SIZE_LIMITS')
    limits: dict[str, int] = {}
    for suffix, factor in re.findall(r"'(\.[a-z0-9]+)'\s*:\s*(\d+)\s*\*\s*MIB", match.group(1)):
        limits[suffix] = int(factor) * MIB
    if not limits:
        raise AssertionError('SIZE_LIMITS 里没有解析到任何一项')
    return limits


def parse_number(source: str, name: str) -> int:
    match = re.search(re.escape(name) + r'\s*=\s*(\d+)', source)
    if not match:
        raise AssertionError(f'未找到 {name}')
    return int(match.group(1))


def enabled_plugin_extensions() -> set[str]:
    from ingestion.plugins import default_context, ensure_loaded
    ensure_loaded()
    extensions: set[str] = set()
    for manifest in default_context().parser.list():
        extensions.update(manifest.extensions)
    return extensions


class ClientServerUploadLimitMirrorTests(unittest.TestCase):
    def setUp(self):
        self.source = UPLOAD_HONESTY.read_text(encoding='utf-8')

    # ── 后缀集：客户端允许的必须正好是「已启用插件声明的」─────────────────

    def test_the_client_admits_exactly_the_extensions_enabled_plugins_declare(self):
        from datamind import file_uploads
        client = parse_allowed_suffixes(self.source)
        # 服务端准入由插件注册表回答（`upload_pipeline.target` → `_served_manifest`），
        # 大小表是第二道门；两者都必须是同一个集合，否则会出现「客户端能选、服务端 415」。
        self.assertEqual(client, enabled_plugin_extensions(),
                         '客户端后缀集与已启用插件声明的扩展名不一致')
        self.assertEqual(client, set(file_uploads.UPLOAD_LIMITS),
                         '客户端后缀集与服务端大小表的键不一致')

    def test_the_accept_attribute_is_derived_from_that_set(self):
        # `accept` 属性必须由同一个常量派生；手抄一份就会出现「文件选择器里能选、
        # 预检说不行」的自相矛盾。
        self.assertRegex(self.source, r'ACCEPT_ATTR\s*=\s*ALLOWED_SUFFIXES\.join\(')

    # ── 大小表：逐个后缀比数值 ───────────────────────────────────────────

    def test_every_size_limit_matches_the_server(self):
        from datamind import file_uploads
        client = parse_size_limits(self.source)
        self.assertEqual(client, dict(file_uploads.UPLOAD_LIMITS),
                         '本地大小上限与服务端 UPLOAD_LIMITS 不一致：'
                         '要么白等一次上传，要么把服务端接受的文件拦在门外')

    # ── 配额：客户端不得比服务端更激进 ──────────────────────────────────

    def test_the_client_never_opens_more_concurrent_uploads_than_the_pipeline_allows(self):
        from ingestion import upload_pipeline
        client = parse_number(self.source, 'MAX_CONCURRENT_UPLOADS')
        self.assertLessEqual(
            client, upload_pipeline.UPLOAD_SLOTS,
            f'客户端并发 {client} 超过 /v1/uploads 管道槽位 {upload_pipeline.UPLOAD_SLOTS}：'
            '多出来的那一份会被服务端拒绝')

    def test_the_explicit_document_selection_cap_matches_the_server(self):
        from datamind import knowledge
        client = parse_number(CHAT_PANEL.read_text(encoding='utf-8'), 'MAX_SELECTED_DOCUMENTS')
        self.assertEqual(client, knowledge.MAX_SELECTED_DOCUMENTS,
                         '界面允许勾选的文件数与服务端 document_selection 的上限不一致')

    # ── 变异：证明上面的解析真的在读源码，而不是返回写死的值 ──────────────

    def test_the_parsers_are_not_vacuous(self):
        baseline_suffixes = parse_allowed_suffixes(self.source)
        baseline_sizes = parse_size_limits(self.source)
        baseline_concurrency = parse_number(self.source, 'MAX_CONCURRENT_UPLOADS')

        mutated = self.source.replace("'.pdf': 32 * MIB", "'.pdf': 64 * MIB", 1)
        self.assertNotEqual(mutated, self.source, '变异没有生效，判据失去意义')
        self.assertNotEqual(parse_size_limits(mutated), baseline_sizes,
                            '改掉一个上限后解析结果没变：这个判据在空转')
        self.assertEqual(parse_size_limits(mutated)['.pdf'], 64 * MIB)

        mutated = self.source.replace("'.xlsx',", '', 1)
        self.assertNotEqual(parse_allowed_suffixes(mutated), baseline_suffixes,
                            '删掉一个后缀后解析结果没变：这个判据在空转')

        mutated = re.sub(r'MAX_CONCURRENT_UPLOADS\s*=\s*\d+', 'MAX_CONCURRENT_UPLOADS = 9',
                         self.source)
        self.assertEqual(parse_number(mutated, 'MAX_CONCURRENT_UPLOADS'), 9)
        self.assertGreater(parse_number(mutated, 'MAX_CONCURRENT_UPLOADS'), baseline_concurrency)


if __name__ == '__main__':
    unittest.main()
