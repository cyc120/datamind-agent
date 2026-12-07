"""Wiki projection relation vocabulary normalization and projected/derived relation builders."""
from __future__ import annotations

from .identity import project_evidence_ref
from .payload import edge_provenance_incomplete, provenance_incomplete
from .primitives import (
    DERIVATION_RULE_VERSION,
    DERIVED_RELATION_TYPES,
    PROJECTED_RELATION_TYPES,
    PROJECTION_VERSION,
    ProjectionError,
    RAW_TYPE_MAX,
    RELATION_ENDPOINT,
    RELATION_RAW_ALIASES,
    SYMMETRIC_RELATION_TYPES,
    UNSUPPORTED_TYPE_REASON,
)

# ================================================================ relations (3.2-3.4)

def relation_type_for(raw_edge_type) -> dict:
    """Map a raw ``edge_type`` onto the Wiki relation vocabulary, or refuse to.

    WIKI_DOMAIN.md 3.1: the vocabulary is the **union** of the two existing vocabularies, never a
    third one. An unrecognised type keeps ``raw_type``, gets ``relation_type=None``,
    ``supported=false`` and ``unsupported_reason='TYPE_NOT_IN_WIKI_VOCABULARY'`` -- it is still
    displayed (3.4 rule 4), just not mapped to the nearest known type and not allowed to take part
    in derivation or in a "verified" verdict.

    ``contradicts`` is the one legal rename: one meaning, two words since migration 019, and Wiki
    projects it as ``conflicts`` while keeping ``contradicts`` in ``raw_type`` (3.3).
    """
    raw = '' if raw_edge_type is None else str(raw_edge_type)
    if raw in PROJECTED_RELATION_TYPES:
        return {'raw_type': raw, 'relation_type': RELATION_RAW_ALIASES.get(raw, raw),
                'origin': 'projected', 'supported': True, 'unsupported_reason': None}
    if raw in DERIVED_RELATION_TYPES:
        # Not a raw edge word at all: a caller using a derived type as a raw type is asking for a
        # projection from an edge that cannot carry it.
        return {'raw_type': raw, 'relation_type': None, 'origin': 'projected', 'supported': False,
                'unsupported_reason': UNSUPPORTED_TYPE_REASON}
    return {'raw_type': raw, 'relation_type': None, 'origin': 'projected', 'supported': False,
            'unsupported_reason': UNSUPPORTED_TYPE_REASON}


def is_symmetric(relation_type) -> bool:
    return relation_type in SYMMETRIC_RELATION_TYPES


def canonical_endpoints(src_kind, src_id, dst_kind, dst_id, symmetric) -> tuple:
    """Put a symmetric relation in canonical endpoint order.

    ``wiki_relations`` stores the five undirected types with ``(src_kind, src_id) <= (dst_kind,
    dst_id)`` (a CHECK), so an unnormalised pair is an insert failure -- and, worse, two rows for
    one relation. A directed relation keeps its exact orientation: ``Claim --supports--> Chunk``
    is not the same statement as ``Chunk --supports--> Claim``.
    """
    if not symmetric:
        return (src_kind, src_id, dst_kind, dst_id)
    if (str(src_kind), str(src_id)) <= (str(dst_kind), str(dst_id)):
        return (src_kind, src_id, dst_kind, dst_id)
    return (dst_kind, dst_id, src_kind, src_id)


def endpoint_kind(resource_id) -> str | None:
    """``'entry'`` / ``'assertion'`` / ``'evidence_ref'`` from an id prefix, else ``None``."""
    if not isinstance(resource_id, str):
        return None
    prefix = resource_id.split('-', 1)[0]
    return {'wiki': 'entry', 'wassert': 'assertion', 'wev': 'evidence_ref'}.get(prefix)


