"""Wiki derived-relation planning, conclusion restates planning, and run-level projection summaries."""
from __future__ import annotations

import re
import unicodedata

from .identity import (
    assertion_identity,
    entity_key_part,
    entry_type_for_node,
    metric_key_part,
    project_evidence_ref,
)
from .payload import _first_present, node_payload
from .primitives import (
    DERIVATION_RULE_VERSION,
    DERIVED_RELATION_TYPES,
    PROJECTION_VERSION,
    ProjectionError,
    jsonb_present,
    normalize_node_type,
)
from .relations import project_derived_relation, relation_type_for

# ================================================================ derived-relation plans (3.3)

def _entry_key_for_entity(payload: dict) -> tuple:
    """``(key_part, confirmation)`` of the entity a measurement-like node names."""
    _, name = _first_present(payload, ('entity_id', 'part_id', 'entity_name'))
    if name is None:
        return None, None
    return entity_key_part(payload.get('entity_type'), payload.get('entity_id') or name,
                           confirmation='pending')


def _metric_key_for(payload: dict) -> str | None:
    _, metric = _first_present(payload, ('metric',))
    if metric is None:
        return None
    try:
        return metric_key_part(metric)
    except ProjectionError:
        return None


def plan_wiki_derived_relations(nodes, *, space_id=None, namespace=None, run_ids=None) -> dict:
    """Plan the eight Wiki-derived relations (3.2 #14-#21) from real payload fields.

    This returns **plans**, not stored relations, and it says so: every plan carries
    ``deferred: true`` and ``deferred_reason='ENTRY_AND_ASSERTION_IDS_ASSIGNED_AT_BUILD_TIME'``.
    The reason is structural rather than cautious -- a Wiki-derived relation's endpoints are
    ``wiki-``/``wassert-`` ids (the migration's ``src_id`` CHECK admits nothing else), and those
    are minted by the build step. What the projection layer can do -- and what it does here -- is
    name the derivation from the actual fields, so the build step has nothing left to invent.

    ``run_ids`` limits ``restates`` to the runs being projected. Pass it whenever the node list is
    wider than one build: ``restates`` is a *comparison* between two claims, so running it over the
    whole database pairs every measurement node with every other one that happens to share a
    comparison key, which is a quadratic list that means nothing (measured: 11 305 pairs over the
    full 2 760-node corpus, versus the handful a real two-run comparison produces). When ``run_ids``
    is ``None`` every run in ``nodes`` participates and that is reported in
    ``restates_scope``.

    The eight, with the field each one actually reads (WIKI_DOMAIN.md 3.3's table):

    ==================  ==========================================================
    ``measures``        ``DocumentFact.entity_id`` + ``.metric``; ``SQLRow.part_id`` + ``.metric``
    ``applies_to``      a fact's ``valid_from``/``valid_to`` against an entity's time scope
    ``scoped_by``       the same pair, opposite direction
    ``threshold_of``    ``DocumentFact.normalized_range`` on a ``fact_kind='requirement'`` row
    ``about``           a claim's ``text`` mapped through the entity / metric it names
    ``justified_by``    ``VerificationCheck.requirement_fact_id`` / ``.report_fact_id``
    ``supersedes``      two norms, same business key, later ``valid_from`` -- never a revision
                        string comparison
    ``restates``        two claims with the same ``comparison_key`` under different ``run_id``
    ==================  ==========================================================
    """
    plans = []
    seen = set()
    scope = None if run_ids is None else {str(value) for value in run_ids}
    measurements, requirements, checks, claims = [], [], [], []
    for node in nodes or ():
        payload = node_payload(node)
        verdict = normalize_node_type(node.get('node_type') if isinstance(node, dict) else
                                      getattr(node, 'node_type', None))
        if not verdict['supported']:
            # 3.4 rule 4: an unsupported node type takes no part in derivation.
            continue
        node_type = verdict['node_type']
        run_id = node.get('run_id') if isinstance(node, dict) else getattr(node, 'run_id', None)
        evidence_id = node.get('evidence_id') if isinstance(node, dict) else \
            getattr(node, 'evidence_id', None)
        if scope is not None and str(run_id) not in scope:
            continue
        record = (node_type, evidence_id, payload, run_id)
        if node_type == 'document_fact':
            if str(payload.get('fact_kind') or '') == 'requirement':
                requirements.append(record)
            else:
                measurements.append(record)
        elif node_type in ('measurement', 'sql_row'):
            measurements.append(record)
        elif node_type == 'verification_check':
            checks.append(record)
        elif node_type == 'claim':
            claims.append(record)

    def add(relation_type, src_key, dst_key, inputs, basis_note):
        marker = (relation_type, src_key, dst_key)
        if marker in seen:
            return
        seen.add(marker)
        plans.append({'relation_type': relation_type, 'src_key': src_key, 'dst_key': dst_key,
                      'origin': 'wiki_derived', 'rule_version': DERIVATION_RULE_VERSION,
                      'derivation': {'rule_version': DERIVATION_RULE_VERSION,
                                     'inputs': list(inputs)},
                      'basis_note': basis_note, 'deferred': True,
                      'deferred_reason': 'ENTRY_AND_ASSERTION_IDS_ASSIGNED_AT_BUILD_TIME'})

    # measures: entity <-> metric, from the pairs a measurement-like fact actually states.
    for node_type, evidence_id, payload, run_id in measurements:
        entity_part, confirmation = _entry_key_for_entity(payload)
        metric_part = _metric_key_for(payload)
        if not entity_part or not metric_part:
            continue
        add('measures', ('business_entity', entity_part, confirmation),
            ('metric', metric_part, 'confirmed'),
            [{'node_type': node_type, 'evidence_id': evidence_id,
              'fields': ['entity_id', 'metric']}],
            'entity and metric co-occur on one %s node' % node_type)

    # threshold_of / applies_to / scoped_by: a requirement states a limit for a metric and is
    # applicable to an entity over a validity window.
    for node_type, evidence_id, payload, run_id in requirements:
        metric_part = _metric_key_for(payload)
        entity_part, confirmation = _entry_key_for_entity(payload)
        window = {'valid_from': payload.get('valid_from'), 'valid_to': payload.get('valid_to')}
        if metric_part and jsonb_present(payload.get('normalized_range')):
            add('threshold_of', ('norm', payload.get('fact_id') or evidence_id),
                ('metric', metric_part, 'confirmed'),
                [{'node_type': node_type, 'evidence_id': evidence_id,
                  'fields': ['normalized_range', 'fact_kind', 'metric']}],
                'a requirement states normalized_range for this metric')
        if metric_part and entity_part and (window['valid_from'] or window['valid_to']):
            add('applies_to', ('norm', payload.get('fact_id') or evidence_id),
                ('business_entity', entity_part, confirmation),
                [{'node_type': node_type, 'evidence_id': evidence_id,
                  'fields': ['valid_from', 'valid_to', 'entity_id']}],
                'the norm validity window covers this entity')
            add('scoped_by', ('business_entity', entity_part, confirmation),
                ('norm', payload.get('fact_id') or evidence_id),
                [{'node_type': node_type, 'evidence_id': evidence_id,
                  'fields': ['valid_from', 'valid_to', 'entity_id']}],
                'the same pair, opposite direction')

    # supersedes: two norms with the same key part (document + revision slot) where the later
    # valid_from wins. WIKI_DOMAIN.md 3.3 is explicit: never a revision-string comparison.
    by_document = {}
    for node_type, evidence_id, payload, run_id in requirements:
        document = payload.get('document_id')
        if document:
            by_document.setdefault(str(document), []).append((evidence_id, payload))
    for document, entries in sorted(by_document.items()):
        ordered = sorted(entries, key=lambda item: str(item[1].get('valid_from') or ''))
        for index, (older_id, older) in enumerate(ordered):
            for newer_id, newer in ordered[index + 1:]:
                if str(newer.get('valid_from') or '') <= str(older.get('valid_from') or ''):
                    continue
                add('supersedes', ('norm', newer.get('fact_id') or newer_id),
                    ('norm', older.get('fact_id') or older_id),
                    [{'document_id': document,
                      'later': {'fact_id': newer.get('fact_id'), 'valid_from':
                                newer.get('valid_from')},
                      'earlier': {'fact_id': older.get('fact_id'), 'valid_from':
                                  older.get('valid_from')}}],
                    'later valid_from under the same document; revision strings are not compared')

    # justified_by: the check names the requirement / report fact it actually used.
    for node_type, evidence_id, payload, run_id in checks:
        for key in ('requirement_fact_id', 'report_fact_id'):
            fact_id = payload.get(key)
            if fact_id in (None, ''):
                continue
            add('justified_by', ('conclusion', payload.get('measurement_id') or evidence_id),
                ('norm' if key == 'requirement_fact_id' else 'document', fact_id),
                [{'node_type': node_type, 'evidence_id': evidence_id, 'fields': [key]}],
                'the verification check used this fact (%s)' % key)

    # about: a claim points at the entity / metric its own comparison group names.
    for node_type, evidence_id, payload, run_id in claims:
        entity_part, confirmation = _entry_key_for_entity(payload)
        metric_part = _metric_key_for(payload)
        if entity_part:
            add('about', ('conclusion', payload.get('claim_id') or evidence_id),
                ('business_entity', entity_part, confirmation),
                [{'node_type': node_type, 'evidence_id': evidence_id, 'fields': ['entity_id']}],
                'the claim names this entity')
        if metric_part:
            add('about', ('conclusion', payload.get('claim_id') or evidence_id),
                ('metric', metric_part, 'confirmed'),
                [{'node_type': node_type, 'evidence_id': evidence_id, 'fields': ['metric']}],
                'the claim names this metric')

    # restates: the same comparison_key under two different runs. Comparison identity is
    # space-scoped (4.3), so without a space the hash would describe a group that exists in no
    # space -- the derivation is then skipped *and reported as skipped*, not silently empty.
    by_comparison = {}
    restates_skipped = None if space_id else 'SPACE_ID_REQUIRED_FOR_COMPARISON_KEY'
    for node_type, evidence_id, payload, run_id in (measurements if space_id else ()):
        try:
            identity = assertion_identity(str(space_id), payload, node_type=node_type)
        except ProjectionError:
            continue
        by_comparison.setdefault(identity['comparison_key'], []).append(
            (run_id, evidence_id, identity['comparison_key']))
    for comparison, entries in sorted(by_comparison.items()):
        runs = {str(run) for run, _, _ in entries}
        if len(runs) < 2:
            continue
        ordered = sorted(entries, key=lambda item: (str(item[0]), str(item[1])))
        for index, (run_a, id_a, _) in enumerate(ordered):
            for run_b, id_b, _ in ordered[index + 1:]:
                if str(run_a) == str(run_b):
                    continue
                add('restates', ('assertion', id_a), ('assertion', id_b),
                    [{'comparison_key': comparison, 'runs': [run_a, run_b]}],
                    'the same comparison_key under two different runs')
    return {'rule_version': DERIVATION_RULE_VERSION, 'namespace': namespace,
            'plans': plans, 'counts': _plan_counts(plans),
            'restates_skipped_reason': restates_skipped,
            'restates_scope': ('run_ids' if scope is not None else 'all_nodes_supplied'),
            'runs_considered': sorted({str(record[3]) for record in
                                       measurements + requirements + checks + claims})}


