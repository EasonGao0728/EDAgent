"""Server-side execution of iEDA refinements on audited public 2-D placement checkpoints."""
import gzip
from contextlib import contextmanager
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time

from .placement_policy import ORIGINAL, Policy, digest
from .placement_trial import ROOT, TERMINAL, atomic, capped, compile_version, sha

BENCH = Path(os.environ.get("IEDA_BENCHMARK_ROOT", "/srv/benchmarks/iBench/benchmarks")).resolve()
FAMILY = "ibench-ipl-refinement-v1"


def load(path):
    return json.loads(path.read_bytes())


def confined(parent, value):
    path = (parent / value).resolve(strict=True)
    if not path.is_relative_to(BENCH) or not path.is_file():
        raise ValueError("输入不在基准库内")
    return path


def design_folder(case):
    if not isinstance(case, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}", case):
        raise ValueError("无效的案例编号")
    folder = (BENCH / "designs" / case).resolve()
    if folder.parent != BENCH / "designs":
        raise ValueError("案例目录不匹配")
    return folder


def inputs(d, meta):
    pdk = meta["pdk"]
    if pdk not in ("nangate45", "sky130", "asap7"):
        raise ValueError("等待工艺库授权或适配")
    if meta.get("tiers", 1) != 1 or "hetero" in d.name.lower():
        raise ValueError("当前仅支持单层工艺")
    manifest = load(d / "benchmark_package.json")
    artifact = manifest["stages"]["placement"]["artifacts"]["def"]
    checked = load(d / "report/baseline/artifact_validation.json")["placement"]
    expected = artifact["uncompressed_sha256"]
    if checked["status"] != "PASS" or checked["def_sha256"] != expected or not re.fullmatch("[a-f0-9]{64}", expected):
        raise ValueError("缺少通过核验的布局 DEF")
    data = meta["inputs"]
    def lib(name):
        if name.startswith("$PDK/"):
            local = {"nangate45":"swerv_nangate45", "sky130":"gcd_legacy"}
            roots = [ROOT / "qualification-evidence/placement-pdks" / pdk, BENCH / "common/2d_pdk" / pdk]
            if pdk in local:
                roots.append(ROOT / "cases/ibench" / local[pdk] / "pdk")
            for root in roots:
                file = (root / name[5:]).resolve()
                if file.is_relative_to(root.resolve()) and file.is_file():
                    return file
            raise ValueError("缺少已授权的工艺文件 "+Path(name).name)
        return confined(d, name)
    lefs = [lib(data["tech_lef"]), *[lib(k) for k in (data.get("cells_lefs") or [data["cells_lef"]])]]
    return confined(d, artifact["path"]), expected, lefs, checked


@lru_cache(maxsize=512)
def hard_masters(file):
    return {m[1] for m in re.finditer(r"(?ms)^MACRO\s+(\S+)[^\n]*\n(.*?)^END\s+\1\s*$",file.read_text(errors="replace"))
            if re.search(r"\bCLASS\s+BLOCK\b",m[2])}


def describe(case):
    d = design_folder(case)
    meta = load(d / "design.json")
    row = dict(id=case, pdk=meta.get("pdk"), category=meta.get("role"), size=meta.get("scale"),
               cells=None, macros=None, ready=False, reason="", family=FAMILY)
    try:
        _, expected, lefs, checked = inputs(d, meta)
        masters = checked.get("masters", {})
        row.update(ready=True, checkpoint=expected, instances=checked.get("components"))
        if masters and sum(masters.values())==checked.get("components"):
            hard=set().union(*(hard_masters(file) for file in lefs[1:]))
            row["macros"]=sum(count for name,count in masters.items() if name in hard)
            row["cells"]=checked["components"]-row["macros"]
    except (ValueError, OSError, KeyError, TypeError) as exc:
        row["reason"] = str(exc) if isinstance(exc, ValueError) else "缺少已核验的布局 DEF 或所需 LEF"
    return row


def inventory():
    return [describe(d.name) for d in sorted((BENCH / "designs").iterdir())
            if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}", d.name) and (d / "design.json").is_file()]


