"""V0.4: compare single-parent ranking and iterative refinement at identical total budgets."""
import argparse
import gzip
import inspect
from itertools import product
from math import isfinite
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from macro_agent.adapters.toy import load_case
from macro_agent.common import canonical, digest, loads, read_json, write_json
from macro_agent.geometry import hpwl
from macro_agent.placement_rules import compile_operator
from macro_agent.rule_calibration import INTERVAL
from macro_agent.rule_distillation import check_splits
from macro_agent.rule_evolution import trial
from macro_agent.rule_refinement import refine, walk
from research.algorithm_combiner.def_candidate import SAMPLE, preview
from research.placement_rules.experiment import BUDGETS, SEEDS, replay, require, summarize
from research.placement_rules.layouts import (development, holdout, iterative_holdout, local_development,
                                             local_holdout, shared_development, shared_holdout)
from research.placement_rules.local_experiment import DEMOS
from research.placement_rules.run_rule import LOCAL, SHARED, load_rule
from research.placement_rules.verify_refinement import replay_path


def methods():
    rule = load_rule(SHARED)
    return dict(frozen=(rule, None), v02=(load_rule(LOCAL), 1), interval=(INTERVAL, 1),
                batch2=(rule, 2), selected=(rule, 1))


def manifest(cases, strategies):
    settings = {label: dict(rule=rule, source_hash=compile_operator(rule)[1], width=width,
                            mode="iterative" if width else "frozen")
                for label, (rule, width) in strategies.items()}
    return dict(version="0.4", driver_hash=digest([inspect.getsource(f) for f in (walk, refine)]),
                budgets=list(BUDGETS), seeds=list(SEEDS), methods=settings,
                parents={c["case_id"]: digest(c) for c in cases}, model_calls=0,
                native_execution=False, cross_design_certified=False)


def generate(out, cases, strategies):
    write_json(out / "manifest.json", manifest(cases, strategies))
    with gzip.open(out / "reports.jsonl.gz", "wt", encoding="utf-8", compresslevel=2) as stream:
        for case, budget, seed in product(cases, BUDGETS, SEEDS):
            for label, (rule, width) in strategies.items():
                if width is None:
                    _, report = trial(case, rule, budget, seed)
                else:
                    _, report = refine(case, rule, budget, seed, width=width)
                stream.write(canonical([label, report]) + "\n")
    for label in ("frozen", "selected"):
        preview(SAMPLE, out / ("def-" + label), budget=8, rule=strategies[label][0], iterative=label == "selected")
    for name in DEMOS:
        case = load_case(ROOT / "cases/toy" / (name + ".json"))
        best, report = refine(case, strategies["selected"][0])
        write_json(out / name / "report.json", report)
        if report["accepted"]:
            write_json(out / name / "candidate.json", best)


def verify_matrix(out, cases, strategies, *, check_summary):
    require(read_json(out / "manifest.json") == manifest(cases, strategies), "changed inputs or policy")
    rows = []
    with gzip.open(out / "reports.jsonl.gz", "rt", encoding="utf-8") as stream:
        for case, budget, seed in product(cases, BUDGETS, SEEDS):
            row = dict(case=case["case_id"], budget=budget, seed=seed, initial_hpwl=hpwl(case))
            for label, (rule, width) in strategies.items():
                key, r = loads(stream.readline())
                require(key == label, "wrong method")
                if width is None:
                    replay(case, rule, budget, seed, r)
                    records = r["records"]
                    accepted = int(r["state_id"] != r["parent"])
                else:
                    replay_path(case, rule, budget, seed, width, r)
                    records = [a for s in r["stages"] for a in s["records"]]
                    accepted = r["accepted"]
                row[label] = r["after"]
                row[label + "_used"] = r["evaluated"]
                row[label + "_illegal"] = sum(not a["legal"] for a in records)
                row[label + "_accepted"] = accepted
                row[label + "_generated"] = r["generated"]
                row[label + "_ms"] = 1000 * r["elapsed_seconds"]
            rows.append(row)
        require(not stream.read().strip(), "unexpected trials")
    summarize(out, strategies, rows, check_summary)


def verify_examples(out, rule, sandbox=None):
    with TemporaryDirectory(dir=out) as temp:
        for label in ("frozen", "selected"):
            fresh, saved = Path(temp) / label, out / ("def-" + label)
            r = preview(SAMPLE, fresh, budget=8, rule=rule, iterative=label == "selected")
            require(digest(r) == digest(read_json(saved / "report.json")), "changed DEF trace")
            require(r["readback"] and (fresh / "candidate.def").read_bytes() ==
                    (saved / "candidate.def").read_bytes(), "changed DEF output")
            print("DEF", label, r["before_dbu"], "->", r["after_dbu"], "DBU")

    operator, sha = compile_operator(rule)
    checks, times = [], []
    path = out / "sandbox.json"

    def check_queue(parent, targets, remaining, expected):
        budget = dict(target_macro_ids=targets, max_candidates=remaining)
        entry = dict(parent=digest(parent), source_hash=sha, seed=7, budget=budget, candidates=expected)
        if sandbox is not None:
            result = sandbox.run(dict(case=parent, source=operator["source"], seed=7, budget=budget))
            require(result.get("ok") and result.get("sandbox") == "windows_appcontainer"
                    and result.get("capability_count") == 0 and digest(result.get("candidates")) == digest(expected),
                    "sandbox ranking failed: " + str(result.get("error")))
            entry["candidates"] = result["candidates"]
            times.append(result["elapsed_seconds"])
        checks.append(entry)

    for name in DEMOS:
        case = load_case(ROOT / "cases/toy" / (name + ".json"))
        report = read_json(out / name / "report.json")
        best = replay_path(case, rule, 8, 7, 1, report, check_queue=check_queue)
        require(digest(best) == digest(read_json(out / name / "candidate.json")), "changed toy output")
        print(name, report["before"], "->", report["after"], "accepted", report["accepted"])
    if sandbox is not None:
        write_json(path, dict(sandbox="windows_appcontainer", capability_count=0, checks=checks, seconds=times))
    if path.exists():
        receipt = read_json(path)
        durations = receipt.pop("seconds")
        require(len(durations) == len(checks) and all(isfinite(t) and t >= 0 for t in durations)
                and digest(receipt) == digest(dict(sandbox="windows_appcontainer", capability_count=0, checks=checks)),
                "sandbox replay mismatch")
        print("Verified", len(checks), "AppContainer rankings")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify-only", action="store_true")
    mode.add_argument("--sandbox", action="store_true", help="also check each demo ranking in Windows AppContainer")
    args = parser.parse_args()
    out = args.out.resolve()
    if args.sandbox and not out.is_relative_to(ROOT / "runs"):
        parser.error("sandbox requires a fresh directory below project runs")
    cases, strategies = iterative_holdout(), methods()
    check_splits(*shared_development(), development()[1], holdout(), local_development()[1],
                 local_holdout(), shared_holdout(), cases)
    if not args.verify_only:
        out.mkdir(parents=True, exist_ok=False)
        generate(out, cases, strategies)
    verify_matrix(out, cases, strategies, check_summary=args.verify_only)
    sandbox = None
    if args.sandbox:
        from macro_agent.windows_sandbox import WindowsSandbox
        sandbox = WindowsSandbox(ROOT, timeout=10)
    verify_examples(out, strategies["selected"][0], sandbox)


if __name__ == "__main__":
    main()
