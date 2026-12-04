"""Trusted evaluation for iEDA placement candidates on the registered dual-SRAM case."""
from collections import Counter
import hashlib
import re
import time

from .common import read_json, write_json
from .placement_policy import CASE, ORIGINAL, PROTOCOL


WEIGHTS={'power_mw':.25,'setup_wns_deficit':.25,'setup_tns_deficit':.20,
         'cell_area_um2':.10,'wire_um':.10,'drv_nets_sum':.10}


def value(pattern,text,cast=float):
    match=re.search(pattern,text,re.M)
    if not match:raise ValueError('Missing downstream report field '+pattern)
    return cast(match[1])


def metrics(r):
    if r.get('matched_io_shapes')!=236 or r.get('matched_terminals')!=674:
        raise ValueError('Missing endpoint or physical IO identity evidence')
    reports=r['reports']
    drc=reports['drc.rpt']
    count=0 if 'No DRC violations were found' in drc else value(r'Total Violations\s*:\s*(\d+)',drc,int)
    types=dict(Counter(re.findall(r'^([A-Za-z][A-Za-z0-9 _/-]*):\s*\(',drc,re.M)))
    classified=sum(types.values())
    if classified>count:
        raise ValueError('DRC marker count exceeds native total')
    if classified<count:
        types['未分类（原生报告）']=count-classified
    power=reports['power.rpt']
    if 'Power Units = 1mW' not in power:raise ValueError('Unrecognized power units')
    m={k:r[k] for k in ('wire_um','vias','area_std_um2','area_macro_um2','routed_nets','route_nets')}
    m.update(cell_area_um2=r['area_std_um2']+r['area_macro_um2'],die_area_um2=value(r'^die_area\s+([\d.]+)',reports['design.tsv']),
             grid_off_macros=sum(any(x) for x in r['grid_delta_dbu'].values()),drc_count=count,drc_types=types,
             connectivity_clean='Found no problems or warnings.' in reports['connectivity.rpt'],
             engine_errors=len(r['engine_errors']))
    for k,name in [('power_mw','Power'),('internal_mw','Internal Power'),('switching_mw','Switching Power'),('leakage_mw','Leakage Power')]:
        m[k]=value('^Total '+name+r':\s*([\d.eE+-]+)',power)
    for phase,filename in [('setup','dual_sram.summary.gz'),('hold','dual_sram_hold.summary.gz')]:
        for k,label,cast in [('wns',r'WNS \(ns\)',float),('tns',r'TNS \(ns\)',float),('violating_paths','Violating Paths',int),('paths','All Paths',int)]:
            m[phase+'_'+k]=value(label+r':\|\s*([-\d.]+)',reports[filename],cast)
    for field in ('max_cap','max_tran','max_fanout'):
        m[field]=value(r'^\|\s*'+field+r'\s*\|\s*(\d+)',reports['dual_sram.summary.gz'],int)
    m.update(setup_wns_deficit=max(0.,-m['setup_wns']),setup_tns_deficit=max(0.,-m['setup_tns']),
             drv_nets_sum=m['max_cap']+m['max_tran']+m['max_fanout'])
    if not m['setup_paths'] or not m['hold_paths'] or abs(m['power_mw']-m['internal_mw']-m['switching_mw']-m['leakage_mw'])>1e-5:
        raise ValueError('Incomplete timing or inconsistent power breakdown')
    return m


def gates(t):
    m=t['ppa']
    return (m['engine_errors'],int(not m['connectivity_clean']),m['route_nets']-m['routed_nets'],
            m['drc_count'],m['grid_off_macros'],max(0.,-m['hold_tns']))


def rank(t):
    return (*gates(t),t['score'])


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


