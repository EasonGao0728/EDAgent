"""Generate, freeze and test a placement rule. Local synthesis is the default."""
import argparse
import csv
import gzip
from io import StringIO
from itertools import product
import json
from pathlib import Path
from statistics import mean, median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from macro_agent import algorithm_agent as agent
from macro_agent.common import digest, loads, read_json, write_json
from macro_agent.dsh_host import initialize
from macro_agent.evaluator import evaluate
from macro_agent.geometry import hpwl, legality
from macro_agent.placement_rules import compile_operator, constant, ranked
from macro_agent.rule_agent import ModelProposer, stage_rule
from macro_agent.rule_evolution import evolve, trial
from research.algorithm_combiner.def_candidate import SAMPLE, preview
from research.placement_rules.layouts import development, holdout

SEEDS = (7, 19, 41)
BUDGETS = (1, 2, 4, 8)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def configurations(program):
    return dict(centroid=constant("centroid"), pair=constant("pair"), fusion=program["initial"],
                blind=dict(when="shared", use="pair", otherwise="mean"), selected=program["selected"])


def freeze(program):
    """Portable recipe. Neither code from disk nor full design snapshots are required."""
    fields = ("schema", "generator", "seed", "initial", "proposed", "selected", "selected_hash",
              "source_hash", "search", "generation_evaluations", "cross_design_certified")
    validation = program["validation"]
    return {**{k: program[k] for k in fields}, "version": "0.1",
            "validation": dict(accepted=validation["accepted"], delta=validation["delta"],
                               comparisons=len(validation["rows"]))}


def generate(out, model=None):
    start = perf_counter()
    training, validation = development()
    proposer = ModelProposer(out, model) if model else None
    first = proposer() if proposer else constant("mean")
    program = evolve(training, validation, initial=first, generate=proposer)
    program["generator"] = model or "offline_enumeration"
    operator, sha = compile_operator(program["selected"])
    program["source_hash"] = sha
    program["generation_seconds"] = perf_counter() - start
    program["generation_evaluations"] = (sum(t["evaluated"] for t in program["training"] + program["controls"])
                                         + sum(r["evaluated"] for r in program["validation"]["rows"]))
    (out / "operator.py").write_text(operator["source"], encoding="utf-8", newline="\n")
    write_json(out / "program.json", program)
    write_json(out / "rule.json", freeze(program))
    return program


def matrix():
    return product(holdout(), BUDGETS, SEEDS)


def experiment(out, program):
    run_matrix(out, configurations(program), matrix())


def run_matrix(out, methods, groups):
    with gzip.open(out / "reports.jsonl.gz", "wt", encoding="utf-8", compresslevel=2) as stream:
        for case, cap, seed in groups:
            for label, rule in methods.items():
                _, r = trial(case, rule, cap, seed)
                stream.write(json.dumps([label, r], separators=(",", ":"), allow_nan=False) + "\n")
    for name, rule in methods.items():
        preview(SAMPLE, out / ("def-" + name), budget=1, rule=rule)
    preview(SAMPLE, out / "def-original", budget=1)


def replay(case, rule, cap, seed, r):
    """Reconstruct the ranked prefix, then independently replay every charged host call."""
    targets = sorted(m["id"] for m in case["macros"] if not m["fixed"])
    require((r["case"], r["parent"], r["seed"], r["budget"], r["targets"], r["rule"], r["rule_hash"])
            == (case["case_id"], digest(case), seed, cap, targets, rule, digest(rule)), "wrong experiment")
    actions, generated = ranked(case, targets, rule, seed, cap)
    require(len(actions) == r["evaluated"] == len(r["records"]) and generated == r["generated"],
            "incorrect accounting")
    score, best = hpwl(case), case
    for (row, batch), item in zip(actions, r["records"]):
        require(row == item["features"] and batch == item["batch"], "incorrect proposal order")
        candidate, record = evaluate(case, batch, targets)
        require(item["legal"] == record["legal"], "incorrect legality")
        if record["legal"]:
            after = hpwl(candidate)
            require(item["after"] == after and item["state_id"] == digest(candidate), "measurement mismatch")
            if after < score and after < r["before"] - 1e-9:
                score, best = after, candidate
        else:
            require(record["error"] == item["error"], "incorrect rejection")
    require(not legality(best) and r["before"] == hpwl(case) and r["after"] == score
            and r["state_id"] == digest(best), "incorrect retained layout")
    require(r["gain"] == ((r["before"] - score) / r["before"] if r["before"] else 0), "incorrect gain")


def verify(out):
    program = read_json(out / "program.json")
    require(read_json(out / "rule.json") == freeze(program), "frozen rule mismatch")
    source, sha = compile_operator(program["selected"])
    require(sha == program["source_hash"] and source["source"] == (out / "operator.py").read_text(encoding="utf-8")
            and program["selected_hash"] == digest(program["selected"]), "invalid compiled artifact")
    training, validation = development()
    cases = training + validation + holdout()
    require(len(cases) == len({digest({k: v for k, v in c.items() if k not in ("case_id", "description")})
                              for c in cases}), "repeated geometry across splits")
    if program["generator"] == "offline_enumeration":
        expected = evolve(training, validation)
    else:
        calls = read_json(out / "generation.json")["calls"]
        require(1 <= len(calls) <= 2 and all(c["status"] == "generated" and c["rule_hash"] == digest(c["rule"])
                and c["model"] == program["generator"] for c in calls), "generation receipt mismatch")

        def recorded(initial, feedback):
            require(len(calls) == 2 and calls[1]["context"]["previous"] == initial
                    and calls[1]["context"]["feedback"] == feedback, "model feedback mismatch")
            return calls[1]["rule"]

        expected = evolve(training, validation, initial=calls[0]["rule"], generate=recorded)
    for group in ("training", "controls"):
        for a, b in zip(expected[group], program[group], strict=True):
            require({k: v for k, v in a.items() if k != "elapsed_seconds"} ==
                    {k: v for k, v in b.items() if k != "elapsed_seconds"}, "bad training evidence")
    for field in ("schema", "seed", "initial", "proposed", "search", "validation", "selected", "cross_design_certified"):
        require(program[field] == expected[field], "incorrect feedback or selection")
    require(program["generation_evaluations"] == sum(r["evaluated"] for r in
            expected["training"] + expected["controls"] + expected["validation"]["rows"]), "bad development cost")
    verify_matrix(out, configurations(program), matrix(), program)


