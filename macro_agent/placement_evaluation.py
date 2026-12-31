"""Trusted evaluation for iEDA placement candidates across registered cases.

Supports the original dual-SRAM case (sky130_sram_pair) by default and any
other case supplying a validated case_spec manifest (matched IO/terminals,
timing summary filenames, power units, and normalized QoR weights). Also
computes placement cost-effectiveness ledgers and proxy-vs-postroute PPA
rank fidelity (Spearman rho, Kendall tau-b, and top-k hit rate).
"""
from collections import Counter
import hashlib
import math
import re
import time

from .common import read_json, write_json
from .placement_policy import CASE, ORIGINAL, PROTOCOL


WEIGHTS = {'power_mw': .25, 'setup_wns_deficit': .25, 'setup_tns_deficit': .20,
           'cell_area_um2': .10, 'wire_um': .10, 'drv_nets_sum': .10}

DEFAULT_CASE_SPEC = {
    'case': CASE,
    'protocol': PROTOCOL,
    'matched_io_shapes': 236,
    'matched_terminals': 674,
    'summary_setup': 'dual_sram.summary.gz',
    'summary_hold': 'dual_sram_hold.summary.gz',
    'power_unit_marker': 'Power Units = 1mW',
    'original_sources': ORIGINAL,
    'weights': WEIGHTS,
}

CASE_SPECS = {
    CASE: dict(DEFAULT_CASE_SPEC),
}


def resolve_case_spec(state_or_spec=None):
    """Resolve and validate a case evaluation spec; defaults to sky130_sram_pair."""
    if state_or_spec is None:
        return dict(DEFAULT_CASE_SPEC)
    if isinstance(state_or_spec, str):
        if state_or_spec not in CASE_SPECS:
            raise ValueError('Unregistered placement evaluation case: ' + state_or_spec)
        return dict(CASE_SPECS[state_or_spec])
    if not isinstance(state_or_spec, dict):
        raise ValueError('Invalid placement case spec')
    raw = state_or_spec.get('case_spec') if isinstance(state_or_spec.get('case_spec'), dict) else state_or_spec
    case_name = raw.get('case') or state_or_spec.get('case') or CASE
    if case_name in CASE_SPECS and not any(
        k in raw for k in ('matched_io_shapes', 'matched_terminals', 'summary_setup', 'summary_hold')
    ):
        base = dict(CASE_SPECS[case_name])
        if isinstance(raw.get('weights'), dict):
            base['weights'] = raw['weights']
        if isinstance(raw.get('protocol'), str):
            base['protocol'] = raw['protocol']
        if isinstance(raw.get('original_sources'), dict):
            base['original_sources'] = raw['original_sources']
        return _validate_case_spec(base)
    spec = {
        'case': case_name,
        'protocol': raw.get('protocol') or state_or_spec.get('protocol') or PROTOCOL,
        'matched_io_shapes': raw.get('matched_io_shapes'),
        'matched_terminals': raw.get('matched_terminals'),
        'summary_setup': raw.get('summary_setup') or f'{case_name}.summary.gz',
        'summary_hold': raw.get('summary_hold') or f'{case_name}_hold.summary.gz',
        'power_unit_marker': raw.get('power_unit_marker') or 'Power Units = 1mW',
        'original_sources': raw.get('original_sources') or state_or_spec.get('original_sources') or ORIGINAL,
        'weights': raw.get('weights') or state_or_spec.get('weights') or WEIGHTS,
    }
    return _validate_case_spec(spec)


def _validate_case_spec(spec):
    if not isinstance(spec.get('case'), str) or not re.fullmatch(r'[A-Za-z0-9_.-]{2,80}', spec['case']):
        raise ValueError('Invalid case identifier in placement case spec')
    if not isinstance(spec.get('protocol'), str) or not spec['protocol'].strip():
        raise ValueError('Missing protocol in placement case spec')
    for count_key in ('matched_io_shapes', 'matched_terminals'):
        v = spec.get(count_key)
        if type(v) is not int or v <= 0:
            raise ValueError('Placement case spec requires positive integer ' + count_key)
    for fname_key in ('summary_setup', 'summary_hold'):
        if not isinstance(spec.get(fname_key), str) or not spec[fname_key].strip():
            raise ValueError('Placement case spec missing ' + fname_key)
    weights = spec.get('weights')
    if (not isinstance(weights, dict) or not weights
            or any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in weights.values())):
        raise ValueError('Invalid QoR weights in placement case spec')
    if abs(sum(weights.values()) - 1.0) > 1e-6:
        raise ValueError('Placement QoR weights must sum to 1.0')
    return spec


