"""Wiki projection identities (entry, evidence, comparison, assertion), verification accounting, and node rendering."""
from __future__ import annotations

import re
import unicodedata

from ..display_labels import CLAIM_TEXT_ZH, localize_enum_tokens
from .payload import (
    _first_present,
    excerpt_of,
    locator_for,
    node_payload,
    node_provenance_incomplete,
    payload_binding,
    provenance_incomplete,
    record_id_for,
    record_sha256_for,
    source_kind_for,
    source_ref_for,
    source_snapshot,
    unit_of,
    value_of,
)
from .primitives import (
    ENTRY_TYPES,
    FACT_KIND_ENTRY_TYPES,
    HEX64,
    LOCATOR_KINDS,
    NODE_TYPE_ENTRY_TYPES,
    PROJECTION_VERSION,
    ProjectionError,
    REASON_SOURCE_SNAPSHOT_ABSENT,
    RECORD_ID_FIELDS,
    allocate_id,
    canonical_json,
    digest64,
    normalize_node_type,
    raw_node_types_for,
)

# ================================================================ identity 1: entry (4.1)

def entity_key_part(entity_type, canonical_key, *, confirmation=None, title=None) -> tuple:
    """``key_part`` + ``confirmation`` for a ``business_entity`` (WIKI_DOMAIN.md 4.1).

    ``entity_type + US + canonical_entity_key`` when an approved alias or a human confirmation
    supplied the key; otherwise ``'pending:' + lower(btrim(title))`` **and**
    ``confirmation='pending'``. The two halves cannot be separated: the migration's
    ``CHECK (key_part NOT LIKE 'pending:%' OR confirmation = 'pending')`` refuses a pending key
    promoted without a human, and WIKI_DOMAIN.md 4.1 rule 3 forbids that promotion.
    """
    key = '' if canonical_key is None else str(canonical_key).strip()
    kind = '' if entity_type is None else str(entity_type).strip()
    if key:
        part = (kind + '\x1f' + key) if kind else key
        return part, (confirmation or 'confirmed')
    fallback = '' if title is None else str(title).strip().lower()
    if not fallback:
        raise ProjectionError('WIKI_ENTITY_KEY_UNRESOLVED',
                              'no canonical entity key and no title to build a pending key from')
    return 'pending:' + fallback, 'pending'


def metric_key_part(metric_id) -> str:
    """``metric_id``: the canonical name *inside the source*, never the Chinese label."""
    text = '' if metric_id is None else str(metric_id).strip()
    if not text:
        raise ProjectionError('WIKI_METRIC_ID_UNRESOLVED', 'metric_id is empty')
    return text


def norm_key_part(source_document_id, source_revision, clause_key=None) -> str:
    """``source_document_id + US + source_revision + US + clause_key``.

    ``source_revision`` is mandatory (WIKI_DOMAIN.md 2.3): A102-V2 and A102-V3 are two norms, not
    two versions of one norm. Merging them would make historical conclusions unexplainable.
    """
    document = '' if source_document_id is None else str(source_document_id).strip()
    revision = '' if source_revision is None else str(source_revision).strip()
    if not document or not revision:
        raise ProjectionError('WIKI_NORM_KEY_UNRESOLVED',
                              'source_document_id and source_revision are both required')
    return '\x1f'.join((document, revision, '' if clause_key is None else str(clause_key).strip()))


def conclusion_key_part(run_id, claim_id) -> str:
    """``run_id + US + claim_id``. Conclusions never merge across runs (WIKI_DOMAIN.md 2.4)."""
    run = '' if run_id is None else str(run_id).strip()
    claim = '' if claim_id is None else str(claim_id).strip()
    if not run or not claim:
        raise ProjectionError('WIKI_CONCLUSION_KEY_UNRESOLVED',
                              'run_id and claim_id are both required')
    return run + '\x1f' + claim