def reference(case):
    d=design_folder(case)
    data=load(d/"report/baseline/metrics.json")
    result={}
    for stage in ("placement","routing"):
        raw=data.get(stage) or {}
        selected={k:raw[k] for k in ("physical_stage_status","die_area_um2","core_area_um2","cell_area_um2",
                  "instances","nets","vias","drc_violations","wirelength_um") if k in raw and not isinstance(raw[k],dict)}
        timing=raw.get("timing") or {}
        selected["clocks"]={name:{k:v for k,v in c.items() if k in ("setup_wns_ns","hold_wns_ns","setup_tns_ns","hold_tns_ns")}
                            for name,c in (timing.get("clocks") or {}).items() if isinstance(c,dict)}
        if selected:result[stage]=selected
    return dict(case=case,stages=result,sha256=sha(d/"report/baseline/metrics.json"),
                source="iBench / report/baseline/metrics.json")


def macro_status(text, masters, status, new):
    def change(m):
        return m[1] + (new if m[2] in masters else m[3])
    return re.sub(r"(?m)^(\s*-\s+\S+\s+(\S+)\s+\+\s+)("+status+r")(?=\s*\()", change, text)


def evaluate(work, request):
    from .def_validation import read_def
    from .remote_native import RUNTIME
    d = design_folder(request["case"])
    meta = load(d / "design.json")
    checkpoint, expected, lefs, checked = inputs(d, meta)
    if request["checkpoint"] != expected:
        raise ValueError("服务器布局输入已更新，请重新提交")
    for sub in ("logs", "config", "result/pl/report"):
        (work / sub).mkdir(parents=True, exist_ok=True)
    original = work / "checkpoint.def"
    with (gzip.open(checkpoint, "rb") if checkpoint.suffix == ".gz" else checkpoint.open("rb")) as src, original.open("wb") as dst:
        shutil.copyfileobj(src, dst)
    if sha(original) != expected:
        raise ValueError("布局文件哈希与服务器清单不同")
    source = read_def(original)
    if len(source["components"]) != checked["components"]:
        raise ValueError("输入实例清单不匹配")
    # Parse only the placement properties. LEF macro origins need not be zero for area measurement.
    masters = {}
    for file in lefs[1:]:
        for m in re.finditer(r"(?ms)^MACRO\s+(\S+)[^\n]*\n(.*?)^END\s+\1\s*$", file.read_text(errors="replace")):
            size = re.search(r"\bSIZE\s+([\d.]+)\s+BY\s+([\d.]+)\s*;", m[2])
            if size:
                masters[m[1]] = (float(size[1])*float(size[2]),bool(re.search(r"\bCLASS\s+BLOCK\b",m[2])))
    blocks = {k for k, (_, block) in masters.items() if block}
    missing = {v["master"] for v in source["components"].values()} - set(masters)
    if missing:
        raise ValueError("LEF 缺少实际使用的单元 " + ", ".join(sorted(missing)[:4]))
    hard = {n for n,v in source["components"].items() if v["master"] in blocks}
    policy = Policy.parse(request["policy"])
    (work / "input.def").write_text(macro_status(original.read_text(), blocks, "FIXED", "PLACED"))
    compiled = compile_version(work, policy)
    atomic(work / "config/flow.json", {"ConfigPath":{"idb_path":"/work/config/db.json","ipl_path":"/work/config/pl.json"}})
    atomic(work / "config/db.json", {"INPUT":{}, "OUTPUT":{"output_dir_path":"/work/result"}})
    # Copy a versioned PL template shipped with this adapter and include it in the protocol.
    template = Path(__file__).with_name("benchmark_pl_config.json")
    shutil.copyfile(template, work / "config/pl.json")
    pre = ["flow_init -config /work/config/flow.json","db_init -config /work/config/db.json",
           "tech_lef_init -path /lib0.lef","lef_init -path [list "+" ".join("/lib%d.lef"%i for i in range(1,len(lefs)))+"]"]
    def run(name, source_path, commands):
        script = work / (name+".tcl")
        script.write_text("if {[catch {\n"+"\n".join(pre+["def_init -path "+source_path]+commands)+
                          '\nputs "LAYOUT_STAGE_OK"\n} message]} {puts stderr $message; exit 1}\nflow_exit\n')
        args = ["bwrap","--die-with-parent","--unshare-user","--unshare-pid","--unshare-net","--unshare-ipc","--unshare-uts"]
        for p in ("/bin","/usr","/lib","/lib64"):
            args += ["--ro-bind",p,p]
        args += ["--proc","/proc","--dev","/dev","--tmpfs","/tmp","--ro-bind",str(RUNTIME/"tcl8.6"),"/tcl",
                 "--ro-bind",str(work),"/work","--bind",str(work/"result"),"/work/result"]
        for i, file in enumerate(lefs):
            args += ["--ro-bind",str(file),"/lib%d.lef"%i]
        args += ["--chdir","/work/result","--clearenv","--setenv","HOME","/tmp","--setenv","TCL_LIBRARY","/tcl",
                 "--setenv","PATH","/usr/bin:/bin","/usr/bin/timeout","--kill-after=5","600","/work/build/iEDA","-script","/work/"+script.name]
        log = work / "logs" / (name+".log")
        start = time.monotonic()
        with log.open("wb") as out:
            code = subprocess.run(args, stdout=out, stderr=out).returncode
        if code or b"LAYOUT_STAGE_OK" not in log.read_bytes()[-12000:]:
            tail = log.read_bytes()[-900:].decode(errors="replace")
            raise ValueError(name+" iEDA 未完成 ("+str(code)+") "+tail)
        return time.monotonic()-start
    macro_s = 0
    initial = "/work/input.def"
    if hard:
        macro_s = run("macro", initial, ["init_pl -config /work/config/pl.json","placer_run_mp","def_save -path /work/result/macro.def"])
        placed_macros = work / "result/macro.def"
        (work / "fixed.def").write_text(macro_status(placed_macros.read_text(), blocks, "PLACED", "FIXED"))
        initial = "/work/fixed.def"
    standard_s = run("standard",initial,["run_placer -config /work/config/pl.json","def_save -path /work/result/placed.def"])
    placed = work / "result/placed.def"
    out = read_def(placed)
    def names(v):
        return {n:c["master"] for n,c in v["components"].items()}
    if not (out["design"]==source["design"] and out["units"]==source["units"] and out["die"]==source["die"]
            and out["nets"]==source["nets"] and set(out["pins"])==set(source["pins"]) and names(out)==names(source)):
        raise ValueError("布局回读的设计、实例或网络端点发生变化")
    for n,c in source["components"].items():
        final = out["components"][n]["placement"]
        if not final or (n not in hard and c["placement"] and c["placement"][0] in ("FIXED","COVER") and final != c["placement"]):
            raise ValueError("未放置实例或固定实例发生移动 "+n)
    def pin_locations(v):
        return {n:re.findall(r"\+\s*(?:FIXED|PLACED|COVER)\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*(\w+)",p) for n,p in v["pins"].items()}
    if pin_locations(out)!=pin_locations(source):
        raise ValueError("顶层端口位置发生变化")
    summary = work / "result/pl/report/summary_report.txt"
    report = summary.read_text()
    def metric(label):
        m = re.search(r"(?m)^\|\s*"+re.escape(label)+r"\s*\|\s*([\d.eE+-]+)\s*\|", report)
        if not m: raise ValueError("iPL 未返回 "+label)
        return float(m[1])
    areas = [masters[c["master"]][0] for c in source["components"].values()]
    macro_area = sum(masters[source["components"][n]["master"]][0] for n in hard)
    box = out["die"]
    v = dict(native_hpwl_um=metric("Total HPWL")/out["units"],stwl_um=metric("Total STWL")/out["units"],
             peak_density=metric("Peak BinDensity"),overlap_count=int(metric("Overlap Violated Count")),
             boundary_count=int(metric("Core Range Violated Count")),row_count=int(metric("Row/Site Alignment Violated Count")),
             rail_count=int(metric("Power Alignment Violated Count")),cell_area_um2=sum(areas),
             area_std_um2=sum(areas)-macro_area,area_macro_um2=macro_area,die_area_um2=(box[2]-box[0])*(box[3]-box[1])/out["units"]**2,
             macro_s=macro_s,standard_s=standard_s)
    protocol = digest([FAMILY, expected, [sha(p) for p in lefs],sha(template),sha(Path(__file__)),ORIGINAL,compiled["link_recipe_sha256"]])
    return dict(values=v, protocol_sha256=protocol, binary_sha256=compiled["binary_sha256"],patch=compiled["patch"],
                def_sha256=sha(placed), summary_sha256=sha(summary), checkpoint=expected, macros=len(hard),
                instances=len(areas), nets=len(out["nets"]), scope="iEDA 布局回读与原生 iPL 报告；功耗、时序和布线 DRC 未测。")