def value(pattern, text, cast=float):
    match = re.search(pattern, text, re.M)
    if not match:
        raise ValueError('Missing downstream report field ' + pattern)
    return cast(match[1])


def metrics(r, spec=None):
    cfg = resolve_case_spec(spec)
    if (r.get('matched_io_shapes') != cfg['matched_io_shapes']
            or r.get('matched_terminals') != cfg['matched_terminals']):
        raise ValueError('Missing endpoint or physical IO identity evidence')
    reports = r['reports']
    drc = reports['drc.rpt']
    count = 0 if 'No DRC violations were found' in drc else value(r'Total Violations\s*:\s*(\d+)', drc, int)
    types = dict(Counter(re.findall(r'^([A-Za-z][A-Za-z0-9 _/-]*):\s*\(', drc, re.M)))
    classified = sum(types.values())
    if classified > count:
        raise ValueError('DRC marker count exceeds native total')
    if classified < count:
        types['未分类（原生报告）'] = count - classified
    power = reports['power.rpt']
    if cfg['power_unit_marker'] not in power:
        raise ValueError('Unrecognized power units')
    m = {k: r[k] for k in ('wire_um', 'vias', 'area_std_um2', 'area_macro_um2', 'routed_nets', 'route_nets')}
    m.update(
        cell_area_um2=r['area_std_um2'] + r['area_macro_um2'],
        die_area_um2=value(r'^die_area\s+([\d.]+)', reports['design.tsv']),
        grid_off_macros=sum(any(x) for x in r['grid_delta_dbu'].values()),
        drc_count=count,
        drc_types=types,
        connectivity_clean='Found no problems or warnings.' in reports['connectivity.rpt'],
        engine_errors=len(r['engine_errors']),
    )
    for k, name in [('power_mw', 'Power'), ('internal_mw', 'Internal Power'),
                    ('switching_mw', 'Switching Power'), ('leakage_mw', 'Leakage Power')]:
        m[k] = value('^Total ' + name + r':\s*([\d.eE+-]+)', power)
    setup_file, hold_file = cfg['summary_setup'], cfg['summary_hold']
    for phase, filename in [('setup', setup_file), ('hold', hold_file)]:
        for k, label, cast in [('wns', r'WNS \(ns\)', float), ('tns', r'TNS \(ns\)', float),
                               ('violating_paths', 'Violating Paths', int), ('paths', 'All Paths', int)]:
            m[phase + '_' + k] = value(label + r':\|\s*([-\d.]+)', reports[filename], cast)
    for field in ('max_cap', 'max_tran', 'max_fanout'):
        m[field] = value(r'^\|\s*' + field + r'\s*\|\s*(\d+)', reports[setup_file], int)
    m.update(
        setup_wns_deficit=max(0., -m['setup_wns']),
        setup_tns_deficit=max(0., -m['setup_tns']),
        drv_nets_sum=m['max_cap'] + m['max_tran'] + m['max_fanout'],
    )
    if (not m['setup_paths'] or not m['hold_paths']
            or abs(m['power_mw'] - m['internal_mw'] - m['switching_mw'] - m['leakage_mw']) > 1e-5):
        raise ValueError('Incomplete timing or inconsistent power breakdown')
    return m


def gates(t):
    m = t['ppa']
    return (m['engine_errors'], int(not m['connectivity_clean']), m['route_nets'] - m['routed_nets'],
            m['drc_count'], m['grid_off_macros'], max(0., -m['hold_tns']))


def rank(t):
    return (*gates(t), t['score'])