def entry_identity(space_id, namespace, entry_type, key_part, *, confirmation=None,
                   entry_id=None) -> dict:
    """The entry identity of WIKI_DOMAIN.md 4.1.

    ``business_key`` is ``space_id | namespace | entry_type | key_part`` -- the four segments the
    migration's ``UNIQUE (space_id, namespace, entry_type, key_part)`` makes unique inside a space,
    with ``space_id`` first so two users never share an identity (4.1 rule 5).

    The returned ``business_key`` dict is the ``entry.business_key`` object of WIKI_API.md 5.1,
    which additionally carries ``confirmation`` (the field the publication gate reads).
    ``entry_id`` is allocated when not supplied: identity travels in the business key, so
    re-projecting the same object with a new id can never create a second identity -- the unique
    constraint refuses it.
    """
    if entry_type not in ENTRY_TYPES:
        raise ProjectionError('WIKI_ENTRY_TYPE_UNKNOWN', str(entry_type))
    if not str(space_id or '').strip():
        raise ProjectionError('WIKI_SPACE_ID_UNRESOLVED', 'space_id is empty')
    if not str(namespace or '').strip():
        raise ProjectionError('WIKI_NAMESPACE_UNRESOLVED', 'namespace is empty')
    part = '' if key_part is None else str(key_part)
    if not part.strip():
        raise ProjectionError('WIKI_KEY_PART_EMPTY', 'key_part is empty')
    if part.startswith('pending:') and confirmation != 'pending':
        raise ProjectionError(
            'WIKI_ENTITY_KEY_PENDING_MISMATCH',
            'a pending: key_part may only ever be stored with confirmation=pending')
    resolved_confirmation = confirmation or 'pending'
    return {
        'entry_id': entry_id or allocate_id('entry', seed=canonical_json(
            [str(space_id), str(namespace), entry_type, part])),
        'entry_type': entry_type,
        'namespace': str(namespace),
        'key_part': part,
        'confirmation': resolved_confirmation,
        'business_key': {'space_id': str(space_id), 'namespace': str(namespace),
                         'entry_type': entry_type, 'key_part': part,
                         'confirmation': resolved_confirmation},
    }


def entry_type_for_node(node_type: str | None, payload: dict) -> str | None:
    """Which of the four entry types a node type feeds, or ``None`` for an evidence-only node."""
    payload = payload if isinstance(payload, dict) else {}
    if node_type == 'document_fact':
        fact_kind = str(payload.get('fact_kind') or '').strip()
        return FACT_KIND_ENTRY_TYPES.get(fact_kind)
    return NODE_TYPE_ENTRY_TYPES.get(node_type or '')


