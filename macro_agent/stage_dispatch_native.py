"""Server implementations of the seven DEF handoffs for the registered dual SRAM."""
import gzip
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import time

from .def_validation import lef_cells, read_def, section, validate_placement
from .dispatch_tools import CASE, STAGES
from .placement_evidence import used_lef
from .placement_postroute import MMMC, SDC
from .placement_trial import BUILD, FIXTURE, INPUTS, ROOT, compile_version, sha
from .remote_native import RUNTIME

CODE = Path(__file__).parent
REF = ROOT / "cases" / CASE
ROUTER = ROOT / "environments/ieda-aes-router/iEDA"
FLOORPLAN = FIXTURE / "result/iFP_result.def"
MACROS = {"mem0", "mem1"}
SRAM_LIB = "sky130_sram_1rw1r_44x64_8_TT_1p8V_25C.lib"
SRAM_LIB_SHA256 = "e92808d1dd8d3cc4d827e36e64fc07c7c080a93e7d62853c4f28e6a5ad3cd26f"


def ista_sram_library(source):
    """Express six uniform OpenRAM pin ranges as native bus arcs and explicitly indexed bits."""
    widths = {"din0":44, "dout0":44, "addr0":6, "wmask0":6, "dout1":44, "addr1":6}
    ranges = list(re.finditer(r"\bpin\s*\(\s*(\w+)\[(\d+):0\]\s*\)\s*\{", source))
    if len(ranges) != len(widths) or {m[1]:int(m[2])+1 for m in ranges} != widths:
        raise ValueError("SRAM Liberty 引脚范围与注册的时序模型不符")
    for header in reversed(ranges):
        depth = 1
        for brace in re.finditer(r'[{}]', source[header.end():]):
            depth += 1 if brace[0] == "{" else -1
            if not depth:
                end = header.end() + brace.start()
                break
        else:
            raise ValueError("不完整的 SRAM Liberty 引脚组")
        # The original range applies the same timing groups to every bit. Keep the
        # tables once at their enclosing bus and populate iSTA's bit-indexed vector.
        pins = "\n".join(f"        pin({header[1]}[{bit}]) {{ }}" for bit in range(widths[header[1]]))
        source = source[:header.start()] + source[header.end():end] + "\n" + pins + source[end+1:]
    return source


def prepare(work, policy):
    if sha(FLOORPLAN) != INPUTS["iFP_result.def"]:
        raise ValueError("冻结的双 SRAM 平面规划 DEF 校验失败")
    shutil.copytree(FIXTURE / "config", work / "config")
    for name in ("dispatch_ieda.tcl", "dispatch_innovus.tcl"):
        shutil.copyfile(CODE/name, work/name)
    (work / "logs").mkdir()
    (work / "result").mkdir()
    shutil.copyfile(FLOORPLAN, work / "input.def")
    (work / "constraints.sdc").write_text((REF / "sdc/gcd.sdc").read_text() + SDC)
    # iSTA has no remove_from_collection. Enumerate the same non-clock inputs from the frozen DEF.
    pins = read_def(FLOORPLAN)["pins"]
    ports = sorted(name for name, row in pins.items() if name != "clk" and "+ DIRECTION INPUT" in row)
    if not ports or any(not re.fullmatch(r"[\w\[\]]+", name) for name in ports):
        raise ValueError("无法展开双 SRAM 输入端口约束")
    sdc = SDC.replace("[remove_from_collection [all_inputs] [get_ports clk]]", "[get_ports {" + " ".join(ports) + "}]")
    (work/"ieda-constraints.sdc").write_text((REF/"sdc/gcd.sdc").read_text() + sdc)
    (work / "mmmc.tcl").write_text(MMMC.replace("[file normalize constraints.sdc]", "[file join $::env(DISPATCH_DIR) constraints.sdc]"))
    # Bind opposite Verilog and Liberty bus directions by explicit bit indices.
    def bus(m):
        port, net = m.groups()
        width = 6 if port in ("wmask0", "addr0", "addr1") else 44
        return "." + port + "({" + ",".join(f"{net}[{i}]" for i in range(width)) + "})"
    linked, count = re.subn(r"\.(wmask0|addr0|addr1|din0|dout0|dout1)\((\w+)\)", bus, (REF/"netlist/gcd_sram.v").read_text())
    if count != 12:
        raise ValueError("双 SRAM 逻辑网表与登记接口不同")
    (work/"linked.v").write_text(linked)
    tech = (REF/"pdk/lef/sky130_fd_sc_hs.tlef").read_text()
    if tech.count("\nLAYER li1\n") != 1:
        raise ValueError("工艺 LEF 与登记接口不同")
    (work/"tech.lef").write_text(tech.replace("\nLAYER li1\n", "\nLAYER unused_well_cut\n  TYPE CUT ;\nEND unused_well_cut\n\nLAYER li1\n"))
    if policy.macro_x or policy.macro_y or policy.momentum_curve or policy.momentum_cap != 100:
        compile_version(work, policy)