def _average_ranks(values):
    indexed = sorted(enumerate(values), key=lambda pair: pair[1])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(indexed):
        j = i + 1
        while j < len(indexed) and abs(indexed[j][1] - indexed[i][1]) <= 1e-12:
            j += 1
        avg_rank = (i + 1 + j) / 2.0
        for k in range(i, j):
            ranks[indexed[k][0]] = avg_rank
        i = j
    return ranks


def spearman_rho(xs, ys):
    """Exact Spearman rank correlation with average-rank tie handling."""
    if len(xs) != len(ys) or len(xs) < 2:
        return None
    rx = _average_ranks(xs)
    ry = _average_ranks(ys)
    mx = sum(rx) / len(rx)
    my = sum(ry) / len(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    dx = math.sqrt(sum((a - mx) ** 2 for a in rx))
    dy = math.sqrt(sum((b - my) ** 2 for b in ry))
    if dx == 0.0 or dy == 0.0:
        return None
    return round(max(-1.0, min(1.0, num / (dx * dy))), 6)


def kendall_tau_b(xs, ys):
    """Exact Kendall tau-b rank correlation with tie correction."""
    n = len(xs)
    if n != len(ys) or n < 2:
        return None
    concordant = discordant = ties_x = ties_y = 0
    for i in range(n):
        for j in range(i + 1, n):
            dx = xs[i] - xs[j]
            dy = ys[i] - ys[j]
            sx = 0 if abs(dx) <= 1e-12 else (1 if dx > 0 else -1)
            sy = 0 if abs(dy) <= 1e-12 else (1 if dy > 0 else -1)
            if sx != 0 and sy != 0:
                if sx == sy:
                    concordant += 1
                else:
                    discordant += 1
            elif sx == 0 and sy != 0:
                ties_x += 1
            elif sx != 0 and sy == 0:
                ties_y += 1
    denom = math.sqrt((concordant + discordant + ties_x) * (concordant + discordant + ties_y))
    if denom == 0.0:
        return None
    return round(max(-1.0, min(1.0, (concordant - discordant) / denom)), 6)


def rank_fidelity(proxy_values, target_values):
    """Compute Spearman rho, Kendall tau-b, and Top-1/Top-3 agreement (lower is better)."""
    pairs = [
        (float(p), float(t))
        for p, t in zip(proxy_values, target_values)
        if isinstance(p, (int, float)) and not isinstance(p, bool) and math.isfinite(p)
        and isinstance(t, (int, float)) and not isinstance(t, bool) and math.isfinite(t)
    ]
    n = len(pairs)
    if n < 2:
        return {
            'status': 'insufficient_candidates',
            'n': n,
            'spearman_rho': None,
            'kendall_tau_b': None,
            'top_1_match': None,
            'top_3_hit_rate': None,
        }
    xs = [p for p, _ in pairs]
    ys = [t for _, t in pairs]
    best_proxy_val = min(xs)
    best_target_val = min(ys)
    best_proxy_idxs = {i for i, v in enumerate(xs) if abs(v - best_proxy_val) <= 1e-12}
    best_target_idxs = {i for i, v in enumerate(ys) if abs(v - best_target_val) <= 1e-12}
    top_1_match = bool(best_proxy_idxs & best_target_idxs)
    top_3_hit_rate = None
    if n >= 3:
        proxy_order = sorted(range(n), key=lambda i: xs[i])[:3]
        target_order = sorted(range(n), key=lambda i: ys[i])[:3]
        top_3_hit_rate = round(len(set(proxy_order) & set(target_order)) / 3.0, 4)
    return {
        'status': 'computed',
        'n': n,
        'spearman_rho': spearman_rho(xs, ys),
        'kendall_tau_b': kendall_tau_b(xs, ys),
        'top_1_match': top_1_match,
        'top_3_hit_rate': top_3_hit_rate,
    }


def proxy_ppa_fidelity(candidates):
    """Compare L0/L1 placement proxies (native/DEF HPWL) against L3 post-route PPA."""
    if not candidates or len(candidates) < 2:
        return {
            'schema_version': 'proxy-ppa-fidelity-v1',
            'status': 'insufficient_candidates',
            'candidate_count': len(candidates or []),
            'comparisons': [],
        }
    # Assign ordinal gate-aware postroute rank (1 = best candidate under rank())
    ordered = sorted(range(len(candidates)), key=lambda i: rank(candidates[i]))
    postroute_ordinal = [0] * len(candidates)
    for pos, idx in enumerate(ordered, start=1):
        postroute_ordinal[idx] = pos

    def _proxy(c, key):
        hpwl = c.get('hpwl') or {}
        if key in hpwl:
            return hpwl.get(key)
        values = c.get('values') or {}
        return values.get(key)

    def _target(c, idx, key):
        if key == 'postroute_rank':
            return postroute_ordinal[idx]
        if key == 'qor_score':
            return c.get('score')
        ppa = c.get('ppa') or c.get('values') or {}
        return ppa.get(key)

    comparisons = []
    for proxy_key in ('native_hpwl_um', 'def_hpwl_um'):
        p_vals = [_proxy(c, proxy_key) for c in candidates]
        if sum(isinstance(v, (int, float)) for v in p_vals) < 2:
            continue
        for target_key in ('postroute_rank', 'qor_score', 'wire_um', 'power_mw', 'drc_count', 'setup_wns_deficit'):
            t_vals = [_target(c, i, target_key) for i, c in enumerate(candidates)]
            stats = rank_fidelity(p_vals, t_vals)
            if stats['status'] == 'computed':
                comparisons.append({
                    'proxy_metric': proxy_key,
                    'target_metric': target_key,
                    'direction': 'lower_is_better',
                    **stats,
                })
    return {
        'schema_version': 'proxy-ppa-fidelity-v1',
        'status': 'computed' if comparisons else 'insufficient_metrics',
        'candidate_count': len(candidates),
        'comparisons': comparisons,
    }


def _sum_finite(values):
    nums = [float(v) for v in values if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)]
    return round(sum(nums), 4) if nums else None