def job_files(job):
    if not re.fullmatch(r"bp-[a-f0-9]{24}",job):
        raise ValueError("无效作业编号")
    work = ROOT/"runs"/("layout-"+job)
    return work, work/"jobs"/(job+".json")


@contextmanager
def job_lock(path):
    import fcntl
    with path.open("a+b") as stream:
        fcntl.flock(stream,fcntl.LOCK_EX)
        yield


def worker(job):
    work, path = job_files(job)
    with job_lock(work/"launch.lock"):
        row = load(path)
    try:
        capped()
        result = evaluate(work, row["request"])
        changes = dict(status="completed",result=result)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        changes = dict(status="failed",error=str(exc))
    with job_lock(work/"finish.lock"):
        current = load(path)
        if current["status"] not in TERMINAL:
            atomic(path,dict(current,finished=time.time(),**changes))
    # Keep evidence and source patch, release transient link output after the worker exits.
    if (work/"build/iEDA").exists():
        (work/"build/iEDA").unlink()


def dispatch(req):
    from .remote_native import identity
    from .remote_platform import locked
    from .swerv_screening import active_jobs
    if os.getuid() != ROOT.stat().st_uid or not os.getuid():
        raise ValueError("服务器账户不匹配")
    if req.get("action")=="inventory":
        return dict(cases=inventory(),checked=time.time())
    if req.get("action")=="reference":
        return reference(req["case"])
    action = req["action"]
    if action not in ("start","status","cancel"):
        raise ValueError("无效操作")
    job=req["job_id"]
    work,path=job_files(job)
    with locked(ROOT/"scheduler"):
        if path.exists():
            with job_lock(work/"finish.lock"):
                row=load(path)
                if action=="start" and row["request"]!=req:raise ValueError("作业身份冲突")
                if row["status"] not in TERMINAL:
                    alive=identity(row["pid"])==row["start_ticks"]
                    if not alive or action=="cancel":
                        if alive:os.killpg(row["pid"],signal.SIGTERM)
                        row.update(status="cancelled" if alive else "lost")
                        atomic(path,row)
            return row
        if action!="start":raise ValueError("Unknown placement job")
        if job!="bp-"+digest({k:v for k,v in req.items() if k not in ("action","job_id")})[:24]:
            raise ValueError("作业编号与配置不符")
        Policy.parse(req["policy"])
        if req.get("family")!=FAMILY or not describe(req["case"])["ready"]:raise ValueError("布局检查点未就绪")
        if active_jobs():raise ValueError("SERVER_BUSY")
        path.parent.mkdir(parents=True)
        with job_lock(work/"launch.lock"), (work/"worker.log").open("ab") as log:
            proc=subprocess.Popen([sys.executable,"-B","-m","macro_agent.benchmark_placement","worker",job],cwd=ROOT,
                                  start_new_session=True,stdin=subprocess.DEVNULL,stdout=log,stderr=log)
            row=dict(request=req,job_id=job,pid=proc.pid,start_ticks=identity(proc.pid),started=time.time(),status="running")
            atomic(path,row)
        return row


if __name__=="__main__":
    if sys.argv[1:2]==["worker"]:
        worker(sys.argv[2])
    else:
        try: print(json.dumps(dict(ok=True,value=dispatch(json.load(sys.stdin)))))
        except Exception as exc: print(json.dumps(dict(ok=False,error=str(exc))))
