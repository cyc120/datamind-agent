"""Wiki 交互增强纯逻辑回归（esbuild + node 真执行）。

覆盖 Phase 1–4 新增的四个无依赖纯逻辑模块：
1. `wikiCitationMarker.ts`：行内 `[n]` 精确映射与摘录诚实降级；
2. `revisionDiff.ts`：正文行级 LCS 差异、主张结构化对比、引用集合增删；
3. `wikiMutationPayload.ts`：修订载荷构造（剥离旧 `assertion_id`、256 KiB 体积限制、
   过滤未支持关系、`wiki_derived` 去 `raw_type`）、复核六项校验与发布前置清单；
4. `wikiFollowUp.ts`：冲突/过期/常规追问草稿生成、安全关键词高亮切分与时间窗口换算。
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
WIKI_DIR = FRONTEND / 'src' / 'components' / 'wiki'

MODULES = {
    'citation': WIKI_DIR / 'wikiCitationMarker.ts',
    'diff': WIKI_DIR / 'revisionDiff.ts',
    'mutation': WIKI_DIR / 'wikiMutationPayload.ts',
    'followup': WIKI_DIR / 'wikiFollowUp.ts',
    'relLayout': WIKI_DIR / 'wikiRelationLayout.ts',
}

_DRIVER = r"""
import { normalizeMarker, resolveMarkerCitation, citationPreviewExcerpt } from %(citation)s;
import { diffMarkdownLines, diffAssertions, diffCitations } from %(diff)s;
import {
  buildRevisionPayload, editableAssertionsFrom, validateReviewPayload, publicationChecklist,
} from %(mutation)s;
import {
  wikiFollowUpLabel, buildWikiFollowUpPrompt, highlightTextParts, updatedSinceIso,
} from %(followup)s;
import { buildStructuredRelationMap } from %(relLayout)s;

const out = {};

// 1) wikiCitationMarker
const citations = [
  { marker: '[1]', evidence_ref_id: 'wev-111' },
  { marker: '[2]', evidence_ref_id: 'wev-222' },
];
const evidence = [
  { evidence_ref_id: 'wev-111', source_ref: 'doc-A', excerpt: '温度应保持在 870℃ 以内。', source_validity: 'current' },
  { evidence_ref_id: 'wev-222', source_ref: 'doc-B', excerpt_withheld: true, source_validity: 'current' },
];
out.markers = {
  valid: normalizeMarker(' [1] '),
  invalidZero: normalizeMarker('[0]'),
  invalidText: normalizeMarker('见 [1]'),
  hit1: resolveMarkerCitation('[1]', citations, evidence),
  hitMissing: resolveMarkerCitation('[9]', citations, evidence),
  excerptOk: citationPreviewExcerpt(resolveMarkerCitation('[1]', citations, evidence)),
  excerptWithheld: citationPreviewExcerpt(resolveMarkerCitation('[2]', citations, evidence)),
  excerptUnloaded: citationPreviewExcerpt({ marker: '[3]', evidenceRefId: 'wev-333', evidence: null }),
};

// 2) revisionDiff
out.diffLines = diffMarkdownLines('第一行\n旧温度 860\n末行', '第一行\n新温度 870\n补充说明\n末行');
out.diffAssertions = diffAssertions(
  [
    { assertion_id: 'wassert-1', comparison_key: 'ck-1', metric: 'holding_temperature', raw_value: '860', raw_unit: 'degC', verification: { status: 'verified' } },
    { assertion_id: 'wassert-2', comparison_key: 'ck-2', metric: 'pressure', raw_value: '2.0', raw_unit: 'MPa', verification: { status: 'verified' } },
  ],
  [
    { assertion_id: 'wassert-3', comparison_key: 'ck-1', metric: 'holding_temperature', raw_value: '870', raw_unit: 'degC', verification: { status: 'unverified' } },
    { assertion_id: 'wassert-4', comparison_key: 'ck-3', metric: 'duration', raw_value: '30', raw_unit: 'min', verification: { status: 'unverified' } },
  ],
);
out.diffCitations = diffCitations(
  [{ evidence_ref_id: 'wev-1' }, { evidence_ref_id: 'wev-2' }],
  [{ evidence_ref_id: 'wev-2' }, { evidence_ref_id: 'wev-3' }],
);