# ================================================================ derived entry relations
#
# WHY 这一节存在：`plan_wiki_derived_relations()` 产出的是**计划**，而且其中靠主张的那一半端点是
# `wassert-` 主张 id —— build 层不写 `wiki_assertions`（`wiki_build.append_plan()` 传
# `assertions=[]`），所以那批计划在真实数据上一条也落不成行。能被**真实字段**判定的、两端都是
# **词条**的派生关系只有一个：`restates`（3.2 #21「两次运行得到同一主张」，判定依据是 4.3 的
# 主张比较身份）。相邻表 2.5 也把 `conclusion -> conclusion` 的可选关系限定在
# `conflicts` / `supersedes` / `restates` / `supports` 四个词里，其中前两个是**投影**类型
# （必须有既有边与 `raw_type`，本库这些边 0 行、结论也没有可继承的业务键），`supports` 同理，
# 所以派生侧只剩 `restates`。
#
# 判据只用两个字段，逐条写清楚：
#   ① `wiki_entries.key_part` 的第二段（`run_id + US + claim_id`，4.1 的结论身份）→ 两条结论
#      来自**不同**运行；同一运行内的两条主张永远不是"两次运行"，哪怕文本相同。
#   ② 两个 `claim_id` 在 `claims.text` 上经 :func:`claim_text_key()` 归一后逐字相同。
#
# 这里**不是**在猜：不做同义改写判定、不做相似度、不跨 `space_id`、不把一条与它自己配对。
# 4.3 的 `comparison_key` 在结论上**不可算** —— 它要求 `entity_key` + `predicate`，而 `claims`
# 表只有 `text`（`assertion_identity()` 遇到只有 text 的 Claim 节点会抛
# `WIKI_ENTITY_KEY_UNRESOLVED`），所以结论主张之间可用的身份只有它自己的文本。这条限制写进
# 每条关系的 `derivation` 里，不藏在代码注释里。

