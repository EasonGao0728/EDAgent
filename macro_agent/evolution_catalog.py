"""One inventory for the human dispatcher and placement evolution."""
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
import subprocess
import time

from . import remote_client as remote
from .common import read_json
from .dispatch_plans import CASE, ROOT, RUNS
from .placement_policy import ORIGINAL, PROTOCOL, Policy

BENCH_FAMILY = "ibench-ipl-refinement-v1"
SRAM_FAMILY = "dual-sram-postroute-ppa-v1"
CACHE = ROOT/".cache/workbench-placement-catalog.json"
KEYS = {"macro":("macro_x","macro_y"),"standard":("momentum_curve","momentum_cap")}


def benchmarks(refresh=False):
    cached = read_json(CACHE) if CACHE.is_file() else {}
    if refresh or time.time()-cached.get("checked",0)>300:
        try:
            current = remote.benchmark_placement({"action":"inventory"})
            CACHE.parent.mkdir(exist_ok=True)
            remote.atomic(CACHE,current)
            return {**current,"live":True}
        except (RuntimeError,OSError,ValueError,subprocess.SubprocessError) as exc:
            return {**cached,"live":False,"error":str(exc)}
    return {**cached,"live":True}


def archives():
    # Continuations may contain the same native jobs. Expose the largest archive once per seed lineage.
    result = {}
    for file in [*RUNS.glob("placement-maker-*/campaign.json"),*RUNS.glob("*/placement-maker-ppa/campaign.json")]:
        s=read_json(file)
        if s.get("case")!=CASE or s.get("protocol")!=PROTOCOL or s.get("search_metric")!="postroute_ppa" or not s.get("stop"):
            continue
        trials=s["trials"]
        if not trials or not all(t.get("status")=="completed" and t.get("ppa") for t in trials):
            continue
        key=trials[0]["job_id"]
        if key not in result or len(trials)>len(result[key][1]["trials"]):
            result[key]=(file.parent,s)
    return sorted(result.values(),key=lambda pair:len(pair[1]["trials"]),reverse=True)


def option_id(stage,policy):
    return stage+"."+ ".".join(str(policy[k]) for k in KEYS[stage])


def seed_menu(history):
    result={"macro":{}, "standard":{}}
    def add(stage,p,label,source):
        key=option_id(stage,p)
        result[stage].setdefault(key,dict(id=key,label=label,values={k:p[k] for k in KEYS[stage]},source=source))
    base=asdict(Policy())
    add("macro",base,"iMP 原版","iEDA 源码")
    add("standard",base,"iPL 原版 Nesterov","iEDA 源码")
    for values,label in [((20,0),"iMP · 水平正向平移"),((0,20),"iMP · 垂直正向平移"),((-20,0),"iMP · 水平反向平移")]:
        add("macro",dict(zip(KEYS["macro"],values)),label,"布局源码模板")
    for values,label in [((50,80),"iPL · 混合动量"),((0,85),"iPL · 限幅动量"),((75,95),"iPL · 曲线动量")]:
        add("standard",dict(zip(KEYS["standard"],values)),label,"布局源码模板")
    for folder,s in history:
        for t in s["trials"]:
            for stage,keys in KEYS.items():
                label=("iMP" if stage=="macro" else "iPL")+" · "+t["slot"]+" ("+", ".join(str(t["policy"][k]) for k in keys)+")"
                add(stage,t["policy"],label,s["experiment"]+"/"+t["slot"])
    for file in sorted(RUNS.glob("evolution-*/experience.json")):
        if read_json(file.parent/"evolution.json")["status"]!="completed":continue
        rec=read_json(file)
        for stage in KEYS:
            add(stage,rec["policy"],("iMP" if stage=="macro" else "iPL")+" · "+rec["case"]+" "+rec["elite"],rec["task"])
    return {k:list(v.values()) for k,v in result.items()}


