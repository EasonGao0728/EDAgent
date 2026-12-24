"""Version-qualified, content-addressed keyword RAG; references never override state.

Combines:
1. Built-in `dsh/knowledge/index.json` registry (strict hash & backend_version checks).
2. Verified 86-entry expert physical-design KB (`research/physical_design_kb/EDA-PD-Bridge`),
   strictly fail-closed on unreviewed backend versions and tampered index hashes,
   with opt-out switch `EDAGENT_DISABLE_PD_KB=1`.
"""
from __future__ import annotations

import functools
import os
import sys
from pathlib import Path

from . import main_task as task
from .common import digest


@functools.lru_cache(maxsize=4)
def _load_pd_kb_runtime(kb_mode: str = 'consolidated'):
    """Lazily load and cache PD03Retriever ('consolidated' or 'pd03_baseline') + reviewed backend versions."""
    bridge_root = task.ROOT / 'research' / 'physical_design_kb' / 'EDA-PD-Bridge'
    if not (bridge_root / 'python' / 'kb_bridge.py').is_file():
        return None
    prev_dont_write = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        s = str(bridge_root)
        if s not in sys.path:
            sys.path.append(s)
        from python import kb_bridge  # noqa: WPS433

        retriever, meta = kb_bridge.build_retriever(kb_mode=kb_mode)
        reviewed_versions = set()
        for entry in retriever.raw_entries:
            for bv in entry.get('applicability', {}).get('backend_versions', []):
                if bv and bv != '*':
                    reviewed_versions.add(str(bv))
        return {
            'kb_bridge': kb_bridge,
            'retriever': retriever,
            'meta': meta,
            'kb_mode': kb_mode,
            'reviewed_versions': frozenset(reviewed_versions),
        }
    finally:
        sys.dont_write_bytecode = prev_dont_write


def resolve_ablation_arm() -> tuple[str, str | None]:
    """Resolve active EDA-PD-07 ablation arm and corresponding kb_mode from environment variables."""
    if os.environ.get('EDAGENT_DISABLE_PD_KB') == '1':
        return 'G0_no_kb', None
    arm = str(os.environ.get('EDAGENT_ABLATION_ARM') or '').strip()
    if arm == 'G0_no_kb':
        return 'G0_no_kb', None
    if arm == 'G1_static_kb':
        return 'G1_static_kb', 'pd03_baseline'
    if arm == 'G2_static_kb_plus_dual_reflexion':
        return 'G2_static_kb_plus_dual_reflexion', 'consolidated'
    return 'default_consolidated', 'consolidated'


def _retrieve_from_pd_kb(state, raw_query, version, backend_version, legacy_reviewed_versions, legacy_excluded):
    """Query the verified expert KB under strict fail-closed version, integrity, and ablation-arm guards."""
    arm, kb_mode = resolve_ablation_arm()
    if kb_mode is None:
        return None
    # Fail closed if the built-in registry detected tampered/unreviewed file hashes.
    if any(x.get('reason') == 'unreviewed_content_hash' for x in legacy_excluded):
        return None
    rt = _load_pd_kb_runtime(kb_mode)
    if rt is None:
        return None

    all_reviewed = legacy_reviewed_versions | rt['reviewed_versions']
    if backend_version not in all_reviewed:
        return {
            'status': 'no_match',
            'hits': [],
            'excluded': [{
                'source_ref': 'research/physical_design_kb/EDA-PD-08/data/kb_assets_consolidated_v1.json',
                'reason': 'document_backend_incompatible',
            }],
            'admitted_entries': rt['meta']['admitted_count'],
            'ablation_arm': arm,
            'kb_mode': kb_mode,
        }

    contract = state.get('contract', {})
    case_manifest = contract.get('case_manifest') or {}
    pdk = contract.get('pdk') or case_manifest.get('pdk')
    req = {
        'schema_version': 'pd02-retrieval-request-v1',
        'query': raw_query,
        'backend_version': backend_version,
        'state_id': task.state_id(state),
        'filters': {
            'pdk': pdk,
            'stage': None,
            'case_id': contract.get('case_id'),
            'macro_count': None,
            'include_cross_case': True,
        },
        'top_k': 3,
        'min_score': 0.25,
    }
    resp = rt['retriever'].retrieve(req)
    by_id = {e['entry_id']: e for e in rt['retriever'].raw_entries}
    norm_hits = []
    for h in resp.get('hits', []):
        src = by_id.get(h.get('entry_id', ''))
        ver = (src or {}).get('verification', {})
        norm_hits.append({
            'chunk_id': h['chunk_id'],
            'entry_id': h.get('entry_id'),
            'source_ref': h['source_ref'],
            'section_or_page': h['section_or_page'],
            'content_version': h['content_version'],
            'applicable_backend_versions': h.get('applicable_backend_versions', []),
            'reviewed_at': ver.get('reviewed_at') or ver.get('verified_at'),
            'backend_version': backend_version,
            'text': h['text'],
            'score': h['score'],
            'source_layer': 'physical_design_kb',
        })
    return {
        'status': resp['status'],
        'hits': norm_hits,
        'excluded': resp.get('excluded', []),
        'admitted_entries': rt['meta']['admitted_count'],
        'ablation_arm': arm,
        'kb_mode': kb_mode,
    }