#: `restates` 判据读的字段名，进 `derivation.inputs` 如实记录来源。
RESTATES_TEXT_FIELD = 'claims.text'
#: 文本归一的规则名（进 `derivation`，与 :func:`claim_text_key` 一一对应）。
RESTATES_TEXT_NORMALISATION = 'NFKC + whitespace collapsed to one space'


def claim_text_key(text) -> str:
    """一条主张文本的**比较键**：NFKC 归一 + 空白折叠成单空格 + 去首尾。

    与 :func:`_clean_title` 同一套归一（显示层与身份层一个口径），但**不截断**：截断过的文本
    做身份会制造假阳性。空白只折叠不删除 —— ``7 日内`` 与 ``7日内`` 仍是两个比较键，
    宁可漏配也不误配。
    """
    value = '' if text is None else str(text)
    return ' '.join(unicodedata.normalize('NFKC', value).split())


def conclusion_key_parts(key_part) -> tuple:
    """从结论的 `key_part`（`run_id + US + claim_id`，4.1）里读出 `(run_id, claim_id)`。

    形状不对返回 `(None, None)`：调用方据此跳过推导，而不是猜一段出来。
    """
    parts = str('' if key_part is None else key_part).split('\x1f')
    if len(parts) != 2:
        return None, None
    run_id, claim_id = parts[0].strip(), parts[1].strip()
    return (run_id or None), (claim_id or None)


