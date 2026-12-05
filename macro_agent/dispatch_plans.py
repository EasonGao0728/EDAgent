"""Case-bound stage menus and frozen execution plans for human dispatch."""
from pathlib import Path
from dataclasses import asdict
import re

from .common import read_json
from . import dispatch_tools
from .full_backend import STAGES as GCD_STAGES
from .placement_policy import CASE, PROTOCOL, Policy

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs"
GCD = "ibench_gcd_legacy"
STAGE_TOOLS = {
    "macro_placement": ("宏单元布局", "iMP"),
    "import_netlist": ("网表导入", "iDB · Verilog"),
    "floorplan": ("平面规划", "iFP"), "fanout": ("扇出优化", "iTO · fanout"),
    "placement": ("标准单元布局", "iPL"), "validate": ("布局检查", "iPL 与独立 DEF 检查"),
    "export_def": ("布局 DEF 回读", "iDB"), "cts": ("时钟树综合", "iCTS"),
    "to_drv": ("电气约束优化", "iTO · DRV"), "to_hold": ("保持时间优化", "iTO · Hold"),
    "legalization": ("布局合法化", "iPL · 增量合法化"), "routing": ("信号布线", "iRT"),
    "filler": ("填充单元", "iPL · Filler"), "drc": ("设计规则检查", "iDRC"),
    "timing": ("静态时序", "iSTA · 单元延时"), "gds_export": ("导出 GDS", "iDB · 抽象 GDS"),
    "routed_readback": ("布线 DEF 回读", "iDB · 路由与几何核对"),
}


def campaign_folder(name, runs=RUNS):
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,159}", name):
        raise ValueError("无效的实验名称")
    root = Path(runs).resolve()
    run = (root / name).resolve()
    if run.parent != root:
        raise ValueError("实验目录越界")
    for folder in (run, run / "placement-maker-ppa"):
        path = folder / "campaign.json"
        if path.is_file():
            state = read_json(path)
            if (state.get("case"), state.get("protocol"), state.get("search_metric")) == (CASE, PROTOCOL, "postroute_ppa"):
                return folder, state
    raise ValueError("该实验没有已登记的双 SRAM 布线后协议")


def stage(key, label, *options):
    return {"id": key, "label": label, "tools": [{"id": i, "label": v} for i, v in options]}


def full_profiles():
    from .catalog_backend import CASES as registered
    from .aes_backend import CASES as aes_cases
    packages = read_json(ROOT / "ic-workbench/case-packages.json")
    profiles = []
    for p in packages:
        case = p["id"]
        if case not in {*registered,*aes_cases,GCD,"swerv_nangate45"}:
            continue
        ids = list(GCD_STAGES)
        if p["macros"]:
            ids.insert(ids.index("fanout"), "macro_placement")
        bindings = {"placement": "ieda_ipl_ibench_gcd" if case == GCD else "ieda_standard_cell_placement_" + case,
                    "macro_placement": "ieda_macro_placement_" + case}
        if case=="swerv_nangate45":
            bindings={"placement":"ieda_ipl_swerv","macro_placement":"ieda_imp_swerv"}
        elif case in aes_cases:
            bindings["placement"]="ieda_ipl_"+case
        profiles.append({"case": case, "name": p["pdk"] + " · " + case,
                         "scope": "门级网表 → 布线 DEF、网表与抽象 GDS",
                         "stages":[stage(k, STAGE_TOOLS[k][0], (bindings.get(k,"ieda." + k), STAGE_TOOLS[k][1])) for k in ids]})
    return profiles


def placement_options(trials, keys, tool):
    options = {}
    for trial in trials:
        if trial["status"] != "completed" or not trial.get("ppa"):
            continue
        values = tuple(trial["policy"][k] for k in keys)
        if values not in options:
            options[values] = (tool + "/" + trial["slot"], f"{tool} · {trial['slot']} ({values[0]}, {values[1]}%)")
    return list(options.values())