def build_connectivity_checker(folder):
    """Use the official iEDA build's own headers, compiler flags and iDB libraries."""
    build = BUILD/"build"
    origin = BUILD/"source/src/platform/data_manager/idm_checker.cpp"
    commands = json.loads((build/"compile_commands.json").read_bytes())
    entry, = (item for item in commands if item["file"] == str(origin))
    argv = shlex.split(entry["command"])
    local_source = folder/"dispatch_connectivity.cpp"
    shutil.copyfile(CODE/local_source.name, local_source)
    obj = folder/"connectivity.o"
    argv[argv.index(str(origin))] = str(local_source)
    argv[argv.index("-o") + 1] = str(obj)
    argv[1:1] = ["-iquote", str(origin.parent)]
    binary = folder/"idb-connectivity"
    with (folder/"connectivity-build.log").open("w") as log:
        subprocess.run(argv, cwd=entry["directory"], check=True, timeout=120, stdout=log, stderr=log)
        command = subprocess.check_output(["ninja", "-t", "commands", "iEDA"], cwd=build, text=True).splitlines()[-1]
        args = shlex.split(command)
        if args[:2] != [":", "&&"] or args[-2:] != ["&&", ":"]:
            raise ValueError("无法识别 iEDA 的原生链接命令")
        args = args[2:-2]
        main, = (v for v in args if v.endswith("/ieda_main.cpp.o"))
        args[args.index(main)] = str(obj)
        args[args.index("-o") + 1] = str(binary)
        subprocess.run(args, cwd=build, check=True, timeout=120, stdout=log, stderr=log)
    return {"source_sha256":sha(local_source), "executable_sha256":sha(binary)}


def ieda_command(work, folder, source, stage, refined=False):
    args = ["bwrap", "--die-with-parent", "--unshare-user", "--unshare-pid", "--unshare-net", "--unshare-ipc", "--unshare-uts"]
    for base in ("/bin", "/usr", "/lib", "/lib64"):
        args += ["--ro-bind", base, base]
    args += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--ro-bind", str(RUNTIME), "/opt/runtime",
             "--ro-bind", str(work), "/work", "--bind", str(folder), "/work/result", "--ro-bind", str(REF), "/reference",
             "--ro-bind", str(source), "/stage-input.def", "--ro-bind", str(work/"dispatch_ieda.tcl"), "/stage.tcl",
             "--chdir", "/work/result", "--clearenv", "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "HOME", "/tmp",
             "--setenv", "TCL_LIBRARY", "/opt/runtime/tcl8.6", "--setenv", "OMP_NUM_THREADS", "2",
             "--setenv", "DISPATCH_STAGE", stage]
    binary = RUNTIME/"iEDA"
    executable = "/opt/runtime/iEDA"
    if stage == "macro" and not refined:
        args += ["--ro-bind", str(REF/"tools/hmetis2.0pre1"), "/src/third_party/hmetis/hmetis2.0pre1"]
    if stage == "routing":
        binary, executable = ROUTER, "/router"
        if sha(binary) != json.loads((binary.parent/"manifest.json").read_bytes())["binary_sha256"]:
            raise ValueError("iRT 可执行文件与服务器清单不同")
        args += ["--ro-bind", str(ROUTER), executable]
    if refined:
        binary = work/"build/iEDA"
        invocation = ["/work/build/iEDA"]
    else:
        invocation = ["/opt/runtime/ld-linux-x86-64.so.2", "--library-path", "/opt/runtime/lib", executable]
    return args + invocation + ["-script", "/stage.tcl"], sha(binary)