def project_relation(raw_edge_type, src_id, dst_id, *, edge_id=None, run_id=None, weight=None,
                     src_kind=None, dst_kind=None, detected_at=None, basis_extra=None,
                     src_raw_id=None, dst_raw_id=None) -> dict:
    """One projected relation, shaped for ``wiki_relations``.

    ``src_id`` / ``dst_id`` must be ids the table admits: the migration's CHECK is literally
    ``^(wiki|wassert|wev)-[0-9a-f]{24}$``, so an ``evidence_edges`` endpoint (``ev-`` + hex16, or
    the content id ``n-`` + 20 hex, ``WIKI_DOMAIN.md`` 4.2 rule 2) **cannot** be stored as-is. Pass
    the ids that :func:`project_evidence_ref` produced -- the reusable ``wev-`` reference of each
    endpoint -- and put the raw per-run occurrence id in ``src_raw_id`` / ``dst_raw_id``, which
    lands in ``basis`` so the original record stays traceable. That split is the whole point of
    4.2 rule 2: one run = one occurrence record, one fingerprint = one reusable reference.

    ``entry_id`` / ``revision_id`` are **not** part of this object: the migration's composite
    foreign key binds a relation to the version that owns it, and versions are minted by the build
    step. What the projection layer owns is the part that can be decided from the evidence alone --
    the type, the raw type, the origin, the direction, the canonical order and the honest record
    of what is missing.
    """
    verdict = relation_type_for(raw_edge_type)
    relation_type = verdict['relation_type']
    resolved_src_kind = src_kind or endpoint_kind(src_id)
    resolved_dst_kind = dst_kind or endpoint_kind(dst_id)
    # The id FORMAT comes first: an ``ev-``/``n-`` endpoint (the per-run occurrence ids of
    # WIKI_DOMAIN.md 4.2 rule 2) is a format problem that the caller must fix by passing the
    # resolved ``wev-`` reference -- not an unknown kind.
    if not RELATION_ENDPOINT.match(str(src_id)) or not RELATION_ENDPOINT.match(str(dst_id)):
        raise ProjectionError('WIKI_RELATION_ENDPOINT_FORMAT',
                              '%s -> %s' % (src_id, dst_id))
    if resolved_src_kind is None or resolved_dst_kind is None:
        raise ProjectionError('WIKI_RELATION_ENDPOINT_UNKNOWN',
                              '%s -> %s' % (src_id, dst_id))
    if src_id == dst_id:
        raise ProjectionError('WIKI_RELATION_SELF_LOOP', str(src_id))
    symmetric = is_symmetric(relation_type)
    src_kind_out, src_id_out, dst_kind_out, dst_id_out = canonical_endpoints(
        resolved_src_kind, src_id, resolved_dst_kind, dst_id, symmetric)

    raw_type = verdict['raw_type']
    basis = {'source_table': 'evidence_edges', 'edge_id': edge_id, 'run_id': run_id,
             'raw_edge_type': raw_type, 'weight': None if weight is None else str(weight),
             'src_evidence_id': src_raw_id, 'dst_evidence_id': dst_raw_id}
    if len(raw_type) > RAW_TYPE_MAX:
        basis['raw_type_clipped_from'] = raw_type
    if basis_extra:
        basis.update(basis_extra)
    return {
        'relation_type': relation_type,
        'raw_type': raw_type[:RAW_TYPE_MAX] if raw_type else None,
        'origin': verdict['origin'],
        'is_symmetric': symmetric,
        'supported': verdict['supported'],
        'unsupported_reason': verdict['unsupported_reason'],
        'src_kind': src_kind_out, 'src_id': src_id_out,
        'dst_kind': dst_kind_out, 'dst_id': dst_id_out,
        'rule_version': DERIVATION_RULE_VERSION if verdict['origin'] == 'wiki_derived' else None,
        'derivation': None,
        'basis': basis,
        'basis_note': _relation_basis_note(verdict, run_id),
        'provenance_incomplete': edge_provenance_incomplete(detected_at=detected_at),
        'projection_version': PROJECTION_VERSION,
    }


def _relation_basis_note(verdict, run_id) -> str:
    parts = ['projected from evidence_edges.edge_type=%s' % verdict['raw_type']]
    if verdict['raw_type'] != (verdict['relation_type'] or ''):
        parts.append('projected as %s' % (verdict['relation_type'] or 'unsupported'))
    if run_id:
        parts.append('run %s' % run_id)
    return '; '.join(parts)


