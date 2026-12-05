"""Persistent desktop dispatcher. Native engines run through remote_client only."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from contextlib import contextmanager

from . import remote_client as remote
from . import dispatch_tools
from .common import digest, read_json, write_json
from .dispatch_plans import CASE, RUNS, campaign_folder, catalog, freeze
from .workbench_metrics import FIELDS, PAPERS, FULL_SCOPE, SRAM_SCOPE, candidate_metrics, full_metrics, html_report

FINISHED = {"completed", "cancelled", "failed"}


def directory(identity):
    if not isinstance(identity, str) or not re.fullmatch(r"dispatch-[a-f0-9]{32}", identity):
        raise ValueError("无效的调度记录")
    folder = (RUNS / identity).resolve()
    if folder.parent != RUNS.resolve():
        raise ValueError("调度目录越界")
    return folder


@contextmanager
def lock(path, blocking=False):
    """OS releases this byte lock even if the local process exits unexpectedly."""
    with path.open("a+b") as handle:
        if not handle.seek(0, 2):
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        yield


def launch(folder):
    args = [sys.executable, "-X", "utf8", "-m", "macro_agent.workbench_dispatch", "worker", folder.name]
    with (folder / "dispatcher.log").open("ab") as log:
        subprocess.Popen(args, cwd=RUNS.parent, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                         close_fds=True, start_new_session=os.name != "nt",
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def create(body):
    if body.get("mode")=="layout":
        from .evolution_catalog import candidate_plan, catalog as layout_catalog, contract, select
        def resolve():
            data=layout_catalog()
            if not data["live"]:raise RuntimeError("服务器目录离线，请重连后启动")
            item, _, policy = select(data,body["case"],body["macro"],body["standard"])
            return candidate_plan(contract(item),item,policy)
        signature = digest({k:body.get(k) for k in ("mode","case","macro","standard")})
    else:
        def resolve():
            plan = freeze(body)
            if plan.get("family") == dispatch_tools.FAMILY:
                inventory = remote.stage_dispatch({"action":"inventory"})
                for tool in plan["engines"].values():
                    entry = inventory.get(tool, {})
                    if not entry.get("available"):
                        raise ValueError(tool + " · " + (entry.get("reason") or "服务器未登记此工具"))
            return plan
        signature = digest({k:body.get(k) for k in ("case","campaign","tools")})
    return create_planned(body["id"],signature,resolve)


def create_planned(identity, signature, resolve):
    folder = directory(identity)
    folder.mkdir(parents=True, exist_ok=True)
    with lock(folder / "submit.lock", blocking=True):
        target = folder / "dispatch.json"
        if target.is_file():
            state = read_json(target)
            if state["request_hash"] != signature:
                raise ValueError("此提交编号已经绑定另一份配置")
            return state
        plan = resolve()
        state = dict(id=folder.name, plan=plan, request_hash=signature, plan_hash=digest(plan),
                     created=time.time(), status="queued", stage=None, completed=[], jobs={}, error=None)
        remote.atomic(target, state)
        launch(folder)
        return state


def save(folder, s, **fields):
    s.update(fields, updated=time.time())
    remote.atomic(folder / "dispatch.json", s)


def cancelled(folder):
    return (folder / "cancel.request").is_file()


class Cancelled(Exception):
    pass


def control(identity, op):
    folder = directory(identity)
    s = read_json(folder / "dispatch.json")
    if s["status"] not in FINISHED:
        if op == "cancel":
            (folder / "cancel.request").touch()
        launch(folder)  # The per-run lock makes reconnection idempotent.
    return s


def retry_failed(identity):
    previous = read_json(directory(identity)/"dispatch.json")
    plan = previous["plan"]
    if (previous["status"] != "failed" or plan.get("family") != dispatch_tools.FAMILY
            or digest(plan) != previous["plan_hash"] or not previous["jobs"].get("flow")):
        raise ValueError("请选择一项有原生阶段回执的失败调度")
    signature = digest({"retry_of":identity,"plan_hash":previous["plan_hash"]})
    return create_planned("dispatch-"+signature[:32], signature,
                          lambda: {**plan,"retry_of":identity,"retry_from":previous["jobs"]["flow"]})


def record_job(folder, s, stage, job):
    jobs = dict(s["jobs"])
    jobs[stage] = job
    save(folder, s, stage=stage, jobs=jobs)


def run_full_backend(folder, s):
    tid = remote.bind(folder)["task_id"]
    case = s["plan"]["case"]
    def rpc(op, **kw):
        return remote.rpc(dict(task_id=tid, operation=op, **kw))
    view = rpc("observe")
    if not view:
        if cancelled(folder): raise Cancelled()
        try:
            rpc("start", case_id=case, goal="full_backend")
        except RuntimeError as exc:
            if any(reason in str(exc).lower() for reason in ("not admitted", "no intact complete-flow result", "not qualified")):
                raise ValueError(str(exc)) from exc
            raise
        view = rpc("observe")
    if (view["contract"]["case_id"], view["contract"]["goal"]) != (case, "full_backend"):
        raise ValueError("服务器合同与冻结配置不同")
    plan = s["plan"]
    if [p["stage"] for p in view["plan"]] != [p["id"] for p in plan["stages"]]:
        raise ValueError("服务器阶段清单与冻结配置不同")
    while True:
        done = [p["stage"] for p in view["plan"] if p["status"] == "validated"]
        stage = next((p["stage"] for p in view["plan"] if p["stage"] not in done), "finish")
        job = view.get("job") or {}
        if job.get("status") in ("queued", "running", "waiting"):
            key = s.get("stage") or stage
            record_job(folder, s, key, job["job_id"])
            if cancelled(folder):
                rpc("job_cancel", job_id=job["job_id"], reason="Human dispatcher cancelled")
            else:
                time.sleep(2)
            reply = rpc("job_status", job_id=job["job_id"])
            view = dict(reply["task"], job=reply["job"])
            continue
        if job.get("status") in ("lost","failed","cancelled"):
            if job["status"] == "cancelled": raise Cancelled()
            raise ValueError(job.get("error") or "服务器作业 " + job["status"])
        save(folder, s, completed=done, stage=stage)
        if view["status"] == "target_met": break
        if cancelled(folder):
            if "stop" in view["allowed_actions"]:
                rpc("act", action="stop", state_id=view["state_id"], action_id="human-stop", reason="Human dispatcher cancelled")
            raise Cancelled()
        if view["status"] != "running" or stage not in view["allowed_actions"]:
            raise ValueError("服务器工作流无法继续：" + str(view.get("phase")))
        tool = plan["tools"].get(stage, "ieda.finish")
        action = dict(action_id="human-" + stage, state_id=view["state_id"], reason="Human dispatch: " + tool)
        decision = view.get("main_decision", {})
        pending = decision.get("current_plan")
        if decision.get("decision_required") or pending:
            wanted = tool if stage in ("placement", "macro_placement") else "execute_next_stage"
            if not pending:
                evidence = rpc("decision_inspect", kind="summary")
                cards = rpc("decision_catalog")
                if not any(c["tool_id"] == wanted and c.get("eligible") and c.get("native_stage") == stage for c in cards["tools"]):
                    raise ValueError("工具当前未获服务器准入：" + wanted)
                pending = rpc("decision_plan", decision_state_id=cards["decision_state_id"],
                              tool_id=wanted, evidence_id=evidence["evidence_id"], action_id="plan-" + stage,
                              reason=action["reason"], expected_effect="Complete " + stage,
                              uncertainties="Quality depends on the measured stage receipt")
            if pending["tool_id"] != wanted or pending["tool_card"].get("native_stage") != stage:
                raise ValueError("服务器待执行计划与人工选择不同")
            reply = rpc("decision_execute", plan_id=pending["plan_id"], **action)
        else:
            reply = rpc("act", action=stage, **action)
        if reply.get("job"):
            record_job(folder, s, stage, reply["job"]["job_id"])
            view = dict(reply["task"], job=reply["job"])
        else:
            view = rpc("observe")
    remote.download(folder, tid)
    return full_report(folder, tid)


def full_report(folder, tid):
    m, a = (read_json(folder / f) for f in ("metrics.json", "acceptance.json"))
    layout_hash = a["final_def"]["sha256"]
    bundle = remote.fullflow_reports(tid, layout_hash)
    if bundle["task_id"] != tid or bundle["final_def_sha256"] != layout_hash:
        raise ValueError("原生报告与当前回执不匹配")
    remote.atomic(folder / "native-reports.json", bundle)
    values, clocks = full_metrics(m, a, bundle)
    drc = a["drc"]
    evidence = dict(server_task=tid, def_sha256=layout_hash, scope=a["scope"],
                    physical_quality_passed=a.get("physical_quality_passed"), checked_rules=drc.get("checked"),
                    unsupported_rules=drc.get("unsupported"), tns_by_clock=clocks,
                    native_report_sha256={k:v["sha256"] for k,v in bundle["reports"].items()},
                    files=["metrics.json","acceptance.json","native-reports.json","report.html"])
    return FULL_SCOPE, values, evidence


def wait_placement(folder, s, stage, req, post=False):
    action = "postroute_" if post else ""
    job = req["job_id"]
    record_job(folder, s, stage, job)
    # A retransmitted start binds exactly the same persistent job and payload.
    query=req
    while True:
        if cancelled(folder):return cancel_placement(job, action)
        try:
            row = remote.placement_trial(query)
        except RuntimeError as exc:
            if not any(flag in str(exc) for flag in ("SERVER_BUSY","TASK_BUSY")): raise
            if not s.get("waiting"):save(folder,s,waiting="等待服务器执行槽")
            time.sleep(5)
            continue
        if s.get("waiting"):save(folder,s,waiting=None)
        if row["status"] not in ("running", "queued"):break
        time.sleep(3)
        query=dict(action=action + "status", job_id=job)
    if row["status"] == "cancelled": raise Cancelled()
    if row["status"] != "completed": raise ValueError(row.get("error") or row["status"])
    return row


def cancel_placement(job, prefix):
    while True:
        try:
            remote.placement_trial(dict(action=prefix + "cancel", job_id=job))
            break
        except RuntimeError as exc:
            if "Unknown placement job" in str(exc):break
            if not any(flag in str(exc) for flag in ("SERVER_BUSY","TASK_BUSY")):raise
            time.sleep(3)
    raise Cancelled()


def run_sram(folder, s):
    from .placement_evaluation import WEIGHTS, placement_result
    from .placement_evidence import audit
    from .placement_policy import PROTOCOL, digest as placement_digest
    from .placement_congestion import routing_congestion
    plan = s["plan"]
    request = dict(protocol=PROTOCOL, case=CASE, policy=plan["policy"], experiment=folder.name, slot="configured")
    job = "pm-" + placement_digest(request)[:24]
    request.update(action="start", job_id=job)
    native_file = folder / "receipts/configured.json"
    if not native_file.exists():
        native = wait_placement(folder, s, "macro", request)
        if native["request"] != request or native["protocol_sha256"] != plan["placement_protocol"]:
            raise ValueError("布局回执的配置或测量协议不匹配")
        write_json(native_file, native)
    native = read_json(native_file)
    trial = dict(slot="configured", request=request, policy=plan["policy"], job_id=job, round=0,
                 operator="human", binary_sha256=native["binary_sha256"], def_sha256=native["result"]["files"]["result/iPL_result.def"])
    patch = folder / "patches/configured.patch"
    patch.parent.mkdir(exist_ok=True)
    patch.write_bytes(native["patch"].encode("utf8"))
    audited = audit(folder, trial, native)
    write_json(folder / "audits/configured.json", audited)
    save(folder, s, completed=["input","macro","standard","validate"], stage="routing")
    raw_path = folder / "postroute/configured.json"
    if not raw_path.exists():
        raw = wait_placement(folder, s, "routing", dict(action="postroute_start", job_id=job), post=True)
        write_json(raw_path, raw)
    raw = read_json(raw_path)
    state = dict(case=CASE, protocol=PROTOCOL, weights=WEIGHTS, protocol_sha256=plan["placement_protocol"],
                 postroute_protocol=plan["postroute_protocol"])
    item = placement_result(folder, state, trial, raw, plan["baseline"])
    item["congestion"] = routing_congestion(folder, [trial])["configured"]
    values = candidate_metrics(item)
    # These native downstream receipts do not record wall time.
    evidence = dict(placement_job=job, baseline_job=plan["baseline_job"], input_sources=native["original_sources"],
                    binary_sha256=item["binary_sha256"], def_sha256=item["def_sha256"], protocol_sha256=item["protocol_sha256"],
                    ranking_gates=item["gates"], weights=WEIGHTS, drc_types=values["drc_types"],
                    files=["receipts/configured.json","postroute/configured.json","audits/configured.json","routing-congestion.json"])
    return SRAM_SCOPE, values, evidence


def run_benchmark(folder,s):
    from .placement_policy import digest as policy_digest
    plan=s["plan"]
    req={k:plan[k] for k in ("case","family","policy","checkpoint")}
    req["identity"]=s["id"]
    job="bp-"+policy_digest(req)[:24]
    req.update(job_id=job,action="start")
    record_job(folder,s,"standard",job)
    query=req
    while True:
        cancel=cancelled(folder)
        try:
            row=remote.benchmark_placement(dict(action="cancel",job_id=job) if cancel else query)
        except RuntimeError as exc:
            if cancel and "Unknown placement job" in str(exc):raise Cancelled() from exc
            if "BUSY" not in str(exc):raise
            if not s.get("waiting"):save(folder,s,waiting="等待服务器执行槽")
            time.sleep(3)
            continue
        if s.get("waiting"):save(folder,s,waiting=None)
        if row["request"]!=req or row["job_id"]!=job:raise ValueError("服务器作业与候选不匹配")
        if row["status"]=="completed":break
        if row["status"]=="cancelled":raise Cancelled()
        if row["status"] in ("failed","lost"):raise ValueError(row.get("error",row["status"]))
        query=dict(action="status",job_id=job)
        time.sleep(3)
    r=row["result"]
    if r["checkpoint"]!=plan["checkpoint"]:raise ValueError("布局输入不一致")
    write_json(folder/"benchmark-receipt.json",row)
    return r["scope"],r["values"],dict(placement_job=job,**{k:r[k] for k in
        ("binary_sha256","def_sha256","summary_sha256","checkpoint","protocol_sha256","instances","macros","nets")},
        files=["benchmark-receipt.json"])


def run_stage_dispatch(folder, s):
    from .placement_policy import digest as policy_digest
    plan = s["plan"]
    request = dict(identity=s["id"], case=plan["case"], family=dispatch_tools.FAMILY, tools=plan["engines"], policy=plan["policy"])
    if "retry_from" in plan:
        request["retry_from"] = plan["retry_from"]
    job = "ds-" + policy_digest(request)[:24]
    request.update(action="start", job_id=job)
    query = request
    interruptions = 0
    while True:
        cancel = cancelled(folder)
        try:
            row = remote.stage_dispatch(dict(action="cancel",job_id=job) if cancel else query)
        except (RuntimeError, subprocess.TimeoutExpired) as exc:
            message = str(exc)
            if cancel and "Unknown dispatch job" in message:
                raise Cancelled() from exc
            if "BUSY" in message:
                interruptions = 0
                waiting, delay = "等待服务器执行槽", 8
            elif (isinstance(exc, subprocess.TimeoutExpired) or any(t in message.lower() for t in
                  ("connection closed", "connection reset", "timed out", "broken pipe", "服务器连接中断"))) and interruptions < 5:
                interruptions += 1
                waiting, delay = "正在重连同一服务器作业", min(30, 2**interruptions)
            else:
                raise
            if s.get("waiting") != waiting:
                save(folder, s, waiting=waiting)
            time.sleep(delay)
            continue
        interruptions = 0
        if row["request"] != request or row["job_id"] != job:
            raise ValueError("服务器回执与冻结的调度配置不同")
        receipts = row["receipts"]
        completed = [r["stage"] for r in receipts]
        if completed != list(dispatch_tools.STAGES)[:len(completed)]:
            raise ValueError("阶段回执的顺序与配置不同")
        prev = None
        for r in receipts:
            if r["tool"] != plan["engines"][r["stage"]] or (prev is not None and r["input_sha256"] != prev):
                raise ValueError("阶段工具或 DEF 交接校验失败")
            prev = r["output_sha256"]
        reused = [r["stage"] for r in receipts if "source_job" in r]
        save(folder, s, waiting=None, stage=row.get("stage"), jobs={"flow":job}, completed=completed, reused=reused)
        write_json(folder/"stage-receipts.json", row)
        if row["status"] == "completed":
            break
        if row["status"] == "cancelled":
            raise Cancelled()
        if row["status"] in ("lost","failed"):
            raise ValueError(row.get("error") or row["status"])
        query = dict(action="status", job_id=job)
        time.sleep(3)
    if completed != list(dispatch_tools.STAGES) or prev != row["final_def_sha256"]:
        raise ValueError("最终 DEF 没有绑定七份阶段回执")
    remote.fetch_dispatch_def(folder, job, prev)
    analysis = ("Innovus 布线后 RC 提取、TT 时序和无矢量功耗" if plan["engines"]["analysis"] == "innovus.analysis"
                else "iSTA 单元延时时序与 iPower 无矢量功耗，无提取 SPEF")
    scope = "双 SRAM · " + analysis + "。DRC 采用所选引擎的规则范围，跨引擎不计算历史协议的归一化分。"
    if "retry_of" in plan:
        scope += f" 本次复用了 {len(reused)} 个已核验阶段。流程耗时包含这些阶段的原始耗时。"
    evidence = dict(server_job=job, def_sha256=prev, tools=plan["engines"], files=["stage-receipts.json","final.def"])
    if reused:
        evidence["reused_stages"] = {r["stage"]:r["source_job"] for r in receipts if "source_job" in r}
    return scope, row["values"], evidence


def publish_report(folder, s, scope, values, evidence, reference=None):
    jobs = list(dict.fromkeys(s["jobs"].values()))
    title = s["plan"]["case"] + " · 人工调度测评"
    if reference is None:
        reference = s["plan"].get("baseline_values")
    result = dict(id=s["id"], scope=scope, values=values, evidence=evidence,
                  plan=s["plan"], plan_hash=s["plan_hash"], jobs=jobs, reference=reference)
    remote.atomic(folder / "dispatch-report.json", result)
    (folder / "dispatch-report.html").write_text(html_report(title, scope, values, s["plan"], jobs, evidence, reference), encoding="utf8")


def worker(folder):
    with lock(folder / "worker.lock"):
        s = read_json(folder / "dispatch.json")
        if s["status"] in FINISHED: return
        try:
            if digest(s["plan"]) != s["plan_hash"]: raise ValueError("冻结配置校验失败")
            save(folder, s, status="running", error=None)
            from .evolution_catalog import BENCH_FAMILY
            family = s["plan"].get("family")
            if family == dispatch_tools.FAMILY:
                runner = run_stage_dispatch
            elif family == BENCH_FAMILY:
                runner = run_benchmark
            else:
                runner = run_sram if s["plan"]["case"] == CASE else run_full_backend
            publish_report(folder, s, *runner(folder, s))
            save(folder, s, status="completed", stage=None, completed=[a["id"] for a in s["plan"]["stages"]])
        except Cancelled:
            save(folder, s, status="cancelled", error=None)
        except (RuntimeError, subprocess.SubprocessError, OSError) as exc:
            save(folder, s, status="paused", error=str(exc))
        except Exception as exc:
            save(folder, s, status="failed", error=str(exc))


def main():
    op = sys.argv[1]
    if op == "worker":
        try: worker(directory(sys.argv[2]))
        except (PermissionError, BlockingIOError): pass  # An active worker owns this run.
        return
    body = json.load(sys.stdin)
    if op.startswith("evolution-"):
        from .evolution_tasks import api
        result=api(op[10:],body)
    elif op == "catalog":
        from .evolution_catalog import catalog as layout_catalog
        profiles=catalog(body.get("campaign"))
        try:
            native = remote.stage_dispatch({"action":"inventory"})
            problem = "服务器未登记此工具"
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            native, problem = {}, "无法读取服务器七阶段执行器：" + str(exc)
        profiles[0]["native_online"] = bool(native)
        for stage in profiles[0]["stages"]:
            for tool in stage["tools"]:
                if tool["id"].startswith(("ieda.","innovus.")):
                    tool.update(native.get(tool["id"],dict(available=False,reason=problem)))
        present={p["case"]:p for p in profiles}
        for case in layout_catalog()["cases"]:
            if case["id"] not in present:
                p=dict(case=case["id"],name=str(case.get("pdk") or "")+" · "+case["id"],
                       stages=[],registered=False,scope="此案例尚无登记的网表至 GDS 流程")
                profiles.append(p)
            else:p=present[case["id"]]
            p["layout_ready"]=case["ready"]
        result=dict(profiles=profiles,fields=FIELDS,papers=PAPERS)
    elif op == "seed-source":
        from .evolution_catalog import seed_source
        result = seed_source(body["stage"],body.get("seed"))
    elif op in ("archive","reflections"):
        from .placement_evaluation import placement_report
        from .placement_history import lineage, round_reflections
        folder, state = campaign_folder(body["campaign"])
        if op == "archive":
            result = dict(report=placement_report(folder), history=lineage(folder,state,RUNS))
        else:
            result = round_reflections(folder,state,RUNS,int(body["round"]))
    elif op == "submit": result = create(body)
    elif op == "retry": result = retry_failed(body["id"])
    elif op in ("cancel", "resume"): result = control(body["id"], op)
    else: raise ValueError("无效操作")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
