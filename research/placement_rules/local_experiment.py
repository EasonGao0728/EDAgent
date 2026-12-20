"""V0.2: distill local trial rankings and compare with a matched random search."""
import argparse
from itertools import product
from math import isfinite
from pathlib import Path
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from macro_agent.adapters.toy import load_case
from macro_agent.common import digest, read_json, write_json
from macro_agent.evaluator import evaluate
from macro_agent.placement_rules import ACTION_CLASSES, compile_operator, constant, ranked
from macro_agent.rule_distillation import GUARDED, check_splits, distill
from research.placement_rules.experiment import BUDGETS, SEEDS, require, run_matrix, sandbox_demo, verify_matrix
from research.placement_rules.layouts import local_development, local_holdout
from research.placement_rules.run_rule import FROZEN, load_rule

DEMOS = ("connected_groups", "blocked_channel")


def freeze(program):
    validation = program["validation"]
    if program["schema"] == "placement_rule_v3":
        gate = {k: v for k, v in validation.items() if k != "rows"}
    else:
        rows = validation["rows"]
        gate = dict(accepted=validation["accepted"], delta=validation["delta"], comparisons=len(rows),
                    illegal=[sum(row["failures"][i] for row in rows) for i in (0, 1)])
    return {**{k: v for k, v in program.items() if k not in ("training", "generation_seconds")},
            "validation": gate}


def develop():
    training, validation = local_development()
    initial = load_rule(FROZEN)

    def arm(rounds=None):
        start = perf_counter()
        program = distill(training, validation, initial, random_rounds=rounds)
        program["source_hash"] = compile_operator(program["selected"])[1]
        program["generation_seconds"] = perf_counter() - start
        return program

    feedback = arm()
    control = arm(len(feedback["rounds"]))
    require(feedback["generation_evaluations"] == control["generation_evaluations"], "unmatched cost")
    return feedback, control


def methods(feedback, control):
    return dict(centroid=constant("centroid"), pair=constant("pair"), fusion=constant("mean"),
                v01=feedback["initial"], guarded=GUARDED, blind=dict.fromkeys(ACTION_CLASSES, 2),
                interval=dict.fromkeys(ACTION_CLASSES, 4), random=control["selected"], selected=feedback["selected"])


def matrix():
    unseen = local_holdout()
    check_splits(*local_development(), unseen)
    return product(unseen, BUDGETS, SEEDS)


def generate(out, build=None, configurations=methods):
    feedback, control = (build or develop)()
    write_json(out / "program.json", feedback)
    write_json(out / "control.json", control)
    write_json(out / "rule.json", freeze(feedback))
    source, _ = compile_operator(feedback["selected"])
    (out / "operator.py").write_text(source["source"], encoding="utf-8", newline="\n")
    return configurations(feedback, control)


def reproducible(program):
    """Wall times are observations, not replayable selection inputs."""
    reports = program["training"]
    times = [program["generation_seconds"], *(r["elapsed_seconds"] for r in reports)]
    require(all(type(t) in (int, float) and isfinite(t) and t >= 0 for t in times), "invalid time")
    data = [{k: v for k, v in report.items() if k != "elapsed_seconds"} for report in reports]
    return digest(dict(program, generation_seconds=0, training=data))


def verify_development(out, build=None, configurations=methods):
    feedback = read_json(out / "program.json")
    control = read_json(out / "control.json")
    for saved, expected in zip((feedback, control), (build or develop)(), strict=True):
        require(reproducible(saved) == reproducible(expected), "incorrect trials, selection or development cost")
    require(digest(read_json(out / "rule.json")) == digest(freeze(feedback)), "frozen rule mismatch")
    rule = load_rule(out / "rule.json")
    source, _ = compile_operator(rule)
    require(source["source"] == (out / "operator.py").read_text(encoding="utf-8"), "operator mismatch")
    print("Random control", control["selected"], "evaluations", control["generation_evaluations"],
          "seconds", round(control["generation_seconds"], 3))
    return feedback, configurations(feedback, control)


def verify_delivery(out, program, name):
    """Replay both charged prefixes on the host without executing saved Python."""
    run = out / name
    case = load_case(ROOT / "cases/toy" / (name + ".json"))
    targets = [m["id"] for m in case["macros"] if not m["fixed"]]
    rid = "req_" + digest(dict(action_id="placement_score", state=digest(case)))[:24]
    directory = run / "algorithm" / rid
    package = read_json(directory / "tool-package.json")
    validation = read_json(directory / "validation-1.json")
    receipt = read_json(run / "replay.json")
    source, sha = compile_operator(program["selected"])
    require(read_json(directory / "snapshot.json") == case and read_json(directory / "code.json") == source
            and package["request_id"] == rid and package["target_ids"] == targets
            and package["cross_design_reuse_certified"] is False
            and package["tool_id"] == receipt["tool_id"]
            and package["source_hash"] == validation["source_hash"] == receipt["source_hash"] == sha,
            "delivery scope or source mismatch")
    actions, _ = ranked(case, targets, program["selected"], 7, 8)
    records = [evaluate(case, batch, targets)[1] for _, batch in actions]
    require(validation["sandbox"] == "windows_appcontainer" and validation["execution_ok"]
            and all(r["legal"] for r in records) and validation["records"] == records,
            "sandbox prefix mismatch")
    winner = min(records, key=lambda r: r["after"]["weighted_hpwl"])
    for record in records:
        record["accepted"] = record["state_id"] == winner["state_id"]
    require(winner["improved"] and receipt["accepted"] and receipt["parent_state_id"] == digest(case)
            and receipt["state_id"] == winner["state_id"] and receipt["evaluated"] == len(records)
            and receipt["evaluation_records"] == records and receipt["after"] == winner["after"]
            and receipt["before"] == winner["before"], "sandbox retest mismatch")
    print("Verified delivery and retest", name, len(records), "candidates each")


def run_study(description, build, configurations, groups):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--out", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify-only", action="store_true")
    mode.add_argument("--sandbox", action="store_true", help="also deliver and retest on Windows")
    args = parser.parse_args()
    out = args.out.resolve()
    if args.sandbox and not out.is_relative_to(ROOT / "runs"):
        parser.error("sandbox requires a fresh directory below project runs")
    if not args.verify_only:
        out.mkdir(parents=True, exist_ok=False)
        strategies = generate(out, build, configurations)
        run_matrix(out, strategies, groups())
    program, strategies = verify_development(out, build, configurations)
    verify_matrix(out, strategies, groups(), program, check_summary=args.verify_only)
    if args.sandbox:
        for name in DEMOS:
            require(sandbox_demo(out, read_json(out / "rule.json"), name), "sandbox validation failed")
    if any((out / name).exists() for name in DEMOS):
        for name in DEMOS:
            verify_delivery(out, program, name)


def main():
    run_study(__doc__, develop, methods, matrix)


if __name__ == "__main__":
    main()
