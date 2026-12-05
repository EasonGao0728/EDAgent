"""Evidence-backed cross-task placement memory. A round never becomes a task."""
from .common import read_json
from .dispatch_plans import RUNS, CASE
from .evolution_catalog import SRAM_FAMILY, archives


def features(case):
    count = case.get("macros")
    macro_class = "未知" if count is None else "无硬宏" if count==0 else "1–4 个硬宏" if count<=4 else "5 个以上硬宏"
    cells = case.get("instances") or case.get("cells")
    scale = None if not cells else "小于 1 万实例" if cells<10000 else "1 万至 10 万实例" if cells<100000 else "至少 10 万实例"
    return dict(pdk=(case.get("pdk") or "").lower(),topology=macro_class,scale=scale,category=case.get("category"))


def changes(a,b):
    return {k:round(b[k]-a[k],8) for k in ("power_mw","setup_wns","setup_tns","hold_tns","drc_count","cell_area_um2",
            "native_hpwl_um","wire_um","stwl_um","peak_density","overlap_count","row_count") if type(a.get(k)) in (int,float) and type(b.get(k)) in (int,float)}


def experience(s):
    if s["status"]!="completed" or not s.get("short") or s["short"][-1]["operator"]!="mutation":
        raise ValueError("只从完整结束且有回执的任务提取经验")
    base=s["trials"][0]
    winner=next(t for t in s["trials"] if t["slot"]==s["elite"])
    return dict(task=s["id"],case=s["case"]["id"],family=s["case"]["family"],features=features(s["case"]),
                seed=base["slot"],seed_policy=base["policy"],elite=winner["slot"],policy=winner["policy"],checkpoint=s["case"].get("checkpoint"),
                gain=round(1-winner["score"],7),delta=changes(base["values"],winner["values"]),
                measured=len(s["trials"]),rounds=s["short"][-1]["round"],status="同案例实测",
                gate_before=base["gates"],gate_after=winner["gates"],protocol=winner["protocol"],created=s["updated"],
                evidence=[base["evaluation"],winner["evaluation"]],source="evolution",
                observation=("本任务保留所选种子" if winner is base else "本任务选中 "+winner["slot"]),
                rejected=[dict(slot=t["slot"],score=t["score"],gates=t["gates"],evaluation=t["evaluation"],policy=t["policy"])
                          for t in sorted((t for t in s["trials"] if t!=winner),key=lambda r:(r["gates"],r["score"]),reverse=True)[:2]])


def records():
    from .placement_evaluation import placement_result,rank
    from .workbench_metrics import candidate_metrics
    result=[]
    for f in RUNS.glob("evolution-*/experience.json"):
        r=read_json(f)
        state=read_json(f.parent/"evolution.json")
        if state["status"]=="completed":
            r["observations"]=[{k:t[k] for k in ("slot","policy","score","gates","evaluation")}
                               for t in state["trials"] if t["status"]=="completed"]
            result.append(r)
    for folder,s in archives():
        base=s["trials"][0]
        elite=min((t for t in s["trials"] if t["slot"]!="repeat"),key=rank)
        def checked(t):
            return placement_result(folder,s,t,read_json(folder/"postroute"/(t["slot"]+".json")),base["ppa"])
        a,b=checked(base),checked(elite)
        result.append(dict(task=s["experiment"],case=CASE,family=SRAM_FAMILY,
            features=features(dict(pdk="sky130",macros=2,cells=64)),seed="baseline",seed_policy=base["policy"],
            elite=elite["slot"],policy=elite["policy"],gain=round(1-b["score"]/a["score"],7),
            delta=changes(candidate_metrics(a),candidate_metrics(b)),measured=len(s["trials"]),rounds=max(t["round"] for t in s["trials"]),
            gate_before=a["gates"],gate_after=b["gates"],protocol=b["protocol_sha256"],status="历史连续实验",
            evidence=[base["job_id"],elite["job_id"]],source="archive",created=(folder/"campaign.json").stat().st_mtime,
            observation="按同一布线后协议比较已归档版本；续跑及继承的回执合计为一条经验。",rejected=[]))
    return sorted(result,key=lambda r:r["created"],reverse=True)


def retrieve(case,exclude=None):
    profile=features(case)
    matches=[]
    for r in records():
        if r["task"]==exclude or r["family"]!=case.get("family"):
            continue
        f=r["features"]
        if not profile["pdk"] or profile["pdk"]!=f["pdk"]:continue
        if profile["topology"]!="未知" and f["topology"]!="未知" and profile["topology"]!=f["topology"]:continue
        exact=r["case"]==case["id"] and r.get("checkpoint")==case.get("checkpoint")
        if not exact and (not profile["pdk"] or profile["pdk"]!=f["pdk"] or profile["topology"]=="未知" or profile["topology"]!=f["topology"]):
            continue
        matches.append(dict(r,match="同案例" if exact else "同工艺与硬宏规模，需在本例复测",
                            relevance=8*exact+2*(profile["scale"]==f["scale"])+(bool(profile["category"]) and profile["category"]==f["category"])))
    return sorted(matches,key=lambda r:(r["relevance"],r["created"]),reverse=True)


def patterns(rows):
    """Count independent task outcomes once per policy and physical case class."""
    groups={}
    for record in rows:
        f=record["features"]
        tested=record.get("observations") or [dict(policy=record["policy"],score=1-record["gain"],gates=record["gate_after"]),
                                               *record.get("rejected",[])]
        for t in tested:
            key=(record["family"],f["pdk"],f["topology"],tuple(sorted(t["policy"].items())))
            g=groups.setdefault(key,dict(family=key[0],pdk=key[1],topology=key[2],policy=t["policy"],
                                         wins=0,ties=0,losses=0,sources=[],cases=[]))
            if record["task"] in g["sources"]:continue
            g["sources"].append(record["task"])
            if record["case"] not in g["cases"]:g["cases"].append(record["case"])
            a,b=t["gates"],record["gate_before"]
            outcome=("wins" if a<b or a==b and t["score"]<.999 else
                     "losses" if a>b or a==b and t["score"]>1.001 else "ties")
            g[outcome]+=1
    return sorted(groups.values(),key=lambda g:(-len(g["cases"]),-len(g["sources"]),-g["wins"],g["losses"]))
