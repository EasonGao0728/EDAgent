"""Replay a frozen placement rule without contacting a model or executing supplied Python."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from macro_agent.adapters.toy import load_case
from macro_agent.common import read_json, write_json
from macro_agent.placement_rules import compile_operator
from macro_agent.rule_agent import selected_rule
from macro_agent.rule_evolution import trial
from macro_agent.rule_refinement import refine
from research.algorithm_combiner.def_candidate import preview

FROZEN = Path(__file__).with_name("rule-v0.1.json")
LOCAL = Path(__file__).with_name("rule-v0.2.json")
SHARED = Path(__file__).with_name("rule-v0.3.json")


def load_rule(path):
    program = read_json(path)
    rule = selected_rule(program)
    if "version" not in program or program.get("source_hash") != compile_operator(rule)[1]:
        raise ValueError("incompatible rule or operator revision")
    return rule


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rule", type=Path, default=SHARED, help="frozen V0.1 to V0.3 recipe (default V0.3)")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--budget", type=int, default=8, choices=range(9))
    parser.add_argument("--mode", choices=("frozen", "iterative"), default="frozen",
                        help="V0.4 iterative mode reranks after each accepted move under one total budget")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--case", type=Path, help="teaching adapter JSON")
    group.add_argument("--def-folder", type=Path, help="offline V0.5 LEF/DEF subset")
    args = parser.parse_args()
    rule = load_rule(args.rule)
    iterative = args.mode == "iterative"
    if args.case:
        runner = refine if iterative else trial
        best, report = runner(load_case(args.case), rule, args.budget)
        args.out.mkdir(parents=True, exist_ok=False)
        if report["state_id"] != report["parent"]:
            write_json(args.out / "candidate.json", best)
        write_json(args.out / "report.json", report)
        keys = ("case", "before", "after", "evaluated", "rule_hash")
    else:
        report = preview(args.def_folder, args.out, args.budget, rule=rule, iterative=iterative)
        keys = ("design", "before_dbu", "after_dbu", "evaluated", "readback", "rule_hash")
    summary = {k: report[k] for k in keys}
    if iterative:
        trace = report.get("trace", report)
        summary.update(mode=trace["mode"], accepted=trace["accepted"], unused=trace["unused"])
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