def plan_restates_relations(*, entry_id, key_part, claim_text, candidates) -> list:
    """两条**不同运行**的结论主张文本相同时的 `restates` 关系（3.2 #21）。

    `candidates` 是空间内其它结论词条的 ``{'entry_id', 'key_part', 'claim_text'}``；返回值已经
    是 ``wiki.create_revision(..., relations=[...])`` 的载荷形状（`src` / `dst` 是词条 id，
    `origin='wiki_derived'`，`raw_type=None`，带 `rule_version` 与 `derivation`）。

    方向按 `(run_id, claim_id)` 字典序：`src` 取较小的一端（与
    :func:`plan_wiki_derived_relations` 的 `restates` 配对同序）。这样同一条关系无论从哪一端
    整理出来都是**同一个方向**，不会因为先建哪条词条而出现反向的两行。
    """
    own_text = claim_text_key(claim_text)
    own_run, own_claim = conclusion_key_parts(key_part)
    if not own_text or not own_run or not own_claim:
        return []
    plans, seen = [], set()
    for candidate in candidates or ():
        candidate = candidate if isinstance(candidate, dict) else {}
        other_id = str(candidate.get('entry_id') or '')
        other_run, other_claim = conclusion_key_parts(candidate.get('key_part'))
        if not other_id or other_id == str(entry_id):
            continue
        if not other_run or not other_claim or other_run == own_run:
            continue
        if claim_text_key(candidate.get('claim_text')) != own_text:
            continue
        own_ref, other_ref = (own_run, own_claim), (other_run, other_claim)
        src, dst = ((str(entry_id), other_id) if own_ref <= other_ref
                    else (other_id, str(entry_id)))
        if (src, dst) in seen:
            continue
        seen.add((src, dst))
        relation = project_derived_relation(
            'restates', src, dst,
            inputs=[{'relation': 'restates',
                     'field': RESTATES_TEXT_FIELD,
                     'normalisation': RESTATES_TEXT_NORMALISATION,
                     # 4.3 的 comparison_key 在 claims 上不可算（只有 text），如实记录。
                     'comparison_key_available': False,
                     'claims': [{'entry_id': str(entry_id), 'run_id': own_run,
                                 'claim_id': own_claim},
                                {'entry_id': other_id, 'run_id': other_run,
                                 'claim_id': other_claim}]}],
            basis_note='the same claim text under two different runs (3.2 #21)')
        plans.append({
            'src': relation['src_id'], 'dst': relation['dst_id'],
            'relation_type': relation['relation_type'],
            'origin': relation['origin'],
            'raw_type': None,
            'rule_version': relation['rule_version'],
            'derivation': relation['derivation'],
            'basis': {'source_tables': ['wiki_entries', 'claims'],
                      'field': RESTATES_TEXT_FIELD,
                      'normalisation': RESTATES_TEXT_NORMALISATION,
                      'own': {'entry_id': str(entry_id), 'run_id': own_run,
                              'claim_id': own_claim},
                      'counterpart': {'entry_id': other_id, 'run_id': other_run,
                                      'claim_id': other_claim}},
            'basis_note': relation['basis_note'],
            'provenance_incomplete': relation['provenance_incomplete'],
        })
    return plans