def verify_matrix(out, methods, groups, program, *, check_summary=False):
    with TemporaryDirectory(dir=out) as tmp:
        for name, rule in {**methods, "original": None}.items():
            folder = out / ("def-" + name)
            fresh = Path(tmp) / name
            receipt = preview(SAMPLE, fresh, budget=1, rule=rule)
            require(receipt == read_json(folder / "report.json"), "DEF evidence mismatch")
            if receipt["readback"]:
                require((folder / "candidate.def").read_bytes() == (fresh / "candidate.def").read_bytes(),
                        "DEF readback mismatch")
    rows = []
    with gzip.open(out / "reports.jsonl.gz", "rt", encoding="utf-8") as stream:
        for case, cap, seed in groups:
            row = dict(case=case["case_id"], budget=cap, seed=seed, initial_hpwl=hpwl(case))
            for label, rule in methods.items():
                key, r = loads(stream.readline())
                require(key == label, "wrong method")
                replay(case, rule, cap, seed, r)
                row[label] = r["after"]
                row[label + "_used"] = r["evaluated"]
                row[label + "_illegal"] = sum(not a["legal"] for a in r["records"])
                row[label + "_ms"] = 1000 * r["elapsed_seconds"]
            rows.append(row)
        require(not stream.read().strip(), "unexpected trials")
    print("Selected", program["selected"], "validation", program["validation"]["accepted"])
    print("Generation evaluations", program["generation_evaluations"], "seconds", round(program["generation_seconds"], 3))
    summarize(out, methods, rows, check_summary)


def summarize(out, methods, rows, check_summary):
    with StringIO(newline="") as stream:
        fields = [k for k in rows[0] if not k.endswith("_ms")]
        writer = csv.DictWriter(stream, fields, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        summary = stream.getvalue()
    path = out / "summary.csv"
    if check_summary:
        require(path.read_text(encoding="utf-8") == summary, "summary mismatch")
    else:
        path.write_text(summary, encoding="utf-8", newline="\n")
    print("Verified", len(rows), "groups", sum(r[k + "_used"] for r in rows for k in methods), "host trials")
    print("Mean gain % by cap and overall, median ms, illegal, selected W/T/L")
    budgets = sorted({row["budget"] for row in rows})
    for k in methods:
        gain = [mean(100 * (1 - r[k] / r["initial_hpwl"]) if r["initial_hpwl"] else 0
                     for r in rows if b in (None, r["budget"]))
                for b in (*budgets, None)]
        diff = [r[k] - r["selected"] for r in rows]
        print(k, *[round(x, 4) for x in gain], round(median(r[k + "_ms"] for r in rows), 3),
              sum(r[k + "_illegal"] for r in rows), sum(v > 0 for v in diff), diff.count(0), sum(v < 0 for v in diff))


def sandbox_demo(out, program, name):
    run = out / name
    state = initialize(run, ROOT / "cases/toy" / (name + ".json"))
    case = state["case"]
    targets = [m["id"] for m in case["macros"] if not m["fixed"]]
    action = dict(metric="weighted_macro_center_hpwl", reason="Validate frozen placement scoring rule",
                  target_ids=targets)
    rid = agent.create_request(run, state, action, "placement_score")["request_id"]
    stage_rule(run, rid, program)
    result = agent.advance(run, rid, "validate")
    if result["status"] != "delivered":
        print(name, "retained baseline", result["status"])
        return False
    receipt = agent.run_tool(run, state, result["delivery"]["tool_id"])
    expected, r = trial(case, program["selected"])
    require(digest(expected) == digest(state["case"]) and state["counts"]["evaluations"] == r["evaluated"],
            "sandbox and local scoring disagree")
    write_json(run / "replay.json", receipt)
    print(name, result["feedback"]["sandbox"], r["before"], "->", r["after"])
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", help="optional account-approved ChatGPT model, at most two calls")
    parser.add_argument("--sandbox", action="store_true", help="also run the Windows Algorithm Agent delivery")
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    out = args.out.resolve()
    if args.verify_only:
        if args.sandbox or args.model:
            parser.error("verification does not generate or deliver")
        verify(out)
        return
    if args.sandbox and not out.is_relative_to(ROOT / "runs"):
        parser.error("sandbox requires a fresh directory below project runs")
    out.mkdir(parents=True, exist_ok=False)
    program = generate(out, args.model)
    experiment(out, program)
    verify(out)
    if args.sandbox:
        for name in ("connected_groups", "blocked_channel"):
            require(sandbox_demo(out, program, name), "sandbox validation failed")


if __name__ == "__main__":
    main()
