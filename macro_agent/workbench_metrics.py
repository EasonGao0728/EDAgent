"""Named metrics for placement research and full-backend delivery reports."""
from html import escape
import json

# (key, display name, unit, evidence stage)
FIELDS = [
    ("native_hpwl_um", "HPWL · iPL 原生引脚", "µm", "布局"),
    ("stwl_um", "iPL Steiner 线长估计", "µm", "布局"), ("peak_density","峰值网格密度","","布局"),
    ("overlap_count","重叠违规","项","布局"), ("boundary_count","核心边界违规","项","布局"),
    ("row_count","行与站点对齐违规","项","布局"), ("rail_count","电源轨对齐违规","项","布局"),
    ("def_hpwl_um", "HPWL · DEF 独立引脚复算", "µm", "布局"),
    ("area_std_um2", "标准单元面积", "µm²", "面积"), ("area_macro_um2", "宏单元面积", "µm²", "面积"),
    ("cell_area_um2", "实例总面积", "µm²", "面积"), ("die_area_um2", "Die 面积", "µm²", "面积"),
    ("core_area_um2", "Core 面积", "µm²", "面积"),
    ("setup_wns", "Setup WNS", "ns", "时序"), ("setup_tns", "Setup TNS", "ns", "时序"),
    ("setup_violating_paths", "Setup 违规路径", "条", "时序"), ("setup_paths", "Setup 分析路径", "条", "时序"),
    ("hold_wns", "Hold WNS", "ns", "时序"), ("hold_tns", "Hold TNS", "ns", "时序"),
    ("hold_violating_paths", "Hold 违规路径", "条", "时序"), ("hold_paths", "Hold 分析路径", "条", "时序"),
    ("power_mw", "总功耗", "mW", "功耗"), ("internal_mw", "内部功耗", "mW", "功耗"),
    ("switching_mw", "开关功耗", "mW", "功耗"), ("leakage_mw", "漏电功耗", "mW", "功耗"),
    ("wire_um", "实际布线长度", "µm", "布线"), ("vias", "过孔", "个", "布线"),
    ("routed_nets", "已布网络", "条", "布线"), ("route_nets", "应布网络", "条", "布线"),
    ("overflow_h_pct", "全局布线水平溢出", "%", "拥塞"), ("overflow_v_pct", "全局布线垂直溢出", "%", "拥塞"),
    ("max_hotspot", "最差层热点（工具原值）", "", "拥塞"),
    ("drc_count", "DRC 违规", "个", "规则与连通"), ("grid_off_macros", "原始 DEF 偏格宏", "个", "规则与连通"),
    ("connectivity_clean", "普通网连通检查", "", "规则与连通"), ("max_cap", "电容违规网", "条", "规则与连通"),
    ("max_tran", "转换违规网", "条", "规则与连通"), ("max_fanout", "扇出违规网", "条", "规则与连通"),
    ("macro_s", "宏布局耗时", "s", "效率"), ("standard_s", "标准单元布局耗时", "s", "效率"),
    ("flow_s", "流程耗时", "s", "效率"), ("score", "归一化 QoR 综合分 ↓", "", "选代"),
]

PAPERS = [
    dict(title="Agentic AI for Physical Design R&D", pages="PDF 5–6 · 表 1、2", url="https://doi.org/10.1145/3764386.3779612",
         item="R7DHYBJZ", use="布局 HPWL、耗时、归一化多目标比较"),
    dict(title="AutoDMP", pages="PDF 5–7 · 表 2", url="https://doi.org/10.1145/3569052.3578923",
         item="9D4X69GK", use="区分布局代理与布线后的功耗、面积、线长、时序、DRC 和流程时间"),
    dict(title="ReEvo", pages="PDF 3–4 · 图 1", url="https://proceedings.neurips.cc/paper_files/paper/2024/hash/4ced59d480e07d290b6f29fc8798f195-Abstract-Conference.html",
         item="CE3XSWLP", use="双亲短期反思、交叉测评、长期反思和精英变异"),
]

SRAM_SCOPE = ("Sky130 TT · 1.8 V / 25 °C · 2 ns 理想时钟。布局线长取自 iPL 或独立 DEF 引脚复算。"
              "实际线长取自 NanoRoute。功耗采用 0.1 输入活动率的无矢量估计。DRC 覆盖 LEF 抽象的普通信号布线。"
              "CTS、供电网、宏内部与晶圆厂签核未纳入此协议。")
