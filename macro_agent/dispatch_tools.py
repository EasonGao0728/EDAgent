"""The seven selectable native stages of the Sky130 dual-SRAM protocol."""
from .placement_policy import CASE, Policy

FAMILY = "dual-sram-stage-dispatch-v1"
STAGES = {
    "input": ("布局输入", "iDB · DEF 导入", "init_design / defIn"),
    "macro": ("宏单元布局", "iMP · 宏布局", "planDesign"),
    "standard": ("标准单元布局", "iPL · 标准单元布局", "placeDesign"),
    "validate": ("布局检查与回读", "iDB · DEF 回读与独立布局检查", "checkPlace / defOut"),
    "routing": ("详细布线", "iRT · 详细布线", "NanoRoute · routeDesign"),
    "drc": ("布线与连通检查", "iDRC / iDB · 规则与网络检查", "verify_drc / verifyConnectivity"),
    "analysis": ("时序与功耗分析", "iSTA / iPower · 单元延时与功耗", "extractRC / timeDesign / report_power"),
}
ENGINES = ("ieda", "innovus")
LEGACY = {"frozen_def": "ieda.input", "ipl_def": "ieda.validate", "nanoroute": "innovus.routing",
          "verify_regular": "innovus.drc", "tt_power_sta": "innovus.analysis"}


def native_options(stage):
    _, ieda, innovus = STAGES[stage]
    return [("ieda." + stage, "iEDA · " + ieda), ("innovus." + stage, "Innovus · " + innovus)]


def check_selection(case, tools, policy):
    if case != CASE or not isinstance(tools, dict) or set(tools) != set(STAGES):
        raise ValueError("双 SRAM 调度需要完整的七阶段配置")
    for stage, tool in tools.items():
        if tool not in {engine + "." + stage for engine in ENGINES}:
            raise ValueError("阶段与工具不兼容：" + stage)
    parsed = Policy.parse(policy)
    if (tools["macro"] == "innovus.macro" and (parsed.macro_x or parsed.macro_y)
            or tools["standard"] == "innovus.standard" and (parsed.momentum_curve or parsed.momentum_cap != 100)):
        raise ValueError("iEDA 源码变体只能用于对应的 iEDA 阶段")
    return parsed
