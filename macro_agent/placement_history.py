"""Project real Maker trials into a graph while preserving their original search objectives."""
from pathlib import PureWindowsPath
from .common import read_json
from .placement_evaluation import rank
from .placement_policy import ORIGINAL, digest
from .workbench_metrics import SRAM_SCOPE

OBJECTIVES = {"native_ipl_hpwl_dbu":"iPL 原生 HPWL", "def_pin_hpwl_dbu":"独立 DEF 引脚 HPWL",
              "multi_qor":"布局代理 QoR", "postroute_ppa":"硬条件与布线后 PPA 综合分"}


def original_campaigns(folder, state, runs):
    """Only follow registered local archives whose trial identities match the inherited prefix."""
    history = [(folder, state)]
    visited = {folder.resolve()}
    while state.get("parent") and state.get("inherited"):
        archived = PureWindowsPath(state["parent"])
        name = archived.parent.name if archived.name == "placement-maker-ppa" else archived.name
        if not name or name in (".",".."):
            break
        parent = (runs / name).resolve()
        if parent.parent != runs.resolve():
            break
        if archived.name == "placement-maker-ppa":
            parent = parent / archived.name
        if parent.resolve() in visited or not (parent / "campaign.json").is_file():
            break
        old = read_json(parent / "campaign.json")
        expected = [(t["slot"],t["job_id"]) for t in state["trials"][:state["inherited"]]]
        if old["case"] != state["case"] or [(t["slot"],t["job_id"]) for t in old["trials"]] != expected:
            break
        history.append((parent,old))
        visited.add(parent.resolve())
        state = old
    return list(reversed(history))


def best(trials, metric):
    completed = [t for t in trials if t.get("status") == "completed" and t["slot"] != "repeat"]
    if metric == "postroute_ppa":
        ready = [t for t in completed if t.get("ppa") and t.get("score") is not None]
        return min(ready, key=rank)["slot"] if ready else None
    key = "score" if metric == "multi_qor" else "hpwl_dbu"
    ready = [t for t in completed if t.get(key) is not None]
    return min(ready,key=lambda t:t[key])["slot"] if ready else None


def lineage(folder, state, runs):
    rounds = {}
    nodes = {}
    archives = original_campaigns(folder,state,runs)
    for _, archive in archives:
        metric = archive.get("search_metric","native_ipl_hpwl_dbu")
        inherited = archive.get("inherited",0)
        for pos, t in enumerate(archive["trials"]):
            slot, number = t["slot"], t["round"]
            # Inherited text and recorded parents are still useful if the original archive is absent.
            if pos < inherited and slot in nodes:
                continue
            r = rounds.setdefault(number, {"round":number,"objective":None,"before":None,"after":None,"slots":[],
                                           "parents":[], "selection_values":{}, "unit":None})
            r["parents"] = list(dict.fromkeys([*r["parents"], *t.get("parents",[])]))
            recorded = pos >= inherited
            before = best(archive["trials"][:pos], metric) if recorded else None
            after = best(archive["trials"][:pos+1], metric) if recorded else None
            if recorded:
                r["objective"] = OBJECTIVES.get(metric,metric)
                if not r["slots"]: r["before"] = before
                r["after"] = after
                use_score = metric in ("multi_qor","postroute_ppa")
                r["unit"] = "综合分" if use_score else "DBU"
                for candidate in archive["trials"][:pos+1]:
                    if candidate["slot"] in (before,slot,*t.get("parents",[])) and candidate.get("status") == "completed":
                        r["selection_values"][candidate["slot"]] = candidate.get("score" if use_score else "hpwl_dbu")
            r["slots"].append(slot)
            nodes[slot] = {k:t.get(k) for k in ("slot","operator","round","status","policy","reflection","hypothesis","author","context_id","job_id")}
            nodes[slot].update(parents=t.get("parents",[]), before=before, after=after,
                               objective=r["objective"], origin=archive["experiment"] if recorded else None)
    return dict(rounds=list(rounds.values()),nodes=list(nodes.values()),sources=ORIGINAL, scope=SRAM_SCOPE,
                stop=state.get("stop"), budget=state.get("budget_rounds"), first_round=state.get("first_round"))


def round_reflections(folder, state, runs, number):
    memos = {}
    for origin, archive in original_campaigns(folder, state, runs):
        for t in archive["trials"]:
            op = t["operator"]
            if t["round"] != number or op not in ("crossover", "mutation") or op in memos:
                continue
            memo = {k:t.get(k) for k in ("slot","context_id","author","reflection","hypothesis","parents")}
            memo["source"] = "campaign.json"
            context = origin / "contexts" / (t["slot"] + ".json")
            if context.is_file():
                ctx = read_json(context)
                context_id = ctx.pop("context_id")
                if context_id != t.get("context_id") or context_id != digest(ctx):
                    raise ValueError("反思上下文身份不一致：" + t["slot"])
                memo.update(previous_long=ctx.get("previous_long_reflection"), source="contexts/" + context.name,
                            parent_scores=[{"slot":p["slot"],"score":p.get("score"),"hpwl_dbu":p.get("hpwl_dbu")} for p in ctx["parents"]])
                cross = next((v for v in ctx["development_archive"] if v["slot"] == f"r{number}-crossover"), None)
                if op == "mutation" and cross:
                    memo["crossover_feedback"] = {"slot":cross["slot"],"score":cross.get("score"),"hpwl_dbu":cross.get("hpwl_dbu")}
            memos[op] = memo
    return memos