// 3) wikiMutationPayload
const drafts = editableAssertionsFrom([
  {
    assertion_id: 'wassert-old-id',
    metric: 'holding_temperature',
    entity_key: { part_id: 'A102' },
    raw_value: '870',
    raw_unit: 'degC',
    evidence_refs: ['wev-111'],
  },
]);
const builtOk = buildRevisionPayload({
  requestId: 'rev-test-1',
  baseRevisionId: 'wrev-001',
  title: '设备 A102 温度规范',
  bodyMarkdown: '正文内容 [1]',
  changeNote: '核对温度上限',
  citations: [{ marker: '[1]', evidence_ref_id: 'wev-111' }],
  assertions: drafts,
  relations: [
    { relation_id: 'wrel-1', src: 'wiki-1', dst: 'wiki-2', relation_type: 'supports', origin: 'projected', raw_type: 'supports', supported: true },
    { relation_id: 'wrel-2', src: 'wiki-1', dst: 'wiki-3', relation_type: 'measures', origin: 'wiki_derived', raw_type: 'should_strip', supported: true },
    { relation_id: 'wrel-3', src: 'wiki-1', dst: 'wiki-4', relation_type: 'custom_unknown', supported: false },
  ],
});
const builtTooLarge = buildRevisionPayload({
  baseRevisionId: null,
  title: '超长测试',
  bodyMarkdown: 'a'.repeat(270000),
  citations: [],
  assertions: [],
  relations: [],
});
const builtBadUnit = buildRevisionPayload({
  baseRevisionId: null,
  title: '缺值测试',
  bodyMarkdown: 'ok',
  citations: [],
  assertions: [{
    metric: 'temp',
    entity_key: { part: 'A' },
    raw_value: '',
    raw_unit: 'degC',
    normalized_value: '',
    normalized_unit: '',
    time_scope: null,
    applicability: null,
    record_scope: null,
    statistic: null,
    evidence_refs: [],
  }],
  relations: [],
});
out.mutation = {
  builtOk,
  hasOldAssertionId: builtOk.payload && 'assertion_id' in builtOk.payload.assertions[0],
  derivedHasRawType: builtOk.payload && 'raw_type' in builtOk.payload.relations[1],
  tooLargeErrors: builtTooLarge.errors,
  badUnitErrors: builtBadUnit.errors,
  reviewVerifiedMissing: validateReviewPayload({
    request_id: 'r1',
    revision_id: 'wrev-1',
    expected_head_revision_id: null,
    action: 'approve_facts',
    scope: { full_revision: true, assertion_ids: [] },
    verdict: { assertion: 'verified' },
    basis: { method: 'human_review', coverage: '', rule_version: '' },
  }),
  reviewVerifiedOk: validateReviewPayload({
    request_id: 'r2',
    revision_id: 'wrev-1',
    expected_head_revision_id: null,
    action: 'approve_facts',
    scope: { full_revision: true, assertion_ids: [] },
    verdict: { assertion: 'verified' },
    basis: { method: 'human_review', coverage: 'A102 / temp', rule_version: 'v1' },
  }),
  checklistPending: publicationChecklist(
    { entry_id: 'wiki-1', confirmation: 'pending', head_revision_id: null, status: { publication: 'draft' } },
    { revision_id: 'wrev-1', assertions: [] },
    [],
  ),
  checklistConflictedReady: publicationChecklist(
    { entry_id: 'wiki-1', confirmation: 'confirmed', head_revision_id: null, status: { publication: 'in_review' } },
    { revision_id: 'wrev-1', assertions: [{ assertion_id: 'a1', verification: { status: 'conflicted' } }] },
    [{ review_event_id: 'wevt-1', action: 'submit_review' }],
  ),
};

// 4) wikiFollowUp
out.followup = {
  conflictLabel: wikiFollowUpLabel({ status: { assertion: 'conflicted', publication: 'published', source_validity: 'current' } }),
  staleLabel: wikiFollowUpLabel({ status: { assertion: 'verified', publication: 'published', source_validity: 'stale' } }),
  normalLabel: wikiFollowUpLabel({ status: { assertion: 'verified', publication: 'published', source_validity: 'current' } }),
  conflictPrompt: buildWikiFollowUpPrompt({
    entry: { title: '设备 A102', status: { assertion: 'conflicted', publication: 'published', source_validity: 'current' } },
    assertions: [{ assertion_id: 'a1', metric: 'holding_temperature', verification: { status: 'conflicted' } }],
  }),
  stalePrompt: buildWikiFollowUpPrompt({
    entry: { title: '设备 A102', status: { assertion: 'verified', publication: 'published', source_validity: 'stale' } },
  }),
  highlight: highlightTextParts('设备 A102 温度规范 A102', 'a102'),
  since24h: updatedSinceIso('24h', Date.UTC(2026, 11, 8, 12, 0, 0)) ?? null,
  sinceEmpty: updatedSinceIso('', Date.UTC(2026, 11, 8, 12, 0, 0)) ?? null,
};