def placement_cost_summary(candidates):
    """Aggregate LLM token and native EDA compute cost per 1% QoR improvement."""
    if not candidates:
        return None
    prompt_vals, output_vals, total_vals, wall_vals = [], [], [], []
    macro_s, std_s, flow_s = [], [], []
    proposal_calls = 0
    for c in candidates:
        usage = c.get('usage') or {}
        if isinstance(usage, dict) and usage:
            proposal_calls += 1
            prompt_vals.append(usage.get('prompt_tokens'))
            output_vals.append(usage.get('output_tokens'))
            tok = usage.get('total_tokens')
            if tok is None and isinstance(usage.get('prompt_tokens'), (int, float)) and isinstance(usage.get('output_tokens'), (int, float)):
                tok = usage['prompt_tokens'] + usage['output_tokens']
            total_vals.append(tok)
            wall_vals.append(usage.get('wall_seconds'))
        sec = c.get('stage_seconds') or {}
        if isinstance(sec, dict):
            macro_s.append(sec.get('macro'))
            std_s.append(sec.get('standard'))
            flow_s.append(sec.get('flow'))
        vals = c.get('values') or {}
        if isinstance(vals, dict) and vals.get('flow_s') is not None:
            flow_s.append(vals.get('flow_s'))

    total_tokens = _sum_finite(total_vals)
    macro_total = _sum_finite(macro_s)
    std_total = _sum_finite(std_s)
    flow_total = _sum_finite(flow_s)
    native_total = _sum_finite([v for v in (macro_total, std_total) if v is not None])
    if flow_total is not None and (native_total is None or flow_total > native_total):
        native_total = flow_total

    baseline_score = candidates[0].get('score')
    eligible = [c for c in candidates if c.get('slot') != 'repeat' and isinstance(c.get('score'), (int, float))]
    best_cand = min(eligible, key=rank) if eligible and all('ppa' in c for c in eligible) else (
        min(eligible, key=lambda c: c['score']) if eligible else None
    )
    best_score = best_cand.get('score') if best_cand else None
    qor_gain = None
    if isinstance(baseline_score, (int, float)) and baseline_score > 0 and isinstance(best_score, (int, float)):
        qor_gain = round((baseline_score - best_score) / baseline_score, 6)
    tokens_per_1pct = (
        round(total_tokens / (qor_gain * 100.0), 1)
        if total_tokens is not None and qor_gain is not None and qor_gain > 0
        else None
    )
    seconds_per_1pct = (
        round(native_total / (qor_gain * 100.0), 2)
        if native_total is not None and qor_gain is not None and qor_gain > 0
        else None
    )
    return {
        'schema_version': 'placement-cost-ledger-v1',
        'candidate_count': len(candidates),
        'proposal_calls': proposal_calls,
        'prompt_tokens': _sum_finite(prompt_vals),
        'output_tokens': _sum_finite(output_vals),
        'total_tokens': total_tokens,
        'model_wall_seconds': _sum_finite(wall_vals),
        'macro_seconds': macro_total,
        'standard_seconds': std_total,
        'total_native_seconds': native_total,
        'baseline_score': baseline_score,
        'best_slot': best_cand.get('slot') if best_cand else None,
        'best_score': best_score,
        'best_qor_gain_ratio': qor_gain,
        'tokens_per_1pct_qor_gain': tokens_per_1pct,
        'native_seconds_per_1pct_qor_gain': seconds_per_1pct,
    }