def _clean_title(text, limit: int = 120) -> str:
    """A one-line title: citation markers dropped, whitespace collapsed, clipped on a word edge."""
    value = '' if text is None else str(text)
    value = value.replace('**', '').replace('[', ' ').replace(']', ' ')
    value = unicodedata.normalize('NFKC', value)
    value = ' '.join(value.split())
    if len(value) <= limit:
        return value
    clipped = value[:limit]
    if ' ' in clipped[limit // 2:]:
        clipped = clipped[:clipped.rindex(' ')]
    return clipped.rstrip() + '…'


def entry_key_part_for_node(node_type, payload, *, run_id=None, ref_key=None) -> tuple:
    """``(entry_type, key_part, confirmation)`` for a node, or ``(None, None, None)``.

    ``key_part`` follows WIKI_DOMAIN.md 4.1 verbatim per entry type. Every branch raises rather
    than falling back to a title-derived key it has no right to invent.
    """
    payload = payload if isinstance(payload, dict) else {}
    entry_type = entry_type_for_node(node_type, payload)
    if entry_type is None:
        return None, None, None
    if entry_type == 'metric':
        _, metric_id = _first_present(payload, ('metric',))
        return entry_type, metric_key_part(metric_id), 'confirmed'
    if entry_type == 'norm':
        _, clause_key = _first_present(payload, ('clause_key', 'clause_id', 'measurement_id'))
        return entry_type, norm_key_part(payload.get('document_id'),
                                         payload.get('source_revision'), clause_key), 'confirmed'
    if entry_type == 'conclusion':
        _, claim_id = _first_present(payload, ('claim_id',))
        claim_id = claim_id or ref_key
        return entry_type, conclusion_key_part(run_id, claim_id), 'confirmed'
    # business_entity: no node type currently produces one directly, but the branch is the
    # contract's own rule and the entity payload fields are real (DocumentFact / SQLRow).
    part, confirmation = entity_key_part(payload.get('entity_type'), None,
                                         confirmation='pending',
                                         title=payload.get('entity_name') or payload.get('title'))
    return entry_type, part, confirmation


def entry_title_for_node(node_type, payload) -> str:
    """A title drawn only from fields that exist (NodeDetail.vue's per-type lists)."""
    payload = payload if isinstance(payload, dict) else {}
    if node_type == 'claim':
        # 标题直接取主张文本。文本里的枚举词在这里换成中文：**已写进库的旧主张一个字节都不动**，
        # 只有本次投影出来的标题是中文（未登记的取值原样保留，见 display_labels 纪律 1）。
        text = localize_enum_tokens(_clean_title(payload.get('text')), CLAIM_TEXT_ZH)
        if text:
            return text
    for key in ('metric', 'title', 'entity_name', 'fact_id', 'conflict_id'):
        value = payload.get(key)
        if value is not None and str(value).strip():
            # str(value), not the key name: the title is the value that field holds.
            return _clean_title(value)
    name, value = _first_present(payload, ('measurement_id', 'block_id', 'chunk_id'))
    if value is not None:
        return '%s %s' % (name, value)
    return ''


def entry_summary_for_node(node_type, payload) -> str:
    """A summary assembled from named real fields; empty when there is nothing true to say."""
    payload = payload if isinstance(payload, dict) else {}
    parts = []
    if node_type == 'document_fact':
        fact_kind = payload.get('fact_kind')
        if fact_kind:
            parts.append('fact_kind=%s' % fact_kind)
        if payload.get('normalized_range'):
            parts.append('normalized_range=%s' % canonical_json(payload['normalized_range']))
        elif payload.get('normalized_value') is not None:
            parts.append('normalized_value=%s %s' % (payload['normalized_value'],
                                                     payload.get('normalized_unit') or ''))
        if payload.get('valid_from') or payload.get('valid_to'):
            parts.append('valid %s~%s' % (payload.get('valid_from'), payload.get('valid_to')))
    elif node_type == 'measurement':
        value = value_of(payload)
        if value is not None:
            parts.append('value=%s %s' % (value, payload.get('unit') or ''))
        if payload.get('metric'):
            parts.append('metric=%s' % payload['metric'])
    elif node_type == 'claim':
        status = payload.get('verification_contract')
        if status:
            parts.append('verification_contract=%s' % status)
    return '; '.join(part.strip() for part in parts if part and part.strip())


def project_entry(space_id, namespace, node_type, payload, *, run_id=None, ref_key=None,
                  entry_id=None, title=None, summary=None) -> dict | None:
    """The entry projection of one node, or ``None`` when the node feeds no entry.

    ``confirmation`` is ``pending`` for anything whose business key was not established by an
    approved alias or a human confirmation -- which today is every entity, because
    ``entity_aliases`` is populated but never resolved in a running query (WIKI_DOMAIN.md 2.1).
    """
    payload = payload if isinstance(payload, dict) else {}
    entry_type, key_part, confirmation = entry_key_part_for_node(
        node_type, payload, run_id=run_id, ref_key=ref_key)
    if entry_type is None:
        return None
    project_title = title if title is not None else entry_title_for_node(node_type, payload)
    if not str(project_title or '').strip():
        raise ProjectionError('WIKI_ENTRY_TITLE_EMPTY', '%s/%s' % (node_type, key_part))
    identity = entry_identity(space_id, namespace, entry_type, key_part,
                             confirmation=confirmation, entry_id=entry_id)
    project_summary = entry_summary_for_node(node_type, payload) if summary is None else summary
    return {**identity, 'title': project_title, 'aliases': [], 'category': None,
            'summary': project_summary or '', 'demo_data': True,
            'source_node_type': node_type}


# ================================================================ identity 2: evidence (4.2)

def evidence_identity(space_id, source_kind, source_ref, source_sha256, locator_kind, locator,
                      record_sha256, *, run_id=None, run_scoped=None) -> dict:
    """The evidence identity of WIKI_DOMAIN.md 4.2, including the run-scoped degradation.

    ``evidence_fingerprint = sha256(canonical_json({space_id, source_kind, source_ref,
    source_sha256, locator_kind, locator, record_sha256}))`` -- bare hex, no ``sha256:`` prefix.
    Identity deliberately excludes ``run_id``, ``node_id``, ``confidence`` and any retrieval
    score: ranking and model confidence do not decide authority (4.2 rule 3).

    Rule 1 (the degradation): when the source snapshot is absent, ``run_id`` is **appended to the
    fingerprint** and the run is pinned in ``run_scoped_run_id``. The migration states this as a
    two-way invariant, ``CHECK (run_scoped = (source_sha256 IS NULL))``, so an empty snapshot
    string is normalised to ``None`` here rather than passed through as ``''``.

    The reference id is derived from the fingerprint, not allocated: the tables' own
    ``UNIQUE (space_id, evidence_fingerprint)`` already says two runs over one source version and
    one span share a single row, so a derived id is what makes that row reachable twice.
    """
    if not str(space_id or '').strip():
        raise ProjectionError('WIKI_SPACE_ID_UNRESOLVED', 'space_id is empty')
    if source_kind not in ('sql', 'doc'):
        raise ProjectionError('WIKI_SOURCE_KIND_UNRESOLVED', str(source_kind))
    if not str(source_ref or '').strip():
        raise ProjectionError('WIKI_SOURCE_REF_UNRESOLVED', 'source_ref is empty')
    if locator_kind not in LOCATOR_KINDS:
        raise ProjectionError('WIKI_LOCATOR_KIND_UNKNOWN', str(locator_kind))
    if not isinstance(locator, dict) or not locator:
        raise ProjectionError('WIKI_LOCATOR_UNRESOLVED', 'locator is empty')
    record_digest = str(record_sha256 or '').strip().lower()
    if not HEX64.match(record_digest):
        raise ProjectionError('WIKI_RECORD_SHA256_INVALID', str(record_sha256))

    snapshot = None if source_sha256 is None or not str(source_sha256).strip() else str(
        source_sha256).strip()
    is_run_scoped = snapshot is None if run_scoped is None else bool(run_scoped)
    if is_run_scoped and snapshot is not None:
        raise ProjectionError(
            'WIKI_RUN_SCOPED_WITH_SNAPSHOT',
            'run_scoped is TRUE but a snapshot is present; the snapshot must stay out of the '
            'identity exactly when it exists (WIKI_DOMAIN.md 4.2 rule 3)')
    if not is_run_scoped and snapshot is None:
        raise ProjectionError(
            'WIKI_SOURCE_SNAPSHOT_ABSENT',
            'no snapshot: the fingerprint must be run-scoped and the run pinned (4.2 rule 1)')
    pinned_run = None
    if is_run_scoped:
        pinned_run = '' if run_id is None else str(run_id).strip()
        if not pinned_run:
            raise ProjectionError(
                'WIKI_RUN_ID_REQUIRED',
                'a run-scoped evidence identity without run_id could be reused across runs')

    material = {'space_id': str(space_id), 'source_kind': source_kind, 'source_ref': str(source_ref),
                'source_sha256': snapshot, 'locator_kind': locator_kind, 'locator': locator,
                'record_sha256': record_digest}
    if is_run_scoped:
        material['run_id'] = pinned_run
    fingerprint = digest64(material)
    return {
        'evidence_ref_id': allocate_id('evidence_ref', seed=str(space_id) + '\x1f' + fingerprint),
        'evidence_fingerprint': fingerprint,
        'fingerprint_material': material,
        'source_kind': source_kind,
        'source_ref': str(source_ref),
        'source_sha256': snapshot,
        'locator_kind': locator_kind,
        'locator': locator,
        'record_sha256': record_digest,
        'run_scoped': is_run_scoped,
        'run_scoped_run_id': pinned_run,
    }


# ================================================================ identity 3: comparison (4.3)

def comparison_key(space_id, entity_key, predicate, applicability=None, time_scope=None,
                   record_scope=None, statistic=None) -> str:
    """``comparison_key`` of WIKI_DOMAIN.md 4.3 -- bare sha256 hex.

    The migration stores it without the ``sha256:`` prefix that WIKI_API.md 5.3 shows in responses
    (``CHECK (comparison_key ~ '^[a-f0-9]{64}$')``), and the service adds the prefix. Only
    assertions sharing this key may ever be weighed against each other, so a metric asserted for a
    different time or scope is not a conflict at all -- it is a different group (4.3 rule 2).

    ``None`` is the only "unsupplied" value for the three optional groups; a JSON ``null`` literal
    would fail the migration's CHECKs, so an empty dict is normalised to ``None`` here.
    """
    if not str(space_id or '').strip():
        raise ProjectionError('WIKI_SPACE_ID_UNRESOLVED', 'space_id is empty')
    if not str(predicate or '').strip():
        raise ProjectionError('WIKI_PREDICATE_UNRESOLVED', 'predicate (metric / fact_kind) is empty')
    if not isinstance(entity_key, dict) or not entity_key:
        raise ProjectionError('WIKI_ENTITY_KEY_UNRESOLVED', 'entity_key must be a non-empty object')

    def optional(value):
        return value if isinstance(value, dict) and value else None

    return digest64({'space_id': str(space_id), 'entity_key': entity_key,
                     'predicate': str(predicate), 'applicability': optional(applicability),
                     'time_scope': optional(time_scope), 'record_scope': optional(record_scope),
                     'statistic': None if statistic is None or not str(statistic).strip()
                     else str(statistic)})


def _time_scope_of(payload: dict) -> dict | None:
    scope = payload.get('time_scope')
    if isinstance(scope, dict) and scope:
        return scope
    from_value, to_value = payload.get('valid_from'), payload.get('valid_to')
    if from_value is None and to_value is None:
        return None
    scope = {'from': from_value, 'to': to_value}
    if payload.get('timezone'):
        scope['timezone'] = payload['timezone']
    return scope


def _applicability_of(payload: dict) -> dict | None:
    applicability = payload.get('applicability')
    if isinstance(applicability, dict) and applicability:
        return applicability
    scope = {}
    for key in ('source_revision', 'valid_from', 'valid_to'):
        if payload.get(key) is not None:
            scope[key] = payload[key]
    return scope or None


def _record_scope_of(payload: dict, node_type: str | None) -> dict | None:
    scope = payload.get('record_scope')
    if isinstance(scope, dict) and scope:
        return scope
    scope = {}
    for key in RECORD_ID_FIELDS + ('batch_id', 'part_id', 'operation_no', 'quality_id', 'report_id',
                                   'row_id'):
        value = payload.get(key)
        if value is not None and str(value).strip():
            scope[key] = value
    if scope:
        return scope
    record_id = record_id_for(payload, node_type)
    return {'record_id': record_id} if record_id else None


def _statistic_of(payload: dict) -> str | None:
    _, value = _first_present(payload, ('statistic', 'method', 'quality_method'))
    return None if value is None else str(value)


def assertion_identity(space_id, payload, *, node_type=None, entity_key=None) -> dict:
    """The assertion (comparison) identity of a measurement-like node.

    ``entity_key`` prefers an explicit argument, then ``payload.entity_key`` (industrial conflict
    records carry exactly that object), then the four named-record fields, and finally the entity
    id alone -- each step is a real field, and the ``confirmation`` marker is carried along as
    WIKI_DOMAIN.md 4.3 / the migration's ``wiki_assertions.entity_key`` comment require.
    """
    payload = payload if isinstance(payload, dict) else {}
    resolved_entity = entity_key if isinstance(entity_key, dict) and entity_key else None
    if resolved_entity is None and isinstance(payload.get('entity_key'), dict):
        resolved_entity = payload['entity_key']
    if resolved_entity is None:
        resolved_entity = {}
        for key in ('part_id', 'batch_id', 'operation_no', 'measurement_id', 'entity_id',
                    'entity_name'):
            if payload.get(key) not in (None, ''):
                resolved_entity[key] = payload[key]
        if payload.get('entity_type'):
            resolved_entity['entity_type'] = payload['entity_type']
    if not resolved_entity:
        raise ProjectionError('WIKI_ENTITY_KEY_UNRESOLVED',
                              'the node names no entity; a comparison group cannot be formed')
    if 'confirmation' not in resolved_entity:
        resolved_entity = {**resolved_entity, 'confirmation': 'pending'}
    predicate, predicate_value = _first_present(payload, ('metric', 'fact_kind'))
    if predicate_value is None:
        raise ProjectionError('WIKI_PREDICATE_UNRESOLVED',
                              'the node names no metric / fact_kind')
    return {
        'comparison_key': comparison_key(
            space_id, resolved_entity, predicate_value, applicability=_applicability_of(payload),
            time_scope=_time_scope_of(payload), record_scope=_record_scope_of(payload, node_type),
            statistic=_statistic_of(payload)),
        'entity_key': resolved_entity,
        'predicate': str(predicate_value),
        'predicate_field': predicate,
        'raw_value': None if payload.get('raw_value') is None else str(payload['raw_value']),
        'raw_unit': payload.get('raw_unit') or payload.get('report_unit') or payload.get('unit'),
        'normalized_value': (None if payload.get('normalized_value') is None
                             else str(payload['normalized_value'])),
        'normalized_unit': payload.get('normalized_unit'),
        'time_scope': _time_scope_of(payload),
        'applicability': _applicability_of(payload),
        'record_scope': _record_scope_of(payload, node_type),
        'statistic': _statistic_of(payload),
    }


# ================================================================ verification accounting (7.2)

#: The literal ``datamind/agent.py:238`` and ``:629`` hard-code. Wiki must never rewrite it.
FULL_SEMANTIC_ENTAILMENT_NOT_VERIFIED = 'not_independently_verified'


def build_verification_accounting(*, source_integrity=None, binding=None, binding_problems=None,
                                  verification_contract=None, semantically_verified=None,
                                  validator_findings=None, authority_rule_id=None,
                                  full_semantic_entailment=None) -> dict:
    """The five separately recorded items of WIKI_API.md 7.2.

    Each item is recorded on its own evidence and never substitutes for another. Two of them are
    deliberately not "checked" from data this database has:

    * ``semantic_support`` is **always** ``checked: false`` with ``full_semantic_entailment``
      ``not_independently_verified`` -- that value is a hard-coded literal in the agent, so Wiki
      may not upgrade it;
    * ``source_authority`` is ``checked: false`` unless a caller passes a real registered rule id
      (WIKI_DOMAIN.md 5.2: Wiki must never auto-activate an authority rule).

    ``entity_binding`` is left ``checked: false`` and its missing fields are visible when the node
    carries no binding at all -- which is every node in this database (0 of 2760 carry
    ``payload.binding``).
    """
    problems = list(binding_problems or [])
    has_binding = isinstance(binding, dict) and bool(binding)
    semantic = full_semantic_entailment or FULL_SEMANTIC_ENTAILMENT_NOT_VERIFIED
    if not has_binding:
        entity_binding = {'checked': False}
    else:
        entity_binding = {'checked': True,
                          'binding_status': (binding.get('binding_status')
                                             or binding.get('status') or 'bound'),
                          'binding_problems': problems}
    return {
        'source_integrity': ({'checked': True, 'value': source_integrity}
                             if source_integrity else {'checked': False}),
        'entity_binding': entity_binding,
        'rule_verification': {'checked': True, 'verification_contract': verification_contract,
                              'semantically_verified': bool(semantically_verified),
                              'validator_findings': list(validator_findings or [])},
        'semantic_support': {'checked': False, 'full_semantic_entailment': semantic},
        'source_authority': {'checked': bool(authority_rule_id),
                             'authority_rule_id': authority_rule_id or None},
    }


def verification_for_claim(claim: dict | None, *, run_status=None) -> dict:
    """Map a ``claims`` row onto the assertion-verification record, without upgrading anything.

    The ``verified`` predicate is copied from ``datamind/agent.py:618-623``
    (``bound = binding_status == 'bound' and not binding_problems``; plus ``status ==
    'completed'``) and applied as an **input**, never re-derived from ``runs.status`` alone
    (``docs/WIKI_API.md`` 7.3 says so explicitly).

    ``claims.status='verified'`` is not "the fact is confirmed": with
    ``verification_contract='time_scope_only'`` the record proves only that a time range was
    normalised (``semantically_verified=false``). The contract name and the semantic flag are
    therefore carried through verbatim, and ``full_semantic_entailment`` keeps its literal.

    ``warned`` maps to ``unverified`` and never to ``verified``: in this database that status is
    used both for "demo data" and for "verification warning".
    """
    row = claim if isinstance(claim, dict) else {}
    verification = row.get('verification') if isinstance(row.get('verification'), dict) else {}
    status = str(row.get('status') or '').strip()
    external_status = str(row.get('run_status') or run_status or '').strip()
    binding = verification.get('binding') if isinstance(verification.get('binding'), dict) else None
    binding_problems = verification.get('binding_problems')
    bound = (binding is not None and binding.get('binding_status', 'bound') == 'bound'
             and not binding_problems)
    completed = external_status.upper() in ('COMPLETED', 'completed', '')

    if status == 'verified' and (bound or binding is None) and completed:
        assertion_status = 'verified'
    elif status == 'insufficient_evidence':
        assertion_status = 'insufficient'
    else:
        assertion_status = 'unverified'

    semantic_literal = verification.get('full_semantic_entailment')
    if semantic_literal is None and verification.get('semantic_entailment') is not None:
        semantic_literal = verification.get('semantic_entailment')
    authority_rule_id = verification.get('authority_rule_id')
    if authority_rule_id is None and binding is not None:
        authority_rule_id = binding.get('authority_rule_id')
    return {
        'status': assertion_status,
        'source_claim_status': status or None,
        'source_run_status': external_status or None,
        'checked_at': row.get('measured_at') or row.get('produced_at'),
        'checked_by': {'user_id': None, 'method': 'rule_engine'},
        'coverage': {'rule_version': verification.get('rule_version')},
        'rule_version': verification.get('rule_version'),
        'accounting': build_verification_accounting(
            source_integrity=verification.get('sql_hash_matches') and 'sql_hash 一致' or None,
            binding=binding, binding_problems=binding_problems,
            verification_contract=verification.get('verification_contract'),
            semantically_verified=verification.get('semantically_verified'),
            validator_findings=verification.get('validator_findings'),
            authority_rule_id=authority_rule_id,
            full_semantic_entailment=semantic_literal),
        'verification_contract': verification.get('verification_contract'),
        'semantically_verified': verification.get('semantically_verified'),
        'full_semantic_entailment': semantic_literal or FULL_SEMANTIC_ENTAILMENT_NOT_VERIFIED,
        'binding_persisted': binding is not None,
    }


def verification_for_check(payload: dict, *, run_status=None) -> dict:
    """Map an industrial ``VerificationCheck`` payload onto the same shape.

    ``agreement`` is the source-agreement verdict of the industrial rules, ``compliance`` the
    in-range verdict; both exist for every one of the 350 live rows. ``unresolved`` agreement is
    the only one that maps to ``conflicted`` -- ``needs_review`` is "a difference was recorded, a
    human has to look", which WIKI_DOMAIN.md 1.4 forbids reading as an undecided conflict.
    """
    payload = payload if isinstance(payload, dict) else {}
    agreement = str(payload.get('agreement') or '').strip()
    if agreement == 'unresolved':
        assertion_status = 'conflicted'
    elif agreement in ('consistent', 'resolved_equivalent'):
        assertion_status = 'verified'
    elif agreement == 'insufficient_evidence' or str(payload.get('compliance') or '') == \
            'insufficient_evidence':
        assertion_status = 'insufficient'
    else:
        assertion_status = 'unverified'
    rules = [rule for rule in (payload.get('rules') or []) if isinstance(rule, dict)]
    rule_ids = [str(rule.get('rule_id')) for rule in rules if rule.get('rule_id')]
    rule_versions = {str(rule.get('rule_version')) for rule in rules if rule.get('rule_version')}
    binding = payload_binding(payload)
    return {
        'status': assertion_status,
        'source_agreement': agreement or None,
        'source_compliance': payload.get('compliance'),
        'checked_at': payload.get('measured_at') or payload.get('produced_at'),
        'checked_by': {'user_id': None, 'method': 'rule_engine'},
        'coverage': {'entity_key': {key: payload.get(key) for key in
                                    ('part_id', 'batch_id', 'operation_no', 'measurement_id')
                                    if payload.get(key) not in (None, '')},
                     'metric': payload.get('metric')},
        'rule_version': sorted(rule_versions)[0] if len(rule_versions) == 1 else None,
        'accounting': build_verification_accounting(
            source_integrity=payload.get('report_value') is not None and 'report_value 已记录'
            or None,
            binding=binding,
            verification_contract=None,
            semantically_verified=False,
            validator_findings=rule_ids),
        'verification_contract': None,
        'semantically_verified': False,
        'full_semantic_entailment': FULL_SEMANTIC_ENTAILMENT_NOT_VERIFIED,
        'binding_persisted': binding is not None,
        'issues': [issue for issue in (payload.get('issues') or []) if isinstance(issue, dict)],
        'rules': rules,
    }



# ================================================================ evidence reference projection

def _version_of(payload: dict) -> str | None:
    _, value = _first_present(payload, ('version', 'recorded_revision', 'applicable_revision',
                                        'source_revision', 'document_version'))
    return None if value is None else str(value)


def project_evidence_ref(space_id, node, *, run_id=None, binding=None, detected_at=None) -> dict:
    """Project one ``evidence_nodes`` row onto a ``wiki_evidence_refs`` row (plus a render block).

    The identity rules are the point of this function, so the three ways they can fail are all
    explicit and none of them is papered over:

    * **no snapshot** -> the fingerprint is run-scoped and the run is pinned
      (``run_scoped = (source_sha256 IS NULL)``, WIKI_DOMAIN.md 4.2 rule 1);
    * **no trustworthy source kind** -> the reference is ``run_scoped`` with
      ``SOURCE_SNAPSHOT_ABSENT`` rather than a guessed ``'doc'``/``'sql'`` (``source_kind`` is a
      closed vocabulary in the migration, so a guess would also be a lie with a schema behind it);
    * **no buildable locator** -> ``locator_kind='text_span'`` with the record id as its anchor so
      the NOT NULL locator column still holds something true, and ``source_validity_hint`` says the
      locator cannot be resolved (WIKI_API.md's ``WIKI_LOCATOR_UNAVAILABLE``).

    ``render`` carries the field names ``NodeDetail.vue`` actually reads, so the nine node types
    keep rendering after projection instead of collapsing into a generic JSON blob.
    """
    payload = node_payload(node)
    raw_type = (node.get('node_type') if isinstance(node, dict) else
                getattr(node, 'node_type', None))
    ref_key = (node.get('ref_key') if isinstance(node, dict) else getattr(node, 'ref_key', None))
    evidence_id = (node.get('evidence_id') if isinstance(node, dict) else
                   getattr(node, 'evidence_id', None))
    node_run_id = run_id or (node.get('run_id') if isinstance(node, dict) else
                             getattr(node, 'run_id', None))
    verdict = normalize_node_type(raw_type)
    node_type = verdict['node_type']
    resolved_binding = binding if isinstance(binding, dict) else payload_binding(payload)

    source_ref = source_ref_for(payload, node_type, ref_key)
    source_kind = source_kind_for(payload, node_type)
    snapshot, snapshot_field = source_snapshot(payload, node_type)
    excerpt = excerpt_of(payload, node_type)
    record_sha256 = record_sha256_for(payload, node_type, excerpt)
    record_id = record_id_for(payload, node_type, ref_key)
    locator_kind, locator = locator_for(payload, node_type, source_ref, ref_key)
    unresolved_locator = locator is None
    if unresolved_locator:
        # Keep the column's NOT NULL honest: a text_span anchored on the record id is a true
        # statement ("this is a span of this record"), unlike a fabricated pdf_region.
        locator_kind = 'text_span'
        locator = {'block_id': str(record_id or ref_key or evidence_id or 'unknown')}

    # `source_kind` and `source_ref` are mandatory columns. A node that names neither (a Claim, a
    # VerificationCheck) is carried by its run, and the run is pinned so the reference cannot be
    # reused by another run and silently acquire that run's source.
    if source_kind is None or not str(source_ref or '').strip():
        source_kind = source_kind or 'doc'
        source_ref = str(source_ref or (node_run_id or evidence_id or 'unresolved'))
        force_run_scoped = True
    else:
        force_run_scoped = snapshot is None

    if force_run_scoped:
        identity = evidence_identity(space_id, source_kind, source_ref, None, locator_kind, locator,
                                     record_sha256, run_id=node_run_id, run_scoped=True)
    else:
        identity = evidence_identity(space_id, source_kind, source_ref, snapshot, locator_kind,
                                     locator, record_sha256, run_scoped=False)

    provenance = node_provenance_incomplete(payload, node_type=node_type, detected_at=detected_at)
    if unresolved_locator and provenance['applies'] is False:
        provenance = provenance_incomplete(applies=True, missing_fields=['ref.locator'],
                                           reason_code=REASON_SOURCE_SNAPSHOT_ABSENT,
                                           detected_at=detected_at)
    elif unresolved_locator:
        provenance = {**provenance,
                      'missing_fields': sorted(set(provenance['missing_fields'])
                                               | {'ref.locator'})}

    return {
        **identity,
        'space_id': str(space_id),
        'evidence_id': evidence_id,
        'run_id': node_run_id,
        'raw_node_type': verdict['raw_type'],
        'node_type': node_type,
        'supported': verdict['supported'],
        'unsupported_reason': verdict['unsupported_reason'],
        'raw_node_types': raw_node_types_for(verdict['raw_type']),
        'excerpt': excerpt,
        'record_id': record_id,
        'source_snapshot_field': snapshot_field,
        'version': _version_of(payload),
        'unit': unit_of(payload),
        'record_scope': _record_scope_of(payload, node_type),
        'time_scope': _time_scope_of(payload),
        'binding': resolved_binding,
        'binding_persisted': resolved_binding is not None,
        'provenance_incomplete': provenance,
        'locator_resolved': not unresolved_locator,
        'source_validity_hint': 'WIKI_LOCATOR_UNAVAILABLE' if unresolved_locator else None,
        'projection_version': PROJECTION_VERSION,
        'render': render_for_node(raw_type, payload, ref_key=ref_key, node_type=node_type),
    }


def render_for_node(raw_node_type, payload, *, ref_key=None, node_type=None) -> dict:
    """The render block: exactly the fields ``NodeDetail.vue`` reads for this node type.

    Every key is a key the frontend already looks up (the file's own header comment at
    ``NodeDetail.vue:22-46`` lists them type by type), so a projected node renders like a live
    one. Keys that the payload does not have are omitted rather than filled with a placeholder:
    ``NodeDetail.vue`` renders a missing field as "—", and an invented empty string would be a
    claim that the source said nothing.
    """
    payload = payload if isinstance(payload, dict) else {}
    resolved = node_type or normalize_node_type(raw_node_type)['node_type']
    render = {'node_type': raw_node_type, 'ref_key': ref_key}
    fields = RENDER_FIELDS.get(resolved or '', ())
    for key in fields:
        if key in payload:
            render[key] = payload[key]
    render['payload'] = payload
    render['fallback_json'] = resolved is None
    return render


#: ``NodeDetail.vue``'s real reads per node type (lines 22-46 and the template branches).
RENDER_FIELDS = {
    'claim': ('text',),
    'sql_query': ('sql', 'bound_params', 'bound_params_redacted', 'sql_hash', 'source_snapshot_id'),
    'sql_row': ('batch_id', 'part_id', 'produced_at', 'recorded_revision', 'measurement_id',
                'operation_no', 'metric', 'value', 'unit', 'measured_at', 'method', 'quality_id',
                'report_id', 'quality_method', 'columns', 'rows', 'row_count'),
    'measurement': ('batch_id', 'part_id', 'produced_at', 'recorded_revision', 'measurement_id',
                    'operation_no', 'metric', 'value', 'unit', 'measured_at', 'method', 'quality_id',
                    'report_id', 'quality_method'),
    'document': ('title', 'document_id', 'document_version', 'origin', 'source_sha256',
                 'document_sha256', 'source_url'),
    'doc_block': ('quote', 'excerpt', 'text', 'title', 'page_start', 'page_end', 'page_no',
                  'section_path', 'retrieval_score', 'used_in_answer', 'page_url', 'source_url'),
    'document_fact': ('fact_kind', 'entity_name', 'entity_type', 'entity_id', 'operation_no',
                      'batch_id', 'raw_value', 'raw_unit', 'raw_header', 'normalized_value',
                      'normalized_unit', 'normalized_range', 'metric', 'method', 'measured_at',
                      'report_id', 'valid_from', 'valid_to', 'source_revision', 'approval_status',
                      'provenance', 'source_url', 'evidence_refs'),
    'verification_check': ('compliance', 'agreement', 'batch_id', 'part_id', 'operation_no',
                           'measurement_id', 'value', 'unit', 'normalized_value',
                           'normalized_unit', 'report_value', 'report_unit', 'recorded_revision',
                           'applicable_revision', 'measured_at', 'produced_at', 'method',
                           'report_id', 'report_fact_id', 'requirement_fact_id', 'issues', 'rules'),
    'conflict_record': ('conflict_id', 'conflict_type', 'metric', 'resolution_status', 'rule_id',
                        'rule_version', 'entity_key', 'comparison_context', 'normalized_values',
                        'left_fact_refs', 'right_fact_refs', 'selected_fact_ref', 'reason'),
    'authority_rule': ('rule_id', 'rule_version', 'registration', 'creator_label', 'approver_label',
                       'approval_reason', 'event_id'),
    'spec_clause': ('clause_id', 'text', 'metric', 'value', 'unit', 'valid_from', 'valid_to',
                    'entity_id', 'page_no', 'bbox', 'block_id'),
}


