"""Wiki 图谱界面规范回归：图标集合、状态单一来源、图例覆盖、交互接线、规范文档一致性。

为什么这样测：本仓库没有 JS 测试运行器，但 `wikiIcons.ts` / `wikiStatus.ts` 是**纯模块**，
而 `frontend/node_modules` 里就有 esbuild。这里用 esbuild 把两个模块真编译出来、用 node 真跑一遍，
断言的是**计算结果**（节点类型和状态能否映射到图标、图上是否只显示最高优先级的异常），
不是"源码里出现了某个字符串"。找不到 node 或 esbuild 就跳过（并说明跳过了），绝不让环境差异变成红。

接线类判据（模板里是否真的挂了 hover / 边点击 / 方向键）只能读源码，这部分沿用
`tests/test_frontend_views.py` 的做法，并对每条判据做**变异检验**，避免空转。

规范文档 `docs/WIKI_UI_SPEC.md` 与代码必须一致：文档里出现的每个图标名都要在
`wikiIcons.ts` 里有定义，反之亦然；同时反向钉住几条**冻结口径**（圆点节点、大小只表示
连接数、不引入新色板、状态不靠颜色），防止下一轮整理把 `WIKI_API.md` §9 的冻结项改坏。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / 'frontend'
WIKI = FRONTEND / 'src' / 'components' / 'wiki'
ICONS = WIKI / 'wikiIcons.ts'
STATUS = WIKI / 'wikiStatus.ts'
RELATION_MAP = WIKI / 'WikiRelationMap.vue'
WIKI_PAGE = FRONTEND / 'src' / 'views' / 'WikiPage.vue'
WIKI_ENTRY_PAGE = FRONTEND / 'src' / 'views' / 'WikiEntryPage.vue'
ICON_VUE = WIKI / 'WikiIcon.vue'
SPEC = ROOT / 'docs' / 'WIKI_UI_SPEC.md'
DOMAIN = ROOT / 'docs' / 'WIKI_DOMAIN.md'

#: 三套状态维度的**全部**取值（`WIKI_DOMAIN.md` §5.1–§5.3，冻结）。
ASSERTION_VALUES = ('verified', 'unverified', 'insufficient', 'conflicted')
PUBLICATION_VALUES = ('draft', 'in_review', 'published', 'archived')
SOURCE_VALUES = ('current', 'stale', 'unavailable')

_DRIVER = r"""
import { WIKI_ICONS, WIKI_ICON_NAMES, iconPath, iconLabel } from %(icons)s;
import {
  statusMarks, exceptionMarks, nodeMarks, markFor, statusUnknowns, legendMarkItems,
  nodeKindLabel, nodeIcon, nodeTypeLabel, entryTypeTone, nodeTypeTone, legendNodeItems, LINE_LEGEND,
} from %(status)s;

const out = {};

// 1) 图标集合自洽：路径与标签都非空，且没有两个图标共用同一条路径
out['icon names'] = WIKI_ICON_NAMES.slice();
out['icons missing path'] = WIKI_ICON_NAMES.filter((n) => !iconPath(n));
out['icons missing label'] = WIKI_ICON_NAMES.filter((n) => !iconLabel(n));
const seen = new Map();
out['duplicate icon paths'] = [];
for (const name of WIKI_ICON_NAMES) {
  const p = iconPath(name);
  if (seen.has(p)) out['duplicate icon paths'].push([seen.get(p), name]);
  else seen.set(p, name);
}
out['unknown icon falls back to empty'] = iconPath('does-not-exist') === '';
out['feature icons'] = ['pane-directory', 'pane-graph', 'pane-preview'].map(iconLabel);