def verified_hpwl(folder, trial, native):
    result = native["result"]
    units = result["units"]
    if units <= 0:
        raise ValueError("Invalid DEF units")
    output = {"native_hpwl_um": result["backend"]["hpwl_dbu"] / units}
    audit_file = folder / "audits" / (trial["slot"] + ".json")
    if audit_file.is_file():
        audit = read_json(audit_file)
        if (audit["units"] != units or audit["def_sha256"] != trial["def_sha256"]
                or audit["hpwl_dbu"] != trial.get("def_hpwl_dbu", audit["hpwl_dbu"])):
            raise ValueError("Unmatched DEF pin HPWL audit: " + trial["slot"])
        output["def_hpwl_um"] = audit["hpwl_dbu"] / units
    return output


def placement_result(folder, state, trial, raw, baseline, spec=None):
    """Bind the two native receipts to the exact submitted placement build."""
    cfg = resolve_case_spec(spec or state)
    slot = trial["slot"]
    if not re.fullmatch(r'[a-zA-Z0-9_-]+', slot):
        raise ValueError("Invalid placement slot")
    native = read_json(folder / "receipts" / (slot + ".json"))
    req = native["request"]
    result = native["result"]
    layout = folder / "artifacts" / slot / "iPL_result.def"
    patch = (folder / "patches" / (slot + ".patch")).read_bytes()
    if not (state["case"] == req["case"] == cfg["case"] and state["protocol"] == req["protocol"] == cfg["protocol"]
            and state["weights"] == cfg["weights"] and req == trial["request"] and req["slot"] == slot
            and native["status"] == raw["status"] == "completed"
            and native["job_id"] == trial["job_id"] == raw["job_id"] == req["job_id"]
            and native["original_sources"] == cfg["original_sources"] and patch == native["patch"].encode("utf-8")
            and native["policy"] == trial["policy"] == req["policy"]
            and native["binary_sha256"] == trial["binary_sha256"]
            and native["protocol_sha256"] == state["protocol_sha256"]
            and raw["protocol_sha256"] == state.get("postroute_protocol", raw["protocol_sha256"])
            and result["files"]["result/iPL_result.def"] == raw["def_sha256"] == trial["def_sha256"] == hashlib.sha256(layout.read_bytes()).hexdigest()
            and result["readback_equal"] and result["independent"]["passed"]
            and result["macro_check"]["passed"] and result["backend"]["placement_checks_passed"]):
        raise ValueError("Placement identity or validation mismatch: " + slot)
    m = metrics(raw, spec=cfg)
    base = m if slot == "baseline" else baseline
    score = sum(weight * m[k] / base[k] for k, weight in cfg["weights"].items())
    return dict(
        hpwl=verified_hpwl(folder, trial, native),
        patch_sha256=hashlib.sha256(patch).hexdigest(),
        stage_seconds=result["stage_seconds"],
        slot=slot,
        job_id=raw["job_id"],
        round=trial["round"],
        operator=trial["operator"],
        parents=trial.get("parents", []),
        policy=req["policy"],
        binary_sha256=native["binary_sha256"],
        def_sha256=raw["def_sha256"],
        protocol_sha256=raw["protocol_sha256"],
        receipt="postroute/" + slot + ".json",
        ppa=m,
        gates=list(gates({"ppa": m})),
        score=score,
    )