FULL_SCOPE = ("登记网表至抽象 GDS。面积由最终 DEF 回读，标准单元按 iDB Core 类统计（含填充）。"
              "布线长度与过孔取自 iRT 最终路由摘要，DRC 取自 iDRC 最终去重记录。"
              "iSTA 列出单元延时诊断的最差裕量与时钟组 TNS。此协议未提供提取寄生的时序或功耗。")


def full_metrics(metrics, acceptance, bundle):
    reports = bundle["reports"]
    drc = acceptance["drc"]
    values = {"native_hpwl_um":metrics.get("hpwl_microns"), "drc_count":drc["violation_count"],
              "standard_s":metrics.get("stage_seconds", {}).get("placement"), "flow_s":metrics.get("elapsed_wall_seconds")}
    routing = reports.get("routing")
    if routing:
        route = routing.get("final_route")
        if route is None:
            route = {} if routing.get("truncated") else json.loads(routing["text"]).get("route", {})
        values.update(wire_um=route.get("total_wire_length"), vias=route.get("total_via_num"),
                      routed_nets=route.get("routed_net_num"), route_nets=route.get("total_net_num"))
    def table_rows(stage):
        for line in reports.get(stage, {}).get("text", "").splitlines():
            if line.startswith("|") and line.endswith("|"):
                yield [part.strip() for part in line[1:-1].split("|")]
    for row in table_rows("routed_readback"):
        if len(row) == 2 and row[0] in ("DIE Area ( um^2 )","CORE Area ( um^2 )"):
            key = "die_area_um2" if row[0].startswith("DIE") else "core_area_um2"
            values[key] = float(row[1].split("=")[0])
        if len(row) == 5 and row[0] in ("All Instances","Core","Block"):
            key = {"All Instances":"cell_area_um2", "Core":"area_std_um2", "Block":"area_macro_um2"}[row[0]]
            values[key] = float(row[3])
    by_clock = {}
    for row in table_rows("timing"):
        if len(row) == 8 and row[2] in ("max", "min") and row[6] != "NA":
            key = "setup_wns" if row[2] == "max" else "hold_wns"
            slack = float(row[6])
            values[key] = min(values.get(key, slack), slack)
        if len(row) == 3 and row[1] in ("max", "min") and row[2] != "NA":
            by_clock.setdefault(row[1], {})[row[0]] = float(row[2])
    # Distinct clock groups can share endpoints. Only expose a scalar for a single group.
    for mode, groups in by_clock.items():
        if len(groups) == 1:
            values["setup_tns" if mode == "max" else "hold_tns"] = next(iter(groups.values()))
    return values, by_clock


def candidate_metrics(item):
    seconds = item.get("stage_seconds", {})
    return {**item["ppa"], **item.get("hpwl", {}), **item.get("congestion", {}),
            "macro_s":seconds.get("macro"), "standard_s":seconds.get("standard"), "score":item["score"]}


def html_report(title, scope, values, plan, job_ids, evidence, reference=None):
    def show(v):
        if v is True: return "通过"
        if v is False: return "未通过"
        if v is None: return "未测"
        return escape(str(v))
    def reference_cells(key):
        if reference is None:
            return ""
        before, after = reference.get(key), values.get(key)
        delta = (f"{after-before:+.8g}" if type(before) in (int,float) and type(after) in (int,float) else "—")
        return f"<td>{show(before)}</td><td>{delta}</td>"
    rows = "".join(f"<tr><td>{group}</td><th>{name}</th><td>{show(values.get(key))}</td><td>{unit}</td>{reference_cells(key)}</tr>"
                   for key,name,unit,group in FIELDS)
    comparison = "<th>原始基线</th><th>差值</th>" if reference is not None else ""
    config = "".join(f"<li>{escape(s['label'])} · {escape(s['tool'])}</li>" for s in plan["stages"])
    links = " · ".join(f'<a href="{p["url"]}">{p["title"]} ({p["pages"]})</a>' for p in PAPERS)
    return (f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>{escape(title)}</title>'
            '<style>body{font:16px/1.6 system-ui;max-width:900px;margin:40px auto;padding:0 16px}'
            'table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:6px;border-bottom:1px solid #ccc}'
            'pre{white-space:pre-wrap;overflow-wrap:anywhere}</style>'
            f'<h1>{escape(title)}</h1><p>{escape(scope)}</p><p>服务器作业 {escape(", ".join(job_ids))}</p>'
            f'<h2>执行工具</h2><ol>{config}</ol><h2>测量结果</h2><table><tr><th>类别</th><th>指标</th><th>实测</th><th>单位</th>{comparison}</tr>{rows}</table>'
            f'<h2>证据与覆盖范围</h2><pre>{escape(json.dumps(evidence, ensure_ascii=False, indent=2))}</pre>'
            f'<p>{links}</p></html>')