def project_run_relations(nodes, edges, space_id, *, run_id=None, detected_at=None) -> dict:
    """Project a whole run's edges, resolving each ``ev-`` endpoint to its reusable ``wev-`` id.

    This is the one place that wires the two halves together: :func:`project_evidence_ref` turns
    every node of the run into an evidence reference, and the resulting
    ``{evidence_id: evidence_ref_id}`` map is what :func:`project_relation` needs, because
    ``wiki_relations.src_id`` can only hold ``wiki-`` / ``wassert-`` / ``wev-`` ids.

    An edge whose endpoint has no projected reference is **dropped with a reason**, never emitted
    with a raw id: a relation pointing at an id the schema refuses is worse than a reported gap.
    """
    refs = [project_evidence_ref(space_id, node, run_id=run_id, detected_at=detected_at)
            for node in nodes or ()]
    id_map = {ref['evidence_id']: ref['evidence_ref_id'] for ref in refs
              if ref.get('evidence_id')}
    relations, dropped = [], []
    for edge in edges or ():
        raw_src = edge.get('src_evidence_id') if isinstance(edge, dict) else \
            getattr(edge, 'src_evidence_id', None)
        raw_dst = edge.get('dst_evidence_id') if isinstance(edge, dict) else \
            getattr(edge, 'dst_evidence_id', None)
        raw_type = edge.get('edge_type') if isinstance(edge, dict) else \
            getattr(edge, 'edge_type', None)
        edge_id = edge.get('edge_id') if isinstance(edge, dict) else getattr(edge, 'edge_id', None)
        weight = edge.get('weight') if isinstance(edge, dict) else getattr(edge, 'weight', None)
        src = id_map.get(raw_src)
        dst = id_map.get(raw_dst)
        if src is None or dst is None:
            dropped.append({'edge_id': edge_id, 'edge_type': raw_type,
                            'src_evidence_id': raw_src, 'dst_evidence_id': raw_dst,
                            'missing_endpoints': [value for value, resolved in
                                                  ((raw_src, src), (raw_dst, dst))
                                                  if resolved is None],
                            'reason_code': 'RELATION_ENDPOINT_NOT_PROJECTED'})
            continue
        relation = project_relation(raw_type, src, dst, edge_id=edge_id, run_id=run_id,
                                    weight=weight, detected_at=detected_at,
                                    src_raw_id=raw_src, dst_raw_id=raw_dst)
        relation['src_evidence_id'] = raw_src
        relation['dst_evidence_id'] = raw_dst
        relations.append(relation)
    return {'evidence_refs': refs, 'relations': relations, 'dropped_edges': dropped,
            'counts': {'evidence_refs': len(refs), 'relations': len(relations),
                       'dropped_edges': len(dropped),
                       'unsupported_relations': sum(1 for rel in relations
                                                    if not rel['supported'])}}


def project_derived_relation(relation_type, src_id, dst_id, *, inputs, src_kind=None,
                             dst_kind=None, basis_note=None) -> dict:
    """One of the eight Wiki-derived relations (3.2 #14-#21).

    These come from **no edge**, so ``raw_type`` must be NULL (the migration forbids it otherwise),
    ``origin`` must be ``wiki_derived``, and a ``rule_version`` plus a ``derivation`` record
    carrying the same ``rule_version`` are mandatory so a historical version can reproduce the
    derivation (WIKI_DOMAIN.md 3.3).
    """
    if relation_type not in DERIVED_RELATION_TYPES:
        raise ProjectionError('WIKI_DERIVED_TYPE_UNKNOWN', str(relation_type))
    resolved_src_kind = src_kind or endpoint_kind(src_id)
    resolved_dst_kind = dst_kind or endpoint_kind(dst_id)
    if resolved_src_kind is None or resolved_dst_kind is None:
        raise ProjectionError('WIKI_RELATION_ENDPOINT_UNKNOWN', '%s -> %s' % (src_id, dst_id))
    if not isinstance(inputs, (list, tuple)) or not inputs:
        raise ProjectionError('WIKI_DERIVATION_INPUTS_EMPTY', str(relation_type))
    symmetric = is_symmetric(relation_type)
    src_kind_out, src_id_out, dst_kind_out, dst_id_out = canonical_endpoints(
        resolved_src_kind, src_id, resolved_dst_kind, dst_id, symmetric)
    return {
        'relation_type': relation_type,
        'raw_type': None,
        'origin': 'wiki_derived',
        'is_symmetric': symmetric,
        'supported': True,
        'unsupported_reason': None,
        'src_kind': src_kind_out, 'src_id': src_id_out,
        'dst_kind': dst_kind_out, 'dst_id': dst_id_out,
        'rule_version': DERIVATION_RULE_VERSION,
        'derivation': {'rule_version': DERIVATION_RULE_VERSION, 'inputs': list(inputs)},
        'basis': {'source_table': None, 'edge_id': None, 'run_id': None, 'raw_edge_type': None},
        'basis_note': basis_note,
        'provenance_incomplete': provenance_incomplete(applies=False),
        'projection_version': PROJECTION_VERSION,
    }


