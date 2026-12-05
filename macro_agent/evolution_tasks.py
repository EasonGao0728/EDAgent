"""Durable desktop placement campaigns. Every candidate uses the same dispatcher evaluator as a human run."""
from dataclasses import asdict
import json
from pathlib import Path
import re
import subprocess
import sys
import time

from . import evolution_catalog as registry, evolution_memory as memory, workbench_dispatch as dispatcher
from .common import digest,read_json,require_text,write_json
from .placement_policy import Policy
from .remote_client import atomic

RUNS=registry.RUNS
DONE={"completed","cancelled","failed"}
RULE="measured"
MODEL="qwen3.5:4b"
WEIGHTS={"native_hpwl_um":.45,"stwl_um":.35,"peak_density":.20}
LIMITS={"macro_x":200,"macro_y":200,"momentum_curve":100,"momentum_cap":99}


def directory(identity):
    if not isinstance(identity,str) or not re.fullmatch(r"evolution-[a-f0-9]{32}",identity):raise ValueError("无效的演化任务")
    return RUNS/identity


def save(folder,s,**values):
    s.update(**values,updated=time.time())
    atomic(folder/"evolution.json",s)


def launch(folder):
    with (folder/"worker.log").open("ab") as log:
        subprocess.Popen([sys.executable,"-X","utf8","-m","macro_agent.evolution_tasks",folder.name],cwd=RUNS.parent,
                         stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=sys.platform!="win32",
                         creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))


def create(body):
    f=directory(body["id"])
    params={k:body[k] for k in ("case","macro","standard","rounds","proposer")}
    if type(params["rounds"])!=int or not 1<=params["rounds"]<=20:raise ValueError("轮数范围为 1 至 20")
    if params["proposer"] not in (RULE,MODEL):raise ValueError("没有这个提案方式")
    f.mkdir(parents=True,exist_ok=True)
    with dispatcher.lock(f/"submit.lock",True):
        if (f/"evolution.json").exists():
            s=read_json(f/"evolution.json")
            if s["params"]!=params:raise ValueError("此编号已经绑定另一份配置")
            return s
        data=registry.catalog()
        if not data["live"]:raise RuntimeError("服务器目录离线，请重连后启动")
        item,seeds,policy=registry.select(data,params["case"],params["macro"],params["standard"])
        matches=memory.retrieve(item,exclude=f.name)
        snapshot=matches[:6]
        s=dict(id=f.name,params=params,case=item,seeds=seeds,policy=policy,contract=registry.contract(item),
               prior=snapshot,prior_patterns=memory.patterns(matches)[:12],created=time.time(),status="queued",trials=[],short=[],elite=None,stale=0,reason=None)
        save(f,s)
        launch(f)
        return s


def pair(s):
    a=s["policy"]
    b=dict(a)
    b["momentum_curve"]=50 if a["momentum_curve"]!=50 else 15
    b["momentum_cap"]=80 if a["momentum_cap"]!=80 else 95
    if s["case"].get("macros")!=0:b["macro_x"]=20 if a["macro_x"]!=20 else -20
    return b


def rank(t):
    return (*t["gates"],t["score"])


def best(rows):
    return min((t for t in rows if t.get("status")=="completed"),key=rank)


def assessment(s,report):
    v=report["values"]
    if s["case"]["family"]==registry.SRAM_FAMILY:
        return report["evidence"]["ranking_gates"],v["score"]/(s["trials"][0].get("values") or v)["score"]
    gates=[v[k] for k in ("boundary_count","overlap_count","row_count","rail_count")]
    reference=s["trials"][0].get("values") or v
    score=0
    for k,w in WEIGHTS.items():
        if reference[k]<=0:raise ValueError("布局综合分缺少正的归一化基线")
        score+=w*v[k]/reference[k]
    return gates,score


def short_evidence(t,prior,elite):
    v=t["values"]
    return dict(round=t["round"],operator=t["operator"],slot=t["slot"],parents=t["parents"],evaluation=t["evaluation"],
                policy=t["policy"],compared_to=prior["slot"],delta=memory.changes(prior["values"],v),
                before_score=prior["score"],after_score=t["score"],before_gates=prior["gates"],after_gates=t["gates"],
                winner=elite["slot"],kept=elite["slot"]==t["slot"],
                text=f"{t['slot']} 对比 {prior['slot']}，归一化分 {prior['score']:.5f} → {t['score']:.5f}。门槛 {prior['gates']} → {t['gates']}。当前保留 {elite['slot']}。")