def innovus_command(work, folder, source, stage):
    loc = work/"locale"
    if not loc.is_dir():
        loc.mkdir()
        subprocess.run(["localedef", "--no-archive", "-i", "en_US", "-f", "UTF-8", str(loc/"en_US.UTF-8")], check=True)
    # The legacy DEF reader also accepts gzip. Supply a complete, stage-local stream.
    compressed = folder/"handoff.def.gz"
    with source.open("rb") as original, gzip.open(compressed,"wb") as stream:
        shutil.copyfileobj(original, stream)
    env = dict(DISPATCH_DIR=str(work), DISPATCH_STAGE=stage, PPA_REF=str(REF), STAGE_INPUT=str(compressed),
               LANG="en_US.UTF-8", LC_ALL="en_US.UTF-8", LANGUAGE="en", LOCPATH=str(loc), TMPDIR=str(folder))
    args = ["env", *(k + "=" + v for k, v in env.items()), "innovus", "-no_gui", "-init", str(work/"dispatch_innovus.tcl"), "-log", "native.log"]
    return ["bash", "-lc", "exec " + shlex.join(args)], sha(Path(shutil.which("innovus")))


def execute(work, folder, source, stage, provider, refined=False):
    folder.mkdir()
    checker = build_connectivity_checker(folder) if (stage, provider) == ("drc", "ieda") else None
    if (stage, provider) == ("analysis", "ieda"):
        original = REF/"pdk/lib"/SRAM_LIB
        if sha(original) != SRAM_LIB_SHA256:
            raise ValueError("SRAM Liberty 与已注册的时序输入不同")
        (folder/"sram-bit-pins.lib").write_text(ista_sram_library(original.read_text()))
    for sub in {"standard": ["pl/report"], "routing": ["rt"], "drc": ["drc", "report"], "analysis": ["timing", "power"]}.get(stage, []):
        (folder/sub).mkdir(parents=True)
    script = work/("dispatch_" + provider + ".tcl")
    args, binary_hash = (ieda_command(work, folder, source, stage, refined) if provider == "ieda"
                         else innovus_command(work, folder, source, stage))
    log = folder/"console.log"
    timeout = json.loads((REF/"manifest.json").read_bytes())["budget"]["wall_seconds"] if stage == "routing" and provider == "ieda" else 900
    with log.open("wb") as out:
        rc = subprocess.run(["timeout", "--foreground", "--kill-after=10", str(timeout), *args], cwd=folder, stdout=out, stderr=out).returncode
    output = log.read_text(errors="replace")
    if rc or "DISPATCH_STAGE_OK " + stage not in output.splitlines():
        raise ValueError(f"{stage} · {provider} 退出码 {rc}\n" + output[-1400:])
    result = {"entry_sha256": sha(script), "executable_sha256": binary_hash, "log_sha256": sha(log)}
    if provider == "innovus":
        identity = re.search(r"^DISPATCH_NATIVE_SHA256 ([a-f0-9]{64})$", output, re.M)
        if not identity:
            raise ValueError("缺少 Innovus 原生进程版本回执")
        result.update(launcher_sha256=binary_hash, executable_sha256=identity[1])
    if checker:
        result["idb_connectivity"] = checker
    if (stage, provider) == ("analysis", "ieda"):
        result["sram_liberty"] = {"source_sha256":SRAM_LIB_SHA256, "adapted_sha256":sha(folder/"sram-bit-pins.lib")}
    return result