// 5) wikiRelationLayout（三列结构化分类 + 互补对去重 + 无向独立带 + 未支持 + 2 跳挂载）
const relNodes = [
  { node_id: 'wiki-entity', node_kind: 'entry', entry: { entry_id: 'wiki-entity', entry_type: 'business_entity', title: '设备 A102', status: { publication: 'published', assertion: 'verified', source_validity: 'current' } } },
  { node_id: 'wiki-norm', node_kind: 'entry', entry: { entry_id: 'wiki-norm', entry_type: 'norm', title: '温度规范 V2', status: { publication: 'published', assertion: 'verified', source_validity: 'current' } } },
  { node_id: 'wiki-metric', node_kind: 'entry', entry: { entry_id: 'wiki-metric', entry_type: 'metric', title: '保温温度', status: { publication: 'published', assertion: 'verified', source_validity: 'current' } } },
  { node_id: 'wiki-concl', node_kind: 'entry', entry: { entry_id: 'wiki-concl', entry_type: 'conclusion', title: '批次 B004 超限结论', status: { publication: 'draft', assertion: 'conflicted', source_validity: 'current' } } },
  { node_id: 'wiki-other-entity', node_kind: 'entry', entry: { entry_id: 'wiki-other-entity', entry_type: 'business_entity', title: '疑似同物 A102-旧', status: { publication: 'draft', assertion: 'unverified', source_validity: 'current' } } },
  { node_id: 'wiki-norm-v3', node_kind: 'entry', entry: { entry_id: 'wiki-norm-v3', entry_type: 'norm', title: '温度规范 V3', status: { publication: 'published', assertion: 'verified', source_validity: 'current' } } },
  { node_id: 'wiki-mystery', node_kind: 'entry', entry: { entry_id: 'wiki-mystery', entry_type: 'business_entity', title: '未收录关系对端' } },
];
const relEdges = [
  // applies_to + scoped_by 互补双向对：应合并到左列同一张「温度规范 V2」卡片
  { relation_id: 'r1', src: 'wiki-norm', dst: 'wiki-entity', relation_type: 'applies_to', direction: 'directed', supported: true },
  { relation_id: 'r2', src: 'wiki-entity', dst: 'wiki-norm', relation_type: 'scoped_by', direction: 'directed', supported: true },
  // measures (entity -> metric) & about (conclusion -> entity)：均应落在右列「下游产出与影响」
  { relation_id: 'r3', src: 'wiki-entity', dst: 'wiki-metric', relation_type: 'measures', direction: 'directed', supported: true },
  { relation_id: 'r4', src: 'wiki-concl', dst: 'wiki-entity', relation_type: 'about', direction: 'directed', supported: true },
  // 无向对称关系：应落在底部 lateral 带
  { relation_id: 'r5', src: 'wiki-entity', dst: 'wiki-other-entity', relation_type: 'entity_match', direction: 'undirected', supported: true },
  // 未支持关系：应落在底部 unsupported 带
  { relation_id: 'r6', src: 'wiki-entity', dst: 'wiki-mystery', relation_type: null, raw_type: 'legacy_custom', direction: 'directed', supported: false },
  // 2 跳关系：norm-v3 supersedes norm（不与 center 直接相连，应挂在 norm 卡片的 secondHop 下）
  { relation_id: 'r7', src: 'wiki-norm-v3', dst: 'wiki-norm', relation_type: 'supersedes', direction: 'directed', supported: true },
];
const entityMap = buildStructuredRelationMap('wiki-entity', relNodes, relEdges);
const conclMap = buildStructuredRelationMap('wiki-concl', relNodes, [
  { relation_id: 'c1', src: 'wiki-concl', dst: 'wiki-entity', relation_type: 'about', direction: 'directed', supported: true },
  { relation_id: 'c2', src: 'wiki-concl', dst: 'wiki-norm', relation_type: 'justified_by', direction: 'directed', supported: true },
  { relation_id: 'c3', src: 'wiki-concl', dst: 'wiki-other-entity', relation_type: 'conflicts', direction: 'undirected', supported: true },
]);
out.relLayout = {
  entityUpstreamIds: entityMap.upstream.map((c) => c.nodeId),
  entityUpstreamTones: entityMap.upstream.map((c) => [c.nodeId, c.typeTone]),
  entityNormEdgeCount: entityMap.upstream.find((c) => c.nodeId === 'wiki-norm')?.edges.length ?? 0,
  entityNormSecondHop: entityMap.upstream.find((c) => c.nodeId === 'wiki-norm')?.secondHop.map((h) => h.nodeId) ?? [],
  entityNormSecondHopTones: entityMap.upstream.find((c) => c.nodeId === 'wiki-norm')?.secondHop.map((h) => h.typeTone) ?? [],
  entityDownstreamIds: entityMap.downstream.map((c) => c.nodeId).sort(),
  entityDownstreamTones: entityMap.downstream.map((c) => [c.nodeId, c.typeTone]).sort(),
  entityLateralIds: entityMap.lateral.map((c) => c.nodeId),
  entityUnsupportedIds: entityMap.unsupported.map((c) => c.nodeId),
  entitySecondHopCount: entityMap.secondHopNodeCount,
  conclUpstreamIds: conclMap.upstream.map((c) => c.nodeId).sort(),
  conclConflictFlag: conclMap.lateral[0]?.edges[0]?.isConflict ?? false,
};