def assess_placement(path, state, trial, *, wait=True, evidence_root=None, spec=None):
    """Measure a research candidate before delivery, or resume its existing job."""
    from .remote_client import placement_trial
    target = path / "postroute" / (trial["slot"] + ".json")
    if target.exists():
        raw = read_json(target)
    else:
        raw = placement_trial(dict(action="postroute_start", job_id=trial["job_id"]))
        while raw["status"] == "running":
            if not wait:
                return False
            time.sleep(4)
            raw = placement_trial(dict(action="postroute_status", job_id=trial["job_id"]))
        if raw["status"] != "completed":
            trial.update(status=raw["status"], error=raw.get("error", raw["status"]))
            return False
    evaluated = placement_result(evidence_root or path, state, trial, raw, state["trials"][0].get("ppa"), spec=spec)
    if not target.exists():
        write_json(target, raw)
    state.setdefault("postroute_protocol", evaluated["protocol_sha256"])
    trial.update(ppa=evaluated["ppa"], score=evaluated["score"])
    return True


def _is_supported_campaign(state):
    if state.get("search_metric") != "postroute_ppa":
        return False
    if (state.get("case"), state.get("protocol")) == (CASE, PROTOCOL):
        return True
    return isinstance(state.get("case_spec"), dict)


def placement_report(run):
    for folder in (run, run / "placement-maker-ppa"):
        if not (folder / "campaign.json").is_file():
            continue
        state = read_json(folder / "campaign.json")
        if not _is_supported_campaign(state):
            continue
        cfg = resolve_case_spec(state)
        congestion_file = folder / "routing-congestion.json"
        congestion = read_json(congestion_file) if congestion_file.exists() else {}
        rows, pending = [], []
        elite = None
        for t in state["trials"]:
            if t["status"] != "completed":
                pending.append(dict(slot=t["slot"], status=t["status"], error=t.get("error")))
                continue
            if not re.fullmatch(r'[a-zA-Z0-9_-]+', t["slot"]):
                raise ValueError("Invalid placement slot")
            r = read_json(folder / "postroute" / (t["slot"] + ".json"))
            item = placement_result(folder, state, t, r, rows[0]["ppa"] if rows else None, spec=cfg)
            if (item["ppa"], item["score"]) != (t.get("ppa"), t.get("score")):
                raise ValueError("Maker and measured result disagree: " + t["slot"])
            c = congestion.get(t["slot"])
            if c:
                if (c["job_id"], c["def_sha256"]) != (item["job_id"], item["def_sha256"]):
                    raise ValueError("Unmatched congestion record: " + t["slot"])
                item["congestion"] = {k: c[k] for k in ("overflow_h_pct", "overflow_v_pct", "max_hotspot")}
            before = elite
            if elite is None or (item["slot"] != "repeat" and rank(item) < rank(elite)):
                elite = item
            item["selection"] = dict(before=before["slot"] if before else None, after=elite["slot"])
            proposal = folder / "proposals" / (t["slot"] + ".json")
            if proposal.is_file():
                generated = read_json(proposal)
                if generated["context_id"] != t["context_id"] or generated["policy"] != t["policy"]:
                    raise ValueError("Unmatched proposal: " + t["slot"])
                item["usage"] = generated.get("usage")
            rows.append(item)
        return dict(
            case=cfg["case"],
            protocol=cfg["protocol"],
            protocol_sha256=state.get("postroute_protocol"),
            weights=cfg["weights"],
            first_round=state.get("first_round"),
            inherited=state.get("inherited"),
            stop=state.get("stop"),
            best=elite["slot"] if elite else None,
            candidates=rows,
            pending=pending,
            cost_summary=placement_cost_summary(rows),
            proxy_fidelity=proxy_ppa_fidelity(rows),
        )
    return None