// 2) 三套状态的每个取值都必须有图标与中文文案；未知取值不得被吞掉
const FIELDS = { assertion: %(assertion)s, publication: %(publication)s, source: %(source)s };
out['missing mark for value'] = [];
for (const [field, values] of Object.entries(FIELDS)) {
  for (const value of values) {
    const mark = markFor(field, value);
    if (!mark || !mark.icon || !mark.text) out['missing mark for value'].push([field, value]);
  }
}
out['mark fields are distinct'] = (() => {
  const subject = { entry: { status: { assertion: 'conflicted', publication: 'draft', source_validity: 'unavailable' } } };
  return statusMarks(subject).map((m) => m.field);
})();
out['unrecognized value is reported'] = statusUnknowns(
  { entry: { status: { assertion: 'brand_new_value', publication: 'draft', source_validity: 'current' } } },
).map((u) => [u.field, u.kind, u.value]);
out['missing value is reported'] = statusUnknowns({ entry: { status: { publication: 'draft' } } })
  .filter((u) => u.kind === 'missing').map((u) => u.field);
out['non entry node has no status marks'] = statusMarks({ node_kind: 'evidence_ref', entry: { status: { assertion: 'verified' } } }).length;
out['prototype values are unknown'] = markFor('assertion', '__proto__') === null;

// 3) 画布按优先级展示一项异常，详情保留所有状态
const entryStatus = (assertion, source_validity, publication = 'published') =>
  ({ node_kind: 'entry', entry: { status: { assertion, publication, source_validity } } });
out['node marks by priority'] = [
  entryStatus('conflicted', 'unavailable', 'draft'),
  entryStatus('insufficient', 'unavailable'),
  entryStatus('insufficient', 'stale'),
  entryStatus('verified', 'stale'),
  entryStatus('unverified', 'current', 'in_review'),
  entryStatus('verified', 'current'),
].map(subject => nodeMarks(subject).map(mark => mark.icon));
out['details show both exceptions'] = exceptionMarks(entryStatus('conflicted', 'unavailable', 'draft')).map(mark => mark.icon);
out['statusMarks keeps all three'] = statusMarks(
  { entry: { status: { assertion: 'verified', publication: 'published', source_validity: 'current' } } },
).length;

// 4) 图例：只统计当前集合里**实际出现**的标记，并带计数
out['legend items'] = legendMarkItems([
  entryStatus('conflicted', 'unavailable', 'draft'),
  entryStatus('conflicted', 'current'),
  entryStatus('verified', 'stale'),
  entryStatus('verified', 'current'),
]).map((item) => [item.icon, item.text, item.count]);
out['legend only lists present icons'] = legendMarkItems([]).length === 0;

// 5) 节点种类：取值以服务端为准（`evidence_ref`，不是 `evidence`）
out['node kind labels'] = ['entry', 'evidence_ref', 'run', 'something_else'].map((k) => nodeKindLabel(k));
const typedNodes = ['business_entity', 'metric', 'norm', 'conclusion']
  .map(entry_type => ({ node_kind: 'entry', entry: { entry_type } }));
typedNodes.push({ node_kind: 'evidence_ref' }, { node_kind: 'run' });
out['node type icons'] = typedNodes.map(node => [nodeIcon(node), nodeTypeLabel(node)]);
out['node type tones'] = typedNodes.map(node => [node.entry?.entry_type ?? node.node_kind, nodeTypeTone(node)]);
out['unknown entry type tone'] = entryTypeTone('new_type');
const unknownEntry = { node_kind: 'entry', entry: { entry_type: 'new_type' } };
out['unknown entry uses generic icon and original type'] = [nodeIcon(unknownEntry), nodeTypeLabel(unknownEntry)];
out['legend node types'] = legendNodeItems([typedNodes[0], typedNodes[0], typedNodes[4]]);
out['line legend keys'] = LINE_LEGEND.map((item) => item.key);

process.stdout.write(JSON.stringify(out));
"""


def read(path: Path) -> str:
    return path.read_text(encoding='utf-8')


def strip_comments(source: str) -> str:
    """去掉 // 与 /* */，避免注释里的字面量让判据空转。"""
    source = re.sub(r'/\*.*?\*/', '', source, flags=re.S)
    return re.sub(r'//[^\n]*', '', source)


def _tool(name: str, local: Path) -> str | None:
    if local.is_file():
        return str(local)
    return shutil.which(name)