def choices(s,parents,op,n):
    from .placement_proposals import options
    rows=s["trials"]
    used=[t["policy"] for t in rows]
    elite=parents[0]["policy"]
    scope=dict(trials=rows,search_metric="layout")
    ctx=dict(round=n,parents=parents,action=op)
    raw=options(scope,ctx)
    keys=list(elite) if s["case"].get("macros")!=0 else list(registry.KEYS["standard"])
    result=[]
    for policy in raw:
        point={k:policy[k] if k in keys else elite[k] for k in elite}
        if point not in used and point not in result:result.append(point)
    if not result:
        for k in keys:
            lo,hi=(-100,100) if k.startswith("macro") else ((1,100) if k=="momentum_cap" else (0,100))
            for d in (-15,8,20,-3,35):
                p=dict(elite,**{k:max(lo,min(hi,elite[k]+d))})
                if p not in used and p not in result:result.append(p)
    if not result:raise ValueError("没有可区分的新候选")
    def distance(a,b):
        return sum(abs(a[k]-b[k])/LIMITS[k] for k in keys)
    # Local measured evidence and the last experimental direction drive the search.
    last=s["short"][-1] if s["short"] else None
    def priority(p):
        near=sorted(rows,key=lambda t:distance(p,t["policy"]))[:3]
        weights=[1/(.015+distance(p,t["policy"])) for t in near]
        cost=sum(w*(t["score"]+int(t["gates"]>parents[0]["gates"])) for w,t in zip(weights,near))/sum(weights)
        if last:
            ancestor=next(t for t in rows if t["slot"]==last["compared_to"])
            orientation=sum((p[k]-elite[k])*(last["policy"][k]-ancestor["policy"][k])/LIMITS[k]**2 for k in keys)
            cost+=(-.12 if last["kept"] else .12)*orientation
        prior=min((distance(p,r["policy"]) for r in s["prior"]),default=0)
        return (round(cost,7),prior)
    return sorted(result,key=priority)


def propose(s):
    trials=s["trials"]
    if len(trials)<2:
        return dict(slot="seed" if not trials else "companion",round=0,operator="initial",parents=[],
                    policy=s["policy"] if not trials else pair(s),rationale="用户选择的种子程序" if not trials else "由种子构造第二个不同的可测父代")
    n=1+(len(trials)-2)//2
    op="crossover" if len(trials)%2==0 else "mutation"
    pool=sorted(trials,key=rank)
    parents=pool[:1]
    if op=="crossover":
        alternatives=[t for t in pool[1:] if t["policy"]!=parents[0]["policy"]]
        parents.append(alternatives[(n-1)%min(4,len(alternatives))])
    candidates=choices(s,parents,op,n)
    fields=("slot","policy","score","gates","values","evaluation")
    context=dict(round=n,operator=op,parents=[{k:t[k] for k in fields} for t in parents],short=s["short"][-4:],
                 prior=[{k:r[k] for k in ("task","match","policy","gain","delta")} for r in s["prior"]],
                 prior_patterns=s.get("prior_patterns",[]),alternatives=candidates)
    choice=0
    rationale="；".join(t["slot"]+" 综合分 "+f"{t['score']:.5f}" for t in parents)
    if s["short"]:rationale+="。沿用本任务最近实测反馈："+s["short"][-1]["text"]
    hypothesis="比较与父代的准入项和综合分，检验所选布局参数。"
    if s["params"]["proposer"]==MODEL:
        from .providers import OllamaProvider
        schema=dict(type="object",properties=dict(choice=dict(type="integer",enum=list(range(len(candidates)))),
             reflection=dict(type="string"),hypothesis=dict(type="string")),required=["choice","reflection","hypothesis"],additionalProperties=False)
        msg=("为 iEDA 布局提出一个候选。以本任务双亲实测和 short 中最近的反馈为主，prior 只含其他任务、仅供参考。"
             "先比较 gates 的字典序，再最小化 score。交叉结合双亲，变异只改精英一个参数。用中文给出有证据的短期反思和可检验假设；仅讨论已测指标。")
        out,_=OllamaProvider(MODEL).generate(msg,context,schema,n)
        choice=out["choice"]
        if type(choice)!=int or not 0<=choice<len(candidates):raise ValueError("模型未选中有效候选")
        rationale=require_text(out.get("reflection"),"reflection")
        hypothesis=require_text(out.get("hypothesis"),"hypothesis")
    return dict(slot=f"r{n}-{op}",round=n,operator=op,parents=[t["slot"] for t in parents],policy=candidates[choice],
                rationale=rationale,hypothesis=hypothesis,context=context,context_id=digest(context))