def io_shapes(design):
    """Both readers may rotate or translate the one rectangular port representation."""
    shapes = {}
    for name, row in design["pins"].items():
        pat = r"\(\s*(-?\d+)\s+(-?\d+)\s*\)"
        p = re.search(r"\+\s+(?:PLACED|FIXED)\s*" + pat + r"\s+(\w+)", row)
        rect = re.search(r"\+\s+LAYER\s+(\w+)\s*" + pat + r"\s*" + pat, row)
        if not p or not rect or row.count("+ LAYER") != 1:
            raise ValueError("无法回读 IO 几何 " + name)
        x, y = map(int, p.groups()[:2])
        def absolute(a, b):
            dx, dy = {"N":(a,b), "S":(-a,-b), "W":(-b,a), "E":(b,-a),
                      "FN":(-a,b), "FS":(a,-b), "FW":(-b,-a), "FE":(b,a)}[p[3]]
            return x+dx, y+dy
        a,b,c,d = map(int,rect.groups()[1:])
        points = (absolute(a,b),absolute(c,d))
        shapes[name] = (rect[1], tuple(sorted(v[0] for v in points)), tuple(sorted(v[1] for v in points)))
    return shapes


def check_design(before, after):
    masters = lambda d: {n:c["master"] for n,c in d["components"].items()}
    if (any(before[k] != after[k] for k in ("design", "units", "die", "nets"))
            or masters(before) != masters(after) or io_shapes(before) != io_shapes(after)):
        raise ValueError("原生 DEF 的设计、单位、实例、网络端点或 IO 几何与输入不符")