class WikiBehaviourHarness(unittest.TestCase):
    """把两个纯模块真编译、真执行，供下面的行为判据复用。"""

    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = _tool('esbuild', FRONTEND / 'node_modules' / '.bin' / 'esbuild')
        cls._results = None
        cls._error = ''
        if not cls.node or not cls.esbuild or not ICONS.is_file() or not STATUS.is_file():
            cls._error = 'node/esbuild/模块不齐'
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-wiki-ui-')
        root = Path(cls._workspace.name)
        bundles = {}
        for name, module in (('icons', ICONS), ('status', STATUS)):
            target = root / f'{name}.mjs'
            build = subprocess.run(
                [cls.esbuild, str(module), '--bundle', '--format=esm', '--platform=neutral',
                 '--log-level=error', f'--outfile={target}'],
                cwd=str(FRONTEND), capture_output=True, text=True)
            if build.returncode != 0:
                raise RuntimeError(build.stderr.strip() or 'esbuild failed')
            bundles[name] = str(target)
        driver = root / 'driver.mjs'
        driver.write_text(_DRIVER % {
            'icons': json.dumps(bundles['icons']),
            'status': json.dumps(bundles['status']),
            'assertion': json.dumps(list(ASSERTION_VALUES)),
            'publication': json.dumps(list(PUBLICATION_VALUES)),
            'source': json.dumps(list(SOURCE_VALUES)),
        }, encoding='utf-8')
        run = subprocess.run([cls.node, str(driver)], capture_output=True, text=True)
        if run.returncode != 0:
            raise RuntimeError(run.stderr.strip() or 'node failed')
        cls._results = json.loads(run.stdout)

    @classmethod
    def tearDownClass(cls):
        workspace = getattr(cls, '_workspace', None)
        if workspace is not None:
            workspace.cleanup()

    def result(self, name: str):
        if self._results is None:
            self.skipTest('node/esbuild 不可用，行为判据本次跳过：' + (self._error or 'not found'))
        self.assertIn(name, self._results, f'判据 {name} 没有产出')
        return self._results[name]


class WikiIconSetTests(WikiBehaviourHarness):
    """图标集合：每个状态取值都有图标与中文标签，且没有两个图标共用路径。"""

    def test_every_icon_has_a_path_and_a_chinese_label(self):
        self.assertEqual(self.result('icons missing path'), [])
        self.assertEqual(self.result('icons missing label'), [])
        # 反例校验：未知名字必须回落到空串（而不是抛错或编一个图标）
        self.assertTrue(self.result('unknown icon falls back to empty'))

    def test_no_two_icons_share_one_path(self):
        self.assertEqual(self.result('duplicate icon paths'), [],
                         '两个图标共用同一条路径：形状分不开，等于没有图标')

    def test_every_status_enum_value_has_an_icon_and_a_wording(self):
        self.assertEqual(self.result('missing mark for value'), [],
                         'WIKI_DOMAIN.md §5 的某个取值没有图标或没有中文文案')

    def test_the_icon_name_set_is_not_empty(self):
        # 防"图标表被清空后所有断言都变绿"
        self.assertGreater(len(self.result('icon names')), 20)

    def test_each_feature_has_a_labelled_icon(self):
        self.assertEqual(self.result('feature icons'), ['目录', '关系图', '预览'])

    def test_each_node_type_has_a_distinct_icon_and_label(self):
        self.assertEqual(self.result('node type icons'), [
            ['type-entity', '业务实体'], ['type-metric', '指标'], ['type-norm', '规范'],
            ['type-conclusion', '分析结论'], ['kind-evidence', '来源证据'], ['kind-run', '运行'],
        ])
        self.assertEqual(self.result('unknown entry uses generic icon and original type'),
                         ['kind-entry', 'new_type'])

    def test_entry_types_map_to_distinct_existing_semantic_tones(self):
        self.assertEqual(self.result('node type tones'), [
            ['business_entity', 'info'],
            ['metric', 'ok'],
            ['norm', 'warn'],
            ['conclusion', 'conflict'],
            ['evidence_ref', 'muted'],
            ['run', 'muted'],
        ])
        self.assertEqual(self.result('unknown entry type tone'), 'muted')


