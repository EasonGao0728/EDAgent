"""Read only the task-bound reports retained by the registered iEDA full-flow service."""
import hashlib
import json
import re
from pathlib import Path


def collect(folder, final_def_hash):
    folder = folder.resolve()
    state = json.loads((folder / "task.json").read_bytes())
    if (state["status"] != "target_met" or state["contract"]["goal"] != "full_backend"
            or state["final_def"]["sha256"] != final_def_hash):
        raise ValueError("Final layout does not match the accepted server task")
    out = {}
    top = state["contract"]["top"]
    if not re.fullmatch(r"[A-Za-z0-9_]+",top):
        raise ValueError("Unexpected registered top")
    for stage, name in (("routing","rt/violation_reporter/route_summary.json"),
                        ("timing",f"timing/{top}.rpt"),("routed_readback","report/routed_readback.rpt")):
        result = state["results"][stage]
        work = Path(result["receipt_ref"]).resolve().parent
        file = (work / "result" / name).resolve()
        if not file.is_relative_to(folder):
            raise ValueError("Report is outside accepted task")
        ref = next((v for v in result["artifact_refs"] if v["path"] == str(file)),None)
        if not ref or not file.is_file():
            continue
        hasher = hashlib.sha256()
        # The summaries are at the front of the STA report, even on large designs.
        with file.open("rb") as stream:
            head = stream.read(262144)
            hasher.update(head)
            for block in iter(lambda:stream.read(1048576), b""):
                hasher.update(block)
            if hasher.hexdigest() != ref["sha256"]:
                raise ValueError("Accepted native report changed: " + name)
            out[stage] = dict(file=name, sha256=ref["sha256"], text=head.decode("utf8",errors="replace"),
                              truncated=stream.tell()>len(head))
            if stage == "routing":
                stream.seek(0)
                route = json.load(stream).get("route", {})
                out[stage]["final_route"] = {k:route.get(k) for k in (
                    "total_wire_length","total_via_num","routed_net_num","total_net_num")}
    return dict(task_id=folder.name, final_def_sha256=final_def_hash, reports=out,
                route=state["results"]["routing"].get("routing_gate",{}))


if __name__ == "__main__":
    import sys
    tid, layout_hash = sys.argv[1:]
    if not re.fullmatch(r"remote-[a-f0-9]{24}",tid) or not re.fullmatch(r"[a-f0-9]{64}",layout_hash):
        raise ValueError("Invalid report identity")
    print(json.dumps(collect(Path.cwd()/"runs"/tid,layout_hash)))