def sram_profile(state=None):
    stages = []
    archive = {
        "input": [("frozen_def","存档协议 · 冻结的布局输入")],
        "validate": [("ipl_def","存档协议 · iPL 与独立 DEF 检查")],
        "routing":[("nanoroute","存档协议 · Innovus NanoRoute")],
        "drc":[("verify_regular","存档协议 · Innovus DRC / 连通性")],
        "analysis":[("tt_power_sta","存档协议 · Innovus RC / TT")],
    }
    if state:
        archive["macro"] = placement_options(state["trials"], ("macro_x","macro_y"), "iMP")
        archive["standard"] = placement_options(state["trials"], ("momentum_curve","momentum_cap"), "iPL")
    for key, (label, _, _) in dispatch_tools.STAGES.items():
        options = dispatch_tools.native_options(key)
        if key in ("routing","drc","analysis"):
            options.reverse()
        stages.append(stage(key, label, *options, *(archive[key] if state else [])))
    return dict(case=CASE, name="Sky130 双 SRAM", scope="冻结的平面规划 DEF → 宏布局、标准单元布局、详细布线与测评", stages=stages)


def catalog(campaign=None, runs=RUNS):
    profiles = full_profiles()
    state = campaign_folder(campaign, runs)[1] if campaign else None
    profiles.insert(0, sram_profile(state))
    return profiles


def freeze(body, runs=RUNS):
    case = body["case"]
    campaign = body.get("campaign") if case == CASE else None
    profile = next((p for p in catalog(campaign, runs) if p["case"] == case), None)
    if not profile:
        raise ValueError("请选择已登记的流程与实验")
    selections = body.get("tools")
    if not isinstance(selections, dict) or set(selections) != {s["id"] for s in profile["stages"]}:
        raise ValueError("每个阶段都需要选择工具，且阶段必须与合同一致")
    for s in profile["stages"]:
        if selections[s["id"]] not in {o["id"] for o in s["tools"]}:
            raise ValueError("阶段与工具不兼容：" + s["label"])
    result = dict(case=case, scope=profile["scope"], tools=selections,
                  stages=[{"id":s["id"], "label":s["label"], "tool":selections[s["id"]]} for s in profile["stages"]])
    if case == CASE and any(tool.startswith(("ieda.","innovus.")) for tool in selections.values()):
        policy = asdict(Policy())
        engines = {}
        for key, tool in selections.items():
            if tool.startswith(("iMP/", "iPL/")):
                _, state = campaign_folder(campaign, runs)
                item = next(t for t in state["trials"] if t["slot"] == tool.split("/")[1])
                fields = ("macro_x","macro_y") if key == "macro" else ("momentum_curve","momentum_cap")
                policy.update({k:item["policy"][k] for k in fields})
                engines[key] = "ieda." + key
            else:
                engines[key] = dispatch_tools.LEGACY.get(tool, tool)
        dispatch_tools.check_selection(case, engines, policy)
        return dict(**result, family=dispatch_tools.FAMILY, engines=engines, policy=policy)
    if case == CASE:
        from .placement_evaluation import placement_report
        from .workbench_metrics import candidate_metrics
        folder, state = campaign_folder(campaign, runs)
        report = placement_report(folder)
        measured = {r["slot"]:r for r in report["candidates"]}
        macro = measured[selections["macro"].split("/")[1]]
        standard = measured[selections["standard"].split("/")[1]]
        policy = {**macro["policy"], **{k:standard["policy"][k] for k in ("momentum_curve", "momentum_cap")}}
        Policy.parse(policy)
        base = measured["baseline"]
        result.update(campaign=campaign, policy=policy, placement_protocol=state["protocol_sha256"],
                      postroute_protocol=base["protocol_sha256"], baseline=base["ppa"], baseline_values=candidate_metrics(base),
                      baseline_job=base["job_id"], source_builds={s:c["binary_sha256"] for s,c in
                      (("macro",macro),("standard",standard))})
    return result