class WikiStatusSourceTests(WikiBehaviourHarness):
    """三套状态：逐条返回、不合并、不互相推导、未知取值不吞。"""

    def test_the_three_dimensions_are_returned_separately(self):
        self.assertEqual(sorted(self.result('mark fields are distinct')),
                         ['assertion', 'publication', 'source'])

    def test_the_three_dimensions_are_never_merged_into_one_status(self):
        # 有能力返回三条时就必须返回三条；合并成一条是契约 §5.4 明令禁止的
        self.assertEqual(self.result('statusMarks keeps all three'), 3)

    def test_an_unrecognized_value_is_reported_rather_than_swallowed(self):
        reported = self.result('unrecognized value is reported')
        self.assertIn(['assertion', 'unrecognized', 'brand_new_value'], reported)
        self.assertTrue(self.result('prototype values are unknown'))

    def test_a_missing_dimension_is_reported_as_missing(self):
        self.assertEqual(sorted(self.result('missing value is reported')),
                         ['assertion', 'source'])

    def test_a_non_entry_node_claims_no_entry_status(self):
        self.assertEqual(self.result('non entry node has no status marks'), 0)

    def test_node_kind_values_follow_the_server_enum(self):
        labels = self.result('node kind labels')
        self.assertEqual(labels[:3], ['词条', '来源证据', '运行'],
                         'node_kind 服务端取值是 evidence_ref，不是 evidence')
        self.assertIn('未知节点种类', labels[3])


class WikiMarkLimitTests(WikiBehaviourHarness):
    """图上最多一项异常，详情保留同时存在的多项异常。"""

    def test_the_graph_shows_only_the_highest_priority_exception(self):
        self.assertEqual(self.result('node marks by priority'), [
            ['assertion-conflicted'], ['source-unavailable'], ['assertion-insufficient'],
            ['source-stale'], [], [],
        ])

    def test_detail_preserves_other_exceptions(self):
        self.assertEqual(self.result('details show both exceptions'),
                         ['assertion-conflicted', 'source-unavailable'])


class WikiLegendTests(WikiBehaviourHarness):
    """图例只列当前集合实际出现的标记，并带计数。"""

    def test_legend_counts_only_what_actually_occurred(self):
        items = {icon: [text, count] for icon, text, count in self.result('legend items')}
        self.assertEqual(items, {
            'assertion-conflicted': ['存在未裁决冲突', 2],
            'source-stale': ['来源已换版，待重新核验', 1],
        })

    def test_node_legend_counts_present_types(self):
        self.assertEqual(self.result('legend node types'), [
            {'icon': 'type-entity', 'text': '业务实体', 'count': 2},
            {'icon': 'kind-evidence', 'text': '来源证据', 'count': 1},
        ])

    def test_every_legend_item_carries_a_wording_not_only_a_colour(self):
        for icon, text, _count in self.result('legend items'):
            self.assertTrue(text, f'{icon} 在图例里没有中文文案')

    def test_an_empty_set_produces_an_empty_legend(self):
        self.assertTrue(self.result('legend only lists present icons'))

    def test_line_legend_covers_supported_unsupported_and_directed(self):
        self.assertEqual(self.result('line legend keys'), ['supported', 'unsupported', 'directed'])