def placement_result(folder, state, trial, raw, baseline):
    """Bind the two native receipts to the exact submitted placement build."""
    slot = trial["slot"]
    if not re.fullmatch(r'[a-zA-Z0-9_-]+', slot):
        raise ValueError("Invalid placement slot")
    native = read_json(folder / "receipts" / (slot + ".json"))
    req = native["request"]
    result = native["result"]
    layout = folder / "artifacts" / slot / "iPL_result.def"
    patch = (folder / "patches" / (slot + ".patch")).read_bytes()
    if not (state["case"] == req["case"] == CASE and state["protocol"] == req["protocol"] == PROTOCOL
            and state["weights"] == WEIGHTS and req == trial["request"] and req["slot"] == slot
            and native["status"] == raw["status"] == "completed"
            and native["job_id"] == trial["job_id"] == raw["job_id"] == req["job_id"]
            and native["original_sources"] == ORIGINAL and patch == native["patch"].encode("utf-8")
            and native["policy"] == trial["policy"] == req["policy"]
            and native["binary_sha256"] == trial["binary_sha256"]
            and native["protocol_sha256"] == state["protocol_sha256"]
            and raw["protocol_sha256"] == state.get("postroute_protocol", raw["protocol_sha256"])
            and result["files"]["result/iPL_result.def"] == raw["def_sha256"] == trial["def_sha256"] == hashlib.sha256(layout.read_bytes()).hexdigest()
            and result["readback_equal"] and result["independent"]["passed"]
            and result["macro_check"]["passed"] and result["backend"]["placement_checks_passed"]):
        raise ValueError("Placement identity or validation mismatch: " + slot)
    m = metrics(raw)
    base = m if slot == "baseline" else baseline
    score = sum(weight * m[k] / base[k] for k, weight in WEIGHTS.items())
    return dict(hpwl=verified_hpwl(folder, trial, native), patch_sha256=hashlib.sha256(patch).hexdigest(),stage_seconds=result["stage_seconds"],slot=slot, job_id=raw["job_id"], round=trial["round"], operator=trial["operator"],
                parents=trial.get("parents", []), policy=req["policy"], binary_sha256=native["binary_sha256"],
                def_sha256=raw["def_sha256"], protocol_sha256=raw["protocol_sha256"],
                receipt="postroute/" + slot + ".json", ppa=m, gates=list(gates({"ppa":m})), score=score)


def assess_placement(path, state, trial, *, wait=True, evidence_root=None):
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
            trial.update(status=raw["status"], error=raw.get("error",raw["status"]))
            return False
    evaluated = placement_result(evidence_root or path, state, trial, raw, state["trials"][0].get("ppa"))
    if not target.exists():
        write_json(target,raw)
    state.setdefault("postroute_protocol",evaluated["protocol_sha256"])
    trial.update(ppa=evaluated["ppa"],score=evaluated["score"])
    return True


def placement_report(run):
    for folder in (run, run / "placement-maker-ppa"):
        if not (folder / "campaign.json").is_file():
            continue
        state = read_json(folder / "campaign.json")
        if (state.get("case"),state.get("protocol"),state.get("search_metric")) != (CASE,PROTOCOL,"postroute_ppa"):
            continue
        congestion_file = folder / "routing-congestion.json"
        congestion = read_json(congestion_file) if congestion_file.exists() else {}
        rows, pending = [], []
        elite = None
        for t in state["trials"]:
            if t["status"] != "completed":
                pending.append(dict(slot=t["slot"],status=t["status"],error=t.get("error")))
                continue
            if not re.fullmatch(r'[a-zA-Z0-9_-]+',t["slot"]):
                raise ValueError("Invalid placement slot")
            r = read_json(folder / "postroute" / (t["slot"] + ".json"))
            item = placement_result(folder,state,t,r,rows[0]["ppa"] if rows else None)
            if (item["ppa"],item["score"]) != (t.get("ppa"),t.get("score")):
                raise ValueError("Maker and measured result disagree: " + t["slot"])
            c = congestion.get(t["slot"])
            if c:
                if (c["job_id"],c["def_sha256"]) != (item["job_id"],item["def_sha256"]):
                    raise ValueError("Unmatched congestion record: " + t["slot"])
                item["congestion"] = {k:c[k] for k in ("overflow_h_pct","overflow_v_pct","max_hotspot")}
            before = elite
            if elite is None or (item["slot"] != "repeat" and rank(item) < rank(elite)):
                elite = item
            item["selection"] = dict(before=before["slot"] if before else None,after=elite["slot"])
            proposal = folder / "proposals" / (t["slot"] + ".json")
            if proposal.is_file():
                generated = read_json(proposal)
                if generated["context_id"] != t["context_id"] or generated["policy"] != t["policy"]:
                    raise ValueError("Unmatched proposal: " + t["slot"])
                item["usage"] = generated.get("usage")
            rows.append(item)
        return dict(case=CASE,protocol_sha256=state.get("postroute_protocol"),weights=state["weights"],
                    first_round=state["first_round"],inherited=state["inherited"],stop=state["stop"],
                    best=elite["slot"] if elite else None,candidates=rows,pending=pending)
    return None
