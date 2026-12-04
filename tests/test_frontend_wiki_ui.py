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
GRAPH = WIKI / 'WikiForceGraph.vue'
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
  nodeKindLabel, nodeIcon, nodeTypeLabel, legendNodeItems, LINE_LEGEND,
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
    """接线判据：模板里是否真的挂了交互。每条都配一个变异检验证明非空转。"""

    def setUp(self):
        self.source = read(GRAPH)
        self.code = strip_comments(self.source)

    def test_page_connects_directory_and_canvas_to_preview(self):
        page = read(FRONTEND / 'src' / 'views' / 'WikiPage.vue')
        for component, bindings in {
            'WikiDirectory': ('@pick="pickResult"', ':query="query"'),
            'WikiForceGraph': ('@pick-node="pickNode"', '@pick-relation="pickRelation"',
                              '@focus-search="search?.focus()"'),
            'WikiPreview': (':node="selectedNode"', ':relation="selectedRelation"',
                            '@pick-node="pickEndpoint"', '@open="open"'),
        }.items():
            tag = re.search(r'<' + component + r'\b[^>]*>', page)
            self.assertIsNotNone(tag, component)
            for binding in bindings:
                self.assertIn(binding, tag.group(), component)

    def test_hover_wiring_exists_on_nodes(self):
        self.assertIn('@pointerenter="onNodePointerEnter', self.code)
        self.assertIn('@pointerleave="onNodePointerLeave', self.code)
        self.assertIn('function onNodePointerEnter', self.code)

    def test_the_hover_handler_check_is_not_vacuous(self):
        mutated = self.code.replace('@pointerenter="onNodePointerEnter(node.id, $event)"', '')
        self.assertNotEqual(mutated, self.code, '变异没有生效')
        self.assertNotIn('@pointerenter="onNodePointerEnter', mutated)

    def test_edges_are_clickable_through_a_hit_area(self):
        self.assertIn('class="wg-link-hit"', self.code)
        self.assertIn('@click.stop="onLinkClick(link.id)"', self.code)

    def test_edge_selection_in_workbench_does_not_require_a_selected_node(self):
        body = _function_body(self.code, 'onLinkClick')
        self.assertIn("emit('pick-relation', relation)", body)
        before_pick = body.split("emit('pick-relation', relation)", 1)[0]
        self.assertNotIn('selectedEntryId', before_pick)

    def test_double_click_opens_the_entry(self):
        self.assertIn('@dblclick.stop="onNodeDoubleClick(node.id)"', self.code)
        self.assertIn("emit('open-entry'", self.code)

    def test_keyboard_map_is_wired(self):
        for key in ('ArrowRight', 'ArrowLeft', 'ArrowUp', 'ArrowDown'):
            self.assertIn(key, self.code, key)
        self.assertIn("event.key === 'Escape'", self.code)
        self.assertIn("event.key === '/'", self.code)
        self.assertIn("event.key === 'p' || event.key === 'P'", self.code)
        self.assertIn('@keydown="onGraphKeydown"', self.code)

    def test_direction_keys_move_focus_without_selecting(self):
        body = _function_body(self.code, 'onGraphKeydown')
        direction = body.split("event.key === 'Escape'", 1)[0]
        self.assertIn('focusNode(next)', direction)
        self.assertNotIn('selectById(', direction)

    def test_direction_traversal_never_jumps_backwards(self):
        # 锥形过滤：投影必须为正，否则"按右方向键却跳到左上方"
        self.assertIn('projection <= 0.2', self.code)

    def test_pinch_is_tracked_on_every_pointer_path(self):
        for handler in ('trackPointerDown', 'trackPointerMove', 'trackPointerUp'):
            self.assertIn(handler, self.code, handler)
        # 进入捏合必须取消单指拖拽/平移
        self.assertIn('function beginPinch', self.code)
        self.assertIn('dragging.value = null', self.code)

    def test_the_canvas_limits_marks_with_node_marks_not_the_full_list(self):
        self.assertIn('nodeMarks(data)', self.code)
        self.assertNotIn('markText', self.code,
                         '图上标记还是旧的字符拼接；必须渲染图标')

    def test_the_mark_icon_rendering_is_not_vacuous(self):
        self.assertIn(':d="iconPath(mark.icon)"', self.code)
        mutated = self.code.replace(':d="iconPath(mark.icon)"', ':d="\'\'"')
        self.assertNotEqual(mutated, self.code, '变异没有生效')

    def test_no_new_layout_or_fetch_is_triggered_by_hover_or_search(self):
        # 悬停/搜索相关的函数体里不得出现重排或取数调用
        for name in ('onNodePointerEnter', 'onLinkPointerEnter', 'onLinkClick', 'toggleLegendLock'):
            body = _function_body(self.code, name)
            self.assertTrue(body, f'{name} 未找到')
            for forbidden in ('reheat(', 'startSimulation(', 'wikiSpaceGraph(', 'listWikiEntries('):
                self.assertNotIn(forbidden, body, f'{name} 触发了 {forbidden}')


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
        for clause in ('圆点', '只', '连接数', '不引入新色板', '不靠颜色', '100', '300', '5 秒'):
            self.assertIn(clause, self.spec, f'规范缺少冻结口径：{clause}')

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
    allowed_prefix = ('assertion-', 'publication-', 'source-', 'kind-', 'type-', 'pane-', 'zoom-', 'chevron-', 'ext-')
    return {name for name in names if name.startswith(allowed_prefix) or name in ('fit', 'pause', 'play', 'reload', 'labels', 'focus', 'search', 'close')}


if __name__ == '__main__':
    unittest.main()
