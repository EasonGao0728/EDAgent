"""Persistent, single-slot server jobs for a human-selected sequence of native engines."""
import json
import os
from pathlib import Path
import re
import signal
import shutil
import subprocess
import sys
import time

from .benchmark_placement import job_lock
from .dispatch_tools import FAMILY, STAGES, check_selection
from .placement_policy import digest
from .placement_trial import ROOT, TERMINAL, atomic, sha


def paths(job):
    if not isinstance(job, str) or not re.fullmatch(r"ds-[0-9a-f]{24}", job):
        raise ValueError("无效的七阶段调度作业编号")
    work = ROOT/"runs"/("stage-"+job)
    return work, work/"jobs"/(job+".json")


def update(work, path, **changes):
    with job_lock(work/"state.lock"):
        row = json.loads(path.read_bytes())
        if row["status"] not in TERMINAL:
            atomic(path, {**row, **changes})


def accepted_prefix(work, req):
    """Copy the audited outputs of a failed identical plan into a new, isolated attempt."""
    from .stage_dispatch_native import collect_metrics
    parent, state_file = paths(req["retry_from"])
    previous = json.loads(state_file.read_bytes())
    if previous["status"] != "failed" or any(previous["request"][k] != req[k] for k in ("case","family","tools","policy")):
        raise ValueError("只能从同一配置的失败作业恢复")
    rows = previous["receipts"]
    if [r["stage"] for r in rows] != list(STAGES)[:len(rows)]:
        raise ValueError("来源阶段回执不连续")
    def copy_checked(path, expected):
        origin, destination = parent/path, work/path
        if path.is_absolute() or ".." in path.parts or sha(origin) != expected:
            raise ValueError("恢复来源文件与阶段回执不符：" + str(path))
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(origin, destination)
        if sha(destination) != expected:
            raise ValueError("恢复文件校验失败：" + str(path))
    source = work/"input.def"
    receipts, values = [], dict(previous["values"])
    for row in rows:
        stage = row["stage"]
        if row["tool"] != req["tools"][stage] or sha(source) != row["input_sha256"]:
            raise ValueError("恢复来源的已选工具或输入 DEF 不符")
        for name, expected in {"console.log":row["log_sha256"], **row["reports"]}.items():
            copy_checked(Path(stage)/name, expected)
        if stage in ("macro","standard","routing"):
            output = Path("routing/native.def") if stage == "routing" else Path(stage+".def")
            copy_checked(output, row["output_sha256"])
            source = work/output
        elif sha(source) != row["output_sha256"]:
            raise ValueError("只读阶段改变了 DEF")
        if stage in ("routing","drc","analysis"):
            collect_metrics(stage,row["tool"].split(".")[0],work/stage,values)
        receipts.append({**row, "source_job": row.get("source_job", previous["job_id"])})
    return source, values, receipts


def worker(job):
    import resource
    from . import stage_dispatch_native as native
    work, path = paths(job)
    with job_lock(work/"launch.lock"):
        row = json.loads(path.read_bytes())
    try:
        os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:2])
        resource.setrlimit(resource.RLIMIT_AS, (8 << 30, 8 << 30))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        req = row["request"]
        tools = req["tools"]
        policy = check_selection(req["case"], tools, req["policy"])
        from .portable_ieda import BINARY_SHA256
        if any(x.startswith("ieda.") for x in tools.values()) and sha(native.RUNTIME/"iEDA") != BINARY_SHA256:
            raise ValueError("iEDA 可执行文件与登记版本不同")
        native.prepare(work, policy)
        source, values, receipts = work/"input.def", {}, []
        if "retry_from" in req:
            source, values, receipts = accepted_prefix(work, req)
            update(work, path, receipts=receipts, values=values)
        for stage in list(STAGES)[len(receipts):]:
            update(work, path, stage=stage)
            source, receipt = native.run_stage(work, stage, tools[stage].split(".")[0], source, policy, values)
            receipts.append(receipt)
            update(work, path, receipts=receipts, values=values)
        values["flow_s"] = round(time.time()-row["started"] + sum(r["seconds"] for r in receipts if "source_job" in r), 3)
        update(work, path, status="completed", finished=time.time(), values=values, final_def_sha256=sha(source))
    except Exception as exc:
        import traceback
        traceback.print_exc()
        update(work, path, status="failed", error=str(exc), finished=time.time())
    finally:
        (work/"build/iEDA").unlink(missing_ok=True)


def existing_job(work, path, req):
    from .remote_native import identity
    with job_lock(work/"state.lock"):
        row = json.loads(path.read_bytes())
        if req["action"] == "start" and row["request"] != req:
            raise ValueError("调度编号已绑定另一份配置")
        if row["status"] not in TERMINAL:
            alive = identity(row["pid"]) == row["start_ticks"]
            if not alive or req["action"] == "cancel":
                if alive:
                    os.killpg(row["pid"], signal.SIGTERM)
                row.update(status="cancelled" if alive else "lost", finished=time.time())
                atomic(path, row)
    if row["status"] == "completed":
        from .stage_dispatch_native import verified_measurements
        row["values"] = verified_measurements(work, row)
    return row


def dispatch(req):
    from .remote_native import identity
    from .remote_platform import locked
    from .stage_dispatch_native import inventory
    from .swerv_screening import active_jobs
    profile = json.loads((ROOT/"environments/remote-server.json").read_bytes())
    if profile.get("enabled") is not True or not os.getuid() or os.getuid() != profile["server_uid"]:
        raise ValueError("服务器账户不匹配")
    action = req["action"]
    if action == "inventory":
        return inventory()
    if action not in ("start","status","cancel"):
        raise ValueError("未知调度操作")
    job = req["job_id"]
    work, path = paths(job)
    if path.exists():
        return existing_job(work, path, req)
    if action != "start":
        raise ValueError("Unknown dispatch job")
    with locked(ROOT/"scheduler"):
        if path.exists():
            return existing_job(work, path, req)
        payload = {k:req[k] for k in ("identity","case","family","tools","policy")}
        if "retry_from" in req:
            paths(req["retry_from"])
            payload["retry_from"] = req["retry_from"]
        if (not re.fullmatch(r"dispatch-[a-f0-9]{32}", payload["identity"]) or payload["family"] != FAMILY
                or job != "ds-" + digest(payload)[:24]):
            raise ValueError("作业编号与配置不符")
        check_selection(req["case"], req["tools"], req["policy"])
        tools = inventory()
        for tool in req["tools"].values():
            if not tools[tool]["available"]:
                raise ValueError(tool + " · " + tools[tool]["reason"])
        if active_jobs():
            raise ValueError("SERVER_BUSY")
        path.parent.mkdir(parents=True, exist_ok=True)
        with job_lock(work/"launch.lock"), (work/"worker.log").open("ab") as log:
            proc = subprocess.Popen([sys.executable, "-B", "-m", "macro_agent.stage_dispatch_worker", "worker", job],
                                    cwd=ROOT, start_new_session=True, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
            row = dict(request=req, job_id=job, pid=proc.pid, start_ticks=identity(proc.pid), started=time.time(),
                       status="running", stage=None, receipts=[], values={})
            atomic(path, row)
        return row


if __name__ == "__main__":
    if sys.argv[1:2] == ["worker"]:
        worker(sys.argv[2])
    else:
        try:
            print(json.dumps(dict(ok=True, value=dispatch(json.load(sys.stdin)))))
        except Exception as exc:
            print(json.dumps(dict(ok=False, error=str(exc))))