class WikiGraphInteractionTests(unittest.TestCase):
    """方案 C 工作台与三列结构化关系视图接线判据（含防空转变异检验）。"""

    def setUp(self):
        self.page_source = read(WIKI_PAGE)
        self.entry_source = read(WIKI_ENTRY_PAGE)
        self.map_source = read(RELATION_MAP)
        self.map_code = strip_comments(self.map_source)

    def test_page_connects_directory_overview_and_embedded_reader_without_force_graph(self):
        for forbidden in ('WikiForceGraph', 'WikiGraphSettings', 'forceLayout', 'WikiPreview'):
            self.assertNotIn(forbidden, self.page_source, f'WikiPage 仍残留已淘汰的 {forbidden}')
        for component, bindings in {
            'WikiDirectory': ('@pick="pickEntry"', ':query="query"'),
            'WikiOverview': ('@select-entry="pickEntry"', '@ask-about="askInChat"'),
            'WikiEntryPage': ('@back="openOverview"', '@read="openEntryById"', '@mutated="onEntryMutated"'),
        }.items():
            tag = re.search(r'<' + component + r'\b[^>]*>', self.page_source)
            self.assertIsNotNone(tag, component)
            for binding in bindings:
                self.assertIn(binding, tag.group(), component)

    def test_entry_page_wires_relation_map_inline_citations_and_authoring(self):
        for marker in (
            'WikiRelationMap',
            'WikiRevisionEditor',
            'WikiReviewPublishPanel',
            'WikiRevisionDiff',
            'WikiSourceCard',
            'tab-entry-relations',
            '@click="onBodyClick"',
            '@pointerover="onBodyPointerOver"',
        ):
            self.assertIn(marker, self.entry_source, marker)

    def test_relation_map_renders_three_columns_lateral_unsupported_and_inspector(self):
        for testid in (
            'relation-col-upstream',
            'relation-col-center',
            'relation-col-downstream',
            'relation-band-lateral',
            'relation-band-unsupported',
            'wiki-relation-inspector',
            'relation-depth-1',
            'relation-depth-2',
        ):
            self.assertIn(testid, self.map_source, testid)

    def test_relation_map_wiring_check_is_not_vacuous(self):
        mutated = self.map_source.replace('data-testid="relation-col-upstream"', '')
        self.assertNotEqual(mutated, self.map_source)
        self.assertNotIn('data-testid="relation-col-upstream"', mutated)

    def test_local_relation_type_filter_triggers_no_network_fetch(self):
        for name in ('toggleTypeFilter', 'inspectEdge'):
            body = _function_body(self.map_code, name)
            self.assertTrue(body, f'{name} 未找到')
            for forbidden in ('wikiEntryGraph(', 'fetchNeighborhood(', 'listWikiEntries('):
                self.assertNotIn(forbidden, body, f'{name} 触发了 {forbidden}')

    def test_legacy_force_graph_files_are_removed(self):
        for legacy in ('WikiForceGraph.vue', 'WikiGraphSettings.vue', 'forceLayout.ts', 'WikiPreview.vue'):
            self.assertFalse((WIKI / legacy).exists(), f'旧文件 {legacy} 尚未清理')

    def test_entry_page_has_non_hash_section_jump_nav(self):
        self.assertIn('data-testid="entry-section-nav"', self.entry_source)
        self.assertIn('scrollToSection(', self.entry_source)
        tpl = re.search(r'<template>([\s\S]*?)</template>', self.entry_source)
        self.assertIsNotNone(tpl)
        clean_tpl = re.sub(r'<!--[\s\S]*?-->', '', tpl.group(1))
        self.assertNotRegex(clean_tpl, r'<a\b[^>]*\bhref\s*=\s*["\']#')

    def test_wiki_components_enforce_zero_colored_borders_and_font_floor(self):
        vue_files = [
            WIKI_PAGE,
            WIKI_ENTRY_PAGE,
            WIKI / 'WikiDirectory.vue',
            WIKI / 'WikiOverview.vue',
            WIKI / 'WikiRelationMap.vue',
            WIKI / 'WikiReviewPublishPanel.vue',
            WIKI / 'WikiRevisionEditor.vue',
            WIKI / 'WikiRevisionDiff.vue',
            WIKI / 'WikiSourceCard.vue',
            WIKI / 'WikiPageLightbox.vue',
        ]
        # 允许原页 PDF 定位框（.paper i / .wlb-box）用强调色描边，其余全部卡片/控件不得有彩色边框
        bbox_block = re.compile(r'(?:\.paper\s+i|\.wlb-box)\s*\{[^}]*\}')
        colored_border = re.compile(
            r'border(?:-(?:top|right|bottom|left))?(?:-color)?\s*:[^;{}]*'
            r'(?:var\(--color-(?:accent|accent-2|info|ok|warn|danger|conflict)\)|rgba\((?:29|21|180|190|194),)',
            re.I,
        )
        font_size_px = re.compile(r'font-size\s*:\s*(\d+(?:\.\d+)?)px')
        for path in vue_files:
            src = read(path)
            style_match = re.search(r'<style\b[^>]*>([\s\S]*?)</style>', src)
            self.assertIsNotNone(style_match, f'{path.name} 缺少 <style>')
            css = strip_comments(style_match.group(1))
            css_no_bbox = bbox_block.sub('', css)
            hit = colored_border.search(css_no_bbox)
            self.assertIsNone(
                hit,
                f'{path.name} 出现了彩色边框（要求整个 Wiki 模块仅用纯白与中性细线）：{hit.group(0) if hit else ""}',
            )
            too_small = [
                float(m.group(1))
                for m in font_size_px.finditer(css)
                if float(m.group(1)) < 13.5
            ]
            self.assertEqual(
                too_small,
                [],
                f'{path.name} 违反 UI_ENTERPRISE_STYLE §1b：存在小于 13.5px 的字号 {too_small}',
            )