def run_candidate(f,s,t):
    identity=t["evaluation"]
    plan=registry.candidate_plan(s["contract"],s["case"],t["policy"])
    exists=(dispatcher.directory(identity)/"dispatch.json").is_file()
    if (f/"cancel.request").exists() and not exists:raise dispatcher.Cancelled()
    r=dispatcher.create_planned(identity,digest(plan),lambda:plan)
    child=dispatcher.directory(identity)
    if exists and r["status"] not in dispatcher.FINISHED:dispatcher.control(identity,"resume")
    while True:
        r=read_json(child/"dispatch.json")
        if r["status"]=="completed":break
        if r["status"]=="cancelled":raise dispatcher.Cancelled()
        if r["status"]=="failed":raise ValueError(r.get("error") or "测评失败")
        if (f/"cancel.request").exists():
            if not dispatcher.cancelled(child):dispatcher.control(identity,"cancel")
        elif r["status"]=="paused":raise RuntimeError(r.get("error") or "测评等待重连")
        time.sleep(2)
    report=read_json(child/"dispatch-report.json")
    if report["id"]!=identity or report["plan_hash"]!=digest(plan) or report["plan"]!=plan:raise ValueError("测评回执与演化候选不一致")
    protocol=report["evidence"]["protocol_sha256"]
    if s["trials"][0].get("protocol",protocol)!=protocol:raise ValueError("同任务的测量协议发生变化")
    prior=next((r for r in s["trials"] if r["slot"]==s.get("elite")),None)
    gates,score=assessment(s,report)
    t.update(status="completed",values=report["values"],protocol=protocol,gates=gates,score=score,
             binary=report["evidence"]["binary_sha256"],before=prior["slot"] if prior else None)
    if s["case"].get("macros") is None and report["evidence"].get("macros") is not None:
        s["case"]["macros"]=report["evidence"]["macros"]
    winner=best(s["trials"])
    t["after"]=s["elite"]=winner["slot"]
    if prior:
        s["short"].append(short_evidence(t,prior,winner))
    save(f,s)


def execute(f):
    with dispatcher.lock(f/"worker.lock"):
        s=read_json(f/"evolution.json")
        if s["status"] in DONE:
            if s["status"]=="completed" and not (f/"experience.json").exists():write_json(f/"experience.json",memory.experience(s))
            return
        try:
            save(f,s,status="running",error=None)
            while True:
                trials=s["trials"]
                pending=trials[-1] if trials and trials[-1]["status"]!="completed" else None
                if not pending:
                    if (f/"cancel.request").exists():raise dispatcher.Cancelled()
                    if trials and trials[-1]["operator"]=="mutation":
                        r=trials[-1]["round"]
                        # Recompute, so a crash after a round cannot count that round twice.
                        outdated=0
                        for n in range(r,0,-1):
                            a=best([t for t in trials if t["round"]<n]);b=best([t for t in trials if t["round"]<=n])
                            if b["gates"]<a["gates"] or b["score"]<a["score"]*.999:break
                            outdated+=1
                        s["stale"]=outdated
                        if r>=s["params"]["rounds"] or outdated>=3:
                            result=dict(status="completed",reason="达到轮数上限" if r>=s["params"]["rounds"] else "连续三轮门槛相同且改善小于 0.1%")
                            write_json(f/"experience.json",memory.experience(dict(s,**result)))
                            save(f,s,**result)
                            return
                    pending=propose(s)
                    if "context" in pending:write_json(f/"contexts"/(pending["slot"]+".json"),pending.pop("context"))
                    pending.update(evaluation="dispatch-"+digest([s["id"],pending["slot"]])[:32],status="measuring")
                    trials.append(pending)
                    save(f,s)
                run_candidate(f,s,pending)
        except dispatcher.Cancelled:
            save(f,s,status="cancelled",reason="用户取消")
        except (RuntimeError,OSError,subprocess.SubprocessError) as exc:
            save(f,s,status="paused",error=str(exc))
        except Exception as exc:
            save(f,s,status="failed",error=str(exc))


def api(op,b):
    if op=="catalog":return registry.catalog(bool(b.get("refresh")))
    if op=="reference":
        from .remote_client import benchmark_placement
        return benchmark_placement(dict(action="reference",case=b["case"]))
    if op=="create":return create(b)
    if op=="knowledge":
        if not b.get("case"):
            rows=memory.records()
            return dict(records=rows,patterns=memory.patterns(rows))
        item=next((r for r in registry.catalog()["cases"] if r["id"]==b["case"]),None)
        if not item:raise ValueError("未知案例")
        rows=memory.retrieve(item)
        return dict(records=rows,patterns=memory.patterns(rows))
    if op=="list":
        out=[]
        for file in RUNS.glob("evolution-*/evolution.json"):
            s=read_json(file)
            out.append(dict(id=s["id"],case=s["case"]["id"],status=s["status"],created=s["created"],
                            rounds=s["params"]["rounds"],elite=s["elite"]))
        return dict(tasks=sorted(out,key=lambda r:r["created"],reverse=True))
    f=directory(b["id"])
    s=read_json(f/"evolution.json")
    if op=="get":return s
    if op in ("resume","cancel"):
        if s["status"] not in DONE:
            if op=="cancel":(f/"cancel.request").touch()
            trial=s["trials"][-1] if s["trials"] else None
            if trial and trial["status"]!="completed" and (dispatcher.directory(trial["evaluation"])/"dispatch.json").is_file():
                dispatcher.control(trial["evaluation"],op)
            launch(f)
        return s
    raise ValueError("未知演化操作")


if __name__=="__main__":
    try:execute(directory(sys.argv[1]))
    except (BlockingIOError,PermissionError):pass