def seed_source(stage, identity=None):
    if identity is None:
        return remote.placement_source(stage)
    seed = next((s for s in seed_menu(archives())[stage] if s['id'] == identity), None)
    if seed is None:
        raise ValueError('未登记的布局种子')
    original = remote.placement_source(stage)
    policy = Policy(**seed['values'])
    generated = policy.render(original['path'], original['text'])
    return dict(path=original['path'], text=generated, sha256=sha256(generated.encode()).hexdigest(),
                base_sha256=original['sha256'], seed=seed['label'])


def catalog(refresh=False):
    data=benchmarks(refresh)
    history=archives()
    cases={r["id"]:dict(r) for r in data.get("cases",[])}
    for p in read_json(ROOT/"ic-workbench/case-packages.json"):
        row=cases.setdefault(p["id"],dict(id=p["id"],pdk=p["pdk"],ready=False,reason="登记包缺少适用的布局检查点"))
        for k in ("category","size","macros","cells"):
            if row.get(k) is None: row[k]=p.get(k)
        row["audit"]=bool(p.get("assets"))
    if CASE in cases and history:
        cases[CASE].update(ready=True,reason="",family=SRAM_FAMILY)
    return dict(cases=sorted(cases.values(),key=lambda r:r["id"]),seeds=seed_menu(history),sources=ORIGINAL,
                live=data.get("live",False),checked=data.get("checked"),error=data.get("error"),
                archive=history[0][1]["experiment"] if history else None)


def select(data,case,macro,standard):
    item=next((r for r in data["cases"] if r["id"]==case),None)
    if not item or not item["ready"]:raise ValueError(item.get("reason") if item else "目录中没有这个案例")
    chosen={}
    for stage,identity in (("macro",macro),("standard",standard)):
        seed=next((v for v in data["seeds"][stage] if v["id"]==identity),None)
        if not seed:raise ValueError("未登记的布局种子")
        chosen[stage]=seed
    policy={**chosen["macro"]["values"],**chosen["standard"]["values"]}
    Policy.parse(policy)
    if item.get("macros")==0 and (policy["macro_x"] or policy["macro_y"]):
        raise ValueError("无硬宏案例仅接受原版宏阶段")
    return item,chosen,policy


def contract(item):
    from .workbench_metrics import candidate_metrics
    if item["family"]==BENCH_FAMILY:
        return dict(family=BENCH_FAMILY,case=item["id"],checkpoint=item["checkpoint"])
    from .placement_evaluation import placement_result
    folder,s=archives()[0]
    base=next(t for t in s["trials"] if t["slot"]=="baseline")
    verified=placement_result(folder,s,base,read_json(folder/"postroute/baseline.json"),None)
    return dict(family=SRAM_FAMILY,case=CASE,placement_protocol=s["protocol_sha256"],
                postroute_protocol=verified["protocol_sha256"],baseline=verified["ppa"],baseline_job=base["job_id"],
                baseline_values=candidate_metrics(verified))


def stages(item):
    if item["family"]==SRAM_FAMILY:
        return [("input","冻结布局输入"),("macro","宏单元布局"),("standard","标准单元布局"),("validate","布局回读"),
                ("routing","详细布线"),("drc","连通与 DRC"),("analysis","RC、时序与功耗")]
    steps=[("input","核验基准 DEF 与 LEF")]
    if item.get("macros")!=0:steps.append(("macro","宏单元布局"))
    return steps+[("standard","标准单元布局"),("validate","核对实例、端点、引脚与布局报告")]


def candidate_plan(base,item,policy):
    Policy.parse(policy)
    tools={k:option_id(k,policy) if k in KEYS else {"input":"frozen_def","validate":"ipl_def",
            "routing":"nanoroute","drc":"verify_regular","analysis":"tt_power_sta"}[k] for k,_ in stages(item)}
    scope="冻结布局 → 详细布线、RC 与 PPA" if item["family"]==SRAM_FAMILY else "基准 DEF → iEDA 宏与标准单元布局、回读及布局 QoR"
    return dict(**base,policy=policy,scope=scope,tools=tools,
                stages=[dict(id=k,label=label,tool=tools[k]) for k,label in stages(item)])