def _plan_counts(plans) -> dict:
    counts = {}
    for plan in plans:
        counts[plan['relation_type']] = counts.get(plan['relation_type'], 0) + 1
    return counts


# ================================================================ run-level projection summary

def projection_summary(nodes, edges, *, space_id=None, namespace=None) -> dict:
    """Projection health for one run: what mapped, what did not, and what is incomplete.

    WIKI_API.md 8.2's ``WIKI_NO_EVIDENCE`` (read succeeded, nothing to project) and
    ``WIKI_LOAD_FAILED`` (the read failed) must stay distinguishable, so "zero nodes" is reported
    as a fact of the data here and never as an error.
    """
    node_rows = list(nodes or ())
    edge_rows = list(edges or ())
    unsupported_nodes, supported_nodes = [], []
    entry_types, evidence_refs = {}, []
    for node in node_rows:
        payload = node_payload(node)
        raw_type = node.get('node_type') if isinstance(node, dict) else getattr(node, 'node_type',
                                                                             None)
        verdict = normalize_node_type(raw_type)
        if verdict['supported']:
            supported_nodes.append(raw_type)
        else:
            unsupported_nodes.append(raw_type)
        entry_type = entry_type_for_node(verdict['node_type'], payload)
        if entry_type:
            entry_types[entry_type] = entry_types.get(entry_type, 0) + 1
        if space_id:
            evidence_refs.append(project_evidence_ref(space_id, node))
    relation_types, unsupported_edges = {}, []
    for edge in edge_rows:
        raw = edge.get('edge_type') if isinstance(edge, dict) else getattr(edge, 'edge_type', None)
        verdict = relation_type_for(raw)
        if verdict['supported']:
            relation_types[verdict['relation_type']] = \
                relation_types.get(verdict['relation_type'], 0) + 1
        else:
            unsupported_edges.append(raw)
    return {
        'projection_version': PROJECTION_VERSION,
        'node_count': len(node_rows),
        'edge_count': len(edge_rows),
        'no_evidence': not node_rows,
        'supported_node_count': len(supported_nodes),
        'unsupported_node_count': len(unsupported_nodes),
        'unsupported_node_types': sorted({str(value) for value in unsupported_nodes}),
        'entry_type_counts': entry_types,
        'evidence_ref_count': len(evidence_refs),
        'run_scoped_evidence_ref_count': sum(1 for ref in evidence_refs if ref['run_scoped']),
        'relation_type_counts': relation_types,
        'unsupported_edge_types': sorted({str(value) for value in unsupported_edges}),
        'type_not_in_wiki_vocabulary': len(unsupported_nodes) + len(unsupported_edges),
    }


def deferred_derivation_summary(plans: dict) -> dict:
    """How many of the eight derived relations a node set can support, and which are absent.

    WIKI_DOMAIN.md 3.4 rule 6 allows a vocabulary to grow and a re-read to re-judge ``supported``
    without touching a historical version, so a projection that cannot derive a relation should
    say which one is missing rather than produce an empty list that looks like "there are none".
    """
    counts = (plans or {}).get('counts') or {}
    return {'planned': counts,
            'absent': sorted(DERIVED_RELATION_TYPES - set(counts)),
            'deferred': sum(counts.values()),
            'deferred_reason': 'ENTRY_AND_ASSERTION_IDS_ASSIGNED_AT_BUILD_TIME'}