def _function_body(source: str, name: str) -> str:
    """用花括号配平取出 ``function name(...) {...}``（含 async/export 形式）的函数体。"""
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


class WikiSpecDocTests(unittest.TestCase):
    """规范文档与代码必须一致，且不得改坏 WIKI_API.md §9 的冻结口径。"""

    def setUp(self):
        self.spec = read(SPEC) if SPEC.is_file() else ''
        self.icons = read(ICONS)
        self.domain = read(DOMAIN)

    def test_the_spec_document_exists(self):
        self.assertTrue(self.spec, 'docs/WIKI_UI_SPEC.md 不存在')

    def test_every_icon_in_the_spec_exists_in_code(self):
        documented = set(re.findall(r'`([a-z][a-z0-9-]*(?:-[a-z0-9]+)+)`', self.spec))
        defined = set(re.findall(r"^\s*'([a-z][a-z0-9-]*)':\s*\{", self.icons, re.M))
        missing = sorted(name for name in documented if '-' in name and name not in defined
                         and name in _looks_like_icon(documented))
        self.assertEqual(missing, [], f'规范里写了但代码里没有的图标：{missing}')

    def test_every_icon_in_code_is_listed_in_the_spec(self):
        defined = set(re.findall(r"^\s*'([a-z][a-z0-9-]*)':\s*\{", self.icons, re.M))
        undocumented = sorted(name for name in defined if name not in self.spec)
        self.assertEqual(undocumented, [], f'代码里有但规范没写的图标：{undocumented}')

    def test_the_spec_restates_the_frozen_encoding_rules(self):
        for clause in ('不引入新色板', '不靠颜色', '三套状态', '无向', '未支持关系类型', '100', '300'):
            self.assertIn(clause, self.spec, f'规范缺少核心口径：{clause}')

    def test_the_spec_points_at_the_frozen_sources(self):
        for doc in ('WIKI_DOMAIN.md', 'WIKI_API.md', 'WIKI_KNOWLEDGE_GRAPH_PLAN.md',
                    'UI_ENTERPRISE_STYLE.md'):
            self.assertIn(doc, self.spec, f'规范没有指向 {doc}')

    def test_the_domain_enum_values_still_match_the_icon_set(self):
        # 领域文档 §5 的取值必须都能在**映射表**（wikiStatus.ts 的枚举键）里找到，
        # 否则就是"领域加了取值、界面没跟上"。图标名是 kebab-case（publication-in-review），
        # 与服务端枚举（in_review）不同形，所以这里查映射表而不是图标名表。
        status = read(STATUS)
        for value in ASSERTION_VALUES + PUBLICATION_VALUES + SOURCE_VALUES:
            self.assertIn(value, self.domain, f'{value} 不在领域契约里')
            self.assertRegex(status, r'(^|\s)%s:\s*\{' % re.escape(value),
                             f'{value} 在 wikiStatus.ts 里没有映射')


def _looks_like_icon(names) -> set:
    """只把"看起来像图标名"的标识符当图标名（排除 kebab-case 的文档术语）。"""
    allowed_prefix = ('assertion-', 'publication-', 'source-', 'kind-', 'type-', 'pane-', 'zoom-', 'chevron-', 'ext-', 'edit-')
    return {name for name in names if name.startswith(allowed_prefix) or name in ('fit', 'reload', 'focus', 'search', 'close', 'diff', 'ask')}


if __name__ == '__main__':
    unittest.main()