process.stdout.write(JSON.stringify(out));
"""


def _tool(name: str, local: Path) -> str | None:
    if local.is_file():
        return str(local)
    return shutil.which(name)


class WikiInteractionsBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which('node')
        cls.esbuild = _tool('esbuild', FRONTEND / 'node_modules' / '.bin' / 'esbuild')
        cls._results = None
        cls._error = ''
        if not cls.node or not cls.esbuild or not all(p.is_file() for p in MODULES.values()):
            cls._error = 'node/esbuild/模块不齐'
            return
        cls._workspace = tempfile.TemporaryDirectory(prefix='dm-wiki-inter-')
        root = Path(cls._workspace.name)
        bundles = {}
        for key, source in MODULES.items():
            target = root / f'{key}.mjs'
            build = subprocess.run(
                [cls.esbuild, str(source), '--bundle', '--format=esm', '--platform=neutral',
                 '--log-level=error', f'--outfile={target}'],
                cwd=str(FRONTEND), capture_output=True, text=True)
            if build.returncode != 0:
                raise RuntimeError(build.stderr.strip() or f'esbuild failed on {key}')
            bundles[key] = json.dumps(str(target))
        driver = root / 'driver.mjs'
        driver.write_text(_DRIVER % bundles, encoding='utf-8')
        run = subprocess.run([cls.node, str(driver)], capture_output=True, text=True)
        if run.returncode != 0:
            raise RuntimeError(run.stderr.strip() or 'node failed')
        cls._results = json.loads(run.stdout)

    @classmethod
    def tearDownClass(cls):
        workspace = getattr(cls, '_workspace', None)
        if workspace is not None:
            workspace.cleanup()

    def data(self) -> dict:
        if self._results is None:
            self.skipTest('行为判据跳过：' + (self._error or 'not found'))
        return self._results

    def test_citation_marker_resolves_exact_citation_and_honest_excerpts(self):
        m = self.data()['markers']
        self.assertEqual(m['valid'], '[1]')
        self.assertIsNone(m['invalidZero'])
        self.assertIsNone(m['invalidText'])
        self.assertEqual(m['hit1']['evidenceRefId'], 'wev-111')
        self.assertIsNone(m['hitMissing'])
        self.assertIn('870℃', m['excerptOk'])
        self.assertIn('权限', m['excerptWithheld'])
        self.assertIn('未在本次清单中加载', m['excerptUnloaded'])

    def test_revision_diff_detects_line_assertion_and_citation_deltas(self):
        lines = self.data()['diffLines']
        kinds = [line['kind'] for line in lines]
        self.assertIn('remove', kinds)
        self.assertIn('add', kinds)
        self.assertIn('same', kinds)

        assertions = {item['key']: item for item in self.data()['diffAssertions']}
        self.assertEqual(assertions['ck-1']['kind'], 'changed')
        self.assertIn('原始值', assertions['ck-1']['changedFields'])
        self.assertIn('核验状态', assertions['ck-1']['changedFields'])
        self.assertEqual(assertions['ck-2']['kind'], 'removed')
        self.assertEqual(assertions['ck-3']['kind'], 'added')

        cites = self.data()['diffCitations']
        self.assertEqual(cites, {'added': ['wev-3'], 'removed': ['wev-1'], 'kept': ['wev-2']})

    def test_mutation_payload_enforces_backend_guards_and_checklist(self):
        mut = self.data()['mutation']
        ok = mut['builtOk']
        self.assertEqual(ok['errors'], [])
        self.assertEqual(ok['skippedUnsupportedRelations'], 1)
        self.assertEqual(len(ok['payload']['relations']), 2)
        self.assertFalse(mut['hasOldAssertionId'], '不得把旧 assertion_id 回传给 POST /revisions')
        self.assertFalse(mut['derivedHasRawType'], 'wiki_derived 关系不得携带 raw_type')
        self.assertTrue(mut['tooLargeErrors'])
        self.assertTrue(mut['badUnitErrors'])
        self.assertTrue(mut['reviewVerifiedMissing'])
        self.assertEqual(mut['reviewVerifiedOk'], [])

        pending = mut['checklistPending']
        self.assertFalse(pending['canPublish'])
        self.assertEqual(len(pending['blockers']), 2)

        conflicted = mut['checklistConflictedReady']
        self.assertTrue(conflicted['canPublish'], '允许发布带未裁决冲突的说明词条')
        self.assertTrue(conflicted['hasConflictedAssertions'])
        self.assertEqual(conflicted['conflictedCount'], 1)

    def test_follow_up_prompts_and_safe_highlight_parts(self):
        fu = self.data()['followup']
        self.assertEqual(fu['conflictLabel'], '去对话核验冲突')
        self.assertEqual(fu['staleLabel'], '去对话重新核验')
        self.assertEqual(fu['normalLabel'], '去对话追问')
        self.assertIn('holding_temperature', fu['conflictPrompt'])
        self.assertIn('已换版', fu['stalePrompt'])
        self.assertEqual(
            fu['highlight'],
            [
                {'text': '设备 ', 'match': False},
                {'text': 'A102', 'match': True},
                {'text': ' 温度规范 ', 'match': False},
                {'text': 'A102', 'match': True},
            ],
        )
        self.assertEqual(fu['since24h'], '2026-12-07T12:00:00.000Z')
        self.assertIsNone(fu['sinceEmpty'])

    def test_structured_relation_layout_buckets_dedupes_and_attaches_second_hop(self):
        rl = self.data()['relLayout']
        # 实体为中心：norm 的 applies_to + scoped_by 合并在左列同一张卡，不重复出现在右列
        self.assertEqual(rl['entityUpstreamIds'], ['wiki-norm'])
        self.assertEqual(rl['entityNormEdgeCount'], 2)
        self.assertEqual(rl['entityNormSecondHop'], ['wiki-norm-v3'])
        self.assertEqual(rl['entitySecondHopCount'], 1)
        # measures(指标) 与 about(结论) 落在右列下游
        self.assertEqual(rl['entityDownstreamIds'], ['wiki-concl', 'wiki-metric'])
        # 无向与未支持分别隔离在底部带
        self.assertEqual(rl['entityLateralIds'], ['wiki-other-entity'])
        self.assertEqual(rl['entityUnsupportedIds'], ['wiki-mystery'])
        # 结论为中心：about 与 justified_by 落在左列（前置对象与规范依据），conflicts 落在无向带并标记冲突
        self.assertEqual(rl['conclUpstreamIds'], ['wiki-entity', 'wiki-norm'])
        self.assertTrue(rl['conclConflictFlag'])
        # 对端卡片与 2 跳延伸均携带复用语义令牌的词条类型 tone
        self.assertEqual(rl['entityUpstreamTones'], [['wiki-norm', 'warn']])
        self.assertEqual(rl['entityNormSecondHopTones'], ['warn'])
        self.assertEqual(rl['entityDownstreamTones'], [['wiki-concl', 'conflict'], ['wiki-metric', 'ok']])


if __name__ == '__main__':
    unittest.main()