def placement_output(source, native, destination, stage, values):
    before, after = read_def(source), read_def(native)
    check_design(before, after)
    chosen = MACROS if stage == "macro" else set(before["components"]) - MACROS
    if stage == "standard" and any(before["components"][m]["placement"][1:] != after["components"][m]["placement"][1:] for m in MACROS):
        raise ValueError("标准单元布局移动了固定宏")
    # Merge only this placer's coordinates. Keep the original rows, tracks and IO syntax.
    text = source.read_text()
    start, end = re.search(r"(?ms)^COMPONENTS\s+\d+\s*;.*?^END COMPONENTS", text).span()
    off_grid = 0
    def row(m):
        nonlocal off_grid
        name, master = m.group(1, 2)
        if name not in chosen:
            return m[0]
        p = after["components"][name]["placement"]
        if not p or min(p[1:3]) < 0:
            raise ValueError("原生布局返回未放置实例 " + name)
        _, x, y, orient = p
        if stage == "macro":
            xx, yy = ((v+2)//5*5 for v in (x,y))
            off_grid += int((x,y) != (xx,yy))
            x, y = xx, yy
        status = "FIXED" if stage == "macro" else "PLACED"
        return f"- {name} {master} + {status} ( {x} {y} ) {orient} ;"
    components = re.sub(r"(?m)-\s+(\S+)\s+(\S+)[^;]*;", row, text[start:end])
    destination.write_text(text[:start] + components + text[end:])
    if stage == "macro":
        values["grid_off_macros"] = off_grid


def validate(work, source, values):
    from .pin_metrics import measure
    d = read_def(source)
    manifest = json.loads((REF/"manifest.json").read_bytes())
    lefs = [REF/f for f in manifest["cell_lefs"]]
    check = validate_placement(read_def(FLOORPLAN), read_def(work/"macro.def"), d, lefs, policy=manifest)
    if not check["passed"]:
        raise ValueError("独立布局检查失败：" + ", ".join(check["errors"][:4]))
    adapted = work/"used.lef"
    adapted.write_text(used_lef({c["master"] for c in d["components"].values()}))
    hpwl = measure(source, [adapted])
    cells = lef_cells(adapted, d["units"])
    area = sum(cells[c["master"]]["size"][0]*cells[c["master"]]["size"][1] for c in d["components"].values())/d["units"]**2
    lx, ly, ux, uy = d["die"]
    values.update(def_hpwl_um=hpwl["hpwl_um"], cell_area_um2=area, area_std_um2=hpwl["standard_cell_area_um2"],
                  area_macro_um2=area-hpwl["standard_cell_area_um2"], die_area_um2=(ux-lx)*(uy-ly)/d["units"]**2)
    return check


def collect_metrics(stage, engine, folder, values):
    from .placement_evaluation import value
    from .workbench_metrics import full_metrics
    text = (folder/"console.log").read_text(errors="replace")
    if stage == "routing":
        rows = section((folder/"native.def").read_text(), "NETS")
        values.update(route_nets=len(rows), routed_nets=sum(bool(re.search(r"\+\s+(?:ROUTED|FIXED)\b", row)) for row in rows))
        if not values["routed_nets"]:
            raise ValueError("路由器没有导出已布信号网")
        if engine == "innovus":
            # NanoRoute emits the same summaries during global and detailed routing.
            lengths = re.findall(r"^#Total wire length = ([\d.]+) um", text, re.M)
            vias = re.findall(r"^#Total number of vias = (\d+)", text, re.M)
            if not lengths or len(lengths) != len(vias):
                raise ValueError("NanoRoute 最终线长与过孔汇总缺失")
            values.update(wire_um=float(lengths[-1]), vias=int(vias[-1]))
        else:
            report = folder/"rt/violation_reporter/route_summary.json"
            if report.is_file():
                route = json.loads(report.read_bytes())["route"]
                values.update(wire_um=route["total_wire_length"], vias=route["total_via_num"])
    elif stage == "drc":
        if engine == "innovus":
            report = (folder/"drc.rpt").read_text()
            values["drc_count"] = 0 if "No DRC violations were found" in report else value(r"Total Violations\s*:\s*(\d+)", report, int)
            report = (folder/"connectivity.rpt").read_text()
            values["connectivity_clean"] = "Found no problems or warnings." in report
        else:
            report = json.loads((folder/"drc_summary.json").read_bytes())
            if report.get("execution_started") is not True or not report.get("checked") or type(report.get("violation_count")) is not int:
                raise ValueError("iDRC 未返回有效的规则覆盖与最终计数")
            values["drc_count"] = report["violation_count"]
            connection = (folder/"connectivity.rpt").read_text()
            count = value(r"^nets (\d+)$", connection, int)
            opens = value(r"^disconnected (\d+)$", connection, int)
            clean = value(r"^clean ([01])$", connection, int) == 1
            if count != values.get("route_nets") or clean != (opens == 0):
                raise ValueError("iDB 连通性检查的网络数或状态不符")
            values.update(connectivity_clean=clean, disconnected_nets=opens)
    elif stage == "analysis":
        if engine == "innovus":
            power = (folder/"power.rpt").read_text()
            if "Power Units = 1mW" not in power:
                raise ValueError("未识别的 Innovus 功耗单位")
            for key, label in (("power_mw","Power"), ("internal_mw","Internal Power"), ("switching_mw","Switching Power"), ("leakage_mw","Leakage Power")):
                values[key] = value("^Total " + label + r":\s*([\d.eE+-]+)", power)
            for phase, tag in (("setup",""), ("hold","_hold")):
                file, = (folder/"timing").rglob("dual_sram" + tag + ".summary.gz")
                summary = gzip.decompress(file.read_bytes()).decode()
                for key, label, cast in (("wns",r"WNS \(ns\)",float), ("tns",r"TNS \(ns\)",float),
                                         ("violating_paths","Violating Paths",int), ("paths","All Paths",int)):
                    values[phase+"_"+key] = value(label + r":\|\s*([-\d.]+)", summary, cast)
                if phase == "setup":
                    for key in ("max_cap", "max_tran", "max_fanout"):
                        values[key] = value(r"^\|\s*" + key + r"\s*\|\s*(\d+)", summary, int)
        else:
            timing = (folder/"timing/gcd.rpt").read_text()
            data, _ = full_metrics({}, {"drc":{"violation_count": None}}, {"reports":{"timing":{"text":timing}}})
            values.update({k:v for k,v in data.items() if k.startswith(("setup_", "hold_")) and v is not None})
            power = (folder/"power/gcd.pwr").read_text(errors="replace")
            activity = json.loads((folder/"power/activity_source.json").read_bytes())
            toggle = activity.get("toggle_default")
            if activity.get("refused") is not False or type(toggle) not in (float,int) or not math.isclose(toggle, 0.1, rel_tol=1e-6):
                raise ValueError("iPower 缺少 0.1 显式翻转率的活动来源回执")
            values["power_activity"] = activity
            values["power_mw"] = 1000 * value(r"Total Power\s*==\s*([\d.eE+-]+)\s+W", power)
            for field, name in (("switching_mw", "Net Switch Power"), ("internal_mw", "Cell Internal Power"), ("leakage_mw", "Cell Leakage Power")):
                values[field] = 1000 * value(name + r"\s*==\s*([\d.eE+-]+)", power)
            if "setup_wns" not in values or "hold_wns" not in values:
                raise ValueError("iSTA 未产生双 SRAM 的 setup/hold 时序结果")


def verified_measurements(work, row):
    """Rebuild final metrics from the frozen native reports on delivery or reconnect."""
    if sha(work/"routing/native.def") != row["final_def_sha256"]:
        raise ValueError("服务器最终 DEF 与回执不符")
    values = dict(row["values"])
    for receipt in row["receipts"]:
        stage = receipt["stage"]
        if stage not in ("routing", "drc", "analysis"):
            continue
        folder = work/stage
        for name, expected in {"console.log":receipt["log_sha256"], **receipt["reports"]}.items():
            if sha(folder/name) != expected:
                raise ValueError(stage + " 原生报告与回执不符：" + name)
        collect_metrics(stage, receipt["tool"].split(".")[0], folder, values)
    return values


def run_stage(work, stage, engine, source, policy, values):
    folder = work/stage
    started = time.monotonic()
    refine_std = stage == "standard" and (policy.momentum_curve or policy.momentum_cap != 100)
    record = execute(work, folder, source, stage, engine, bool(refine_std))
    native = folder/"native.def"
    target = source
    if stage in ("macro", "standard"):
        if stage == "macro" and (policy.macro_x or policy.macro_y):
            refined = work/"refinement"
            record["refinement"] = execute(work, refined, native, stage, "ieda", refined=True)
            native = refined/"native.def"
        target = work/(stage + ".def")
        placement_output(source, native, target, stage, values)
    elif stage in ("input","validate","routing"):
        before, after = read_def(source), read_def(native)
        check_design(before, after)
        if stage in ("validate","routing") and any(c["placement"][1:] != after["components"][n]["placement"][1:] for n,c in before["components"].items()):
            raise ValueError("回读或布线移动了已放置实例")
        if stage == "routing":
            target = native
        if stage == "validate":
            record["placement_check"] = validate(work, source, values)
    collect_metrics(stage, engine, folder, values)
    seconds = round(time.monotonic()-started, 3)
    if stage in ("macro","standard"):
        values[stage+"_s"] = seconds
    record.update(stage=stage, tool=engine+"."+stage, seconds=seconds, input_sha256=sha(source), output_sha256=sha(target),
                  reports={str(f.relative_to(folder)):sha(f) for f in sorted(folder.rglob("*")) if f.is_file()
                           and (f.suffix in (".rpt",".pwr") or f.name.endswith(".summary.gz") or f.name in ("route_summary.json","drc_summary.json","activity_source.json"))})
    return target, record


def inventory():
    from .dispatch_tools import ENGINES
    common = [FLOORPLAN, FIXTURE/"config/pl_default_config.json", REF/"manifest.json", REF/"netlist/gcd_sram.v",
              REF/"sdc/gcd.sdc", REF/"pdk/lef/sky130_fd_sc_hs.tlef"]
    needed = [("案例输入", all(p.is_file() for p in common)), ("Liberty", bool(list((REF/"pdk/lib").glob("*.lib"))))]
    answers = {}
    for stage in STAGES:
        for engine in ENGINES:
            requirements = list(needed)
            if engine == "ieda":
                requirements += [("iEDA", (RUNTIME/"iEDA").is_file()), ("bubblewrap", bool(shutil.which("bwrap")))]
                if stage == "macro":
                    requirements.append(("宏布局分区器", (REF/"tools/hmetis2.0pre1").is_file()))
                if stage == "routing":
                    requirements.append(("Sky130 iRT", ROUTER.is_file()))
                if stage == "drc":
                    requirements.append(("iDB 原生连通检查构建", (BUILD/"build/lib/libidm.a").is_file()
                                         and (BUILD/"build/compile_commands.json").is_file() and bool(shutil.which("ninja"))))
            else:
                requirements.append(("Innovus", bool(shutil.which("innovus"))))
            missing = [name for name, ok in requirements if not ok]
            answers[engine+"."+stage] = dict(available=not missing, reason="缺少 " + "、".join(missing) if missing else "")
    return answers