def retrieve(folder, state, query, version):
    raw_query = str(query or '')
    backend_version = state['contract']['backend_version']
    if version and version != backend_version:
        return {'status': 'incompatible_version', 'hits': [], 'backend_version': backend_version}

    source = task.ROOT / 'dsh/knowledge/index.json'
    entries = task.load(source)['entries'] if source.is_file() else []
    legacy_reviewed_versions = {
        str(bv) for e in entries for bv in e.get('backend_versions', []) if bv and bv != '*'
    }

    aliases = {
        '网表': 'netlist', '布局': 'placement', '回读': 'readback', '导出': 'def', '合法': 'validation',
        '约束': 'constraints', '轨道': 'tracks', '质量': 'quality', '修复': 'repair', '短路': 'short',
    }
    norm_query = raw_query
    for cn, en in aliases.items():
        norm_query = norm_query.replace(cn, ' ' + en + ' ')
    terms = norm_query.lower().split()
    hits = []
    excluded = []
    for e in entries:
        if state['contract']['case_id'] not in e['case_ids']:
            continue
        if state['contract']['goal'] not in e['goals']:
            continue
        if backend_version not in e['backend_versions']:
            excluded.append({'source_ref': e['path'], 'reason': 'document_backend_incompatible'})
            continue
        path = (task.ROOT / e['path']).resolve()
        if not path.is_relative_to((task.ROOT / 'dsh/knowledge').resolve()):
            raise ValueError('Knowledge path outside registry')
        if not path.exists() or task.file_ref(path)['sha256'] != e['sha256']:
            excluded.append({'source_ref': e['path'], 'reason': 'unreviewed_content_hash'})
            continue
        lines = path.read_text(encoding='utf-8').splitlines()
        for i in range(0, len(lines), 14):
            text = '\n'.join(lines[i:i + 14])
            score = sum(term in text.lower() for term in terms)
            if score:
                hits.append({
                    'chunk_id': e['sha256'] + ':' + str(i + 1),
                    'source_ref': e['path'],
                    'section_or_page': f'lines {i + 1}-{min(i + 14, len(lines))}',
                    'content_version': e['sha256'],
                    'applicable_backend_versions': e['backend_versions'],
                    'reviewed_at': e['reviewed_at'],
                    'backend_version': backend_version,
                    'text': text,
                    'score': score,
                })

    pd_kb = _retrieve_from_pd_kb(
        state, raw_query, version, backend_version, legacy_reviewed_versions, excluded
    )
    pd_kb_active = pd_kb is not None
    pd_kb_entries = pd_kb['admitted_entries'] if pd_kb else 0
    if pd_kb:
        if pd_kb.get('excluded'):
            excluded.extend(pd_kb['excluded'])
        seen_chunks = {h['chunk_id'] for h in hits}
        for ph in pd_kb.get('hits', []):
            if ph['chunk_id'] not in seen_chunks:
                seen_chunks.add(ph['chunk_id'])
                hits.append(ph)

    hits.sort(key=lambda h: -float(h['score']))
    total = len(hits)
    if hits:
        status = 'matched'
    elif pd_kb and pd_kb.get('status') == 'incompatible_version':
        status = 'incompatible_version'
    else:
        status = 'no_match'

    arm_name, _ = resolve_ablation_arm()
    result = {
        'status': status,
        'hits': hits[:3],
        'total_matches': total,
        'truncated': total > 3,
        'excluded': excluded,
        'authority': 'reference_data_only',
        'backend_version': backend_version,
        'state_id': task.state_id(state),
        'pd_kb_active': pd_kb_active,
        'pd_kb_entries': pd_kb_entries,
        'ablation_arm': arm_name,
    }
    directory = Path(folder) / 'retrieval'
    directory.mkdir(exist_ok=True)
    target = directory / (digest(result) + '.json')
    task.save(target, result)
    return {**result, 'evidence_ref': str(target)}
