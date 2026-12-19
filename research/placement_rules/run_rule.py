"""Replay a frozen placement rule without contacting a model or executing supplied Python."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from macro_agent.adapters.toy import load_case
from macro_agent.common import digest, read_json, write_json
from macro_agent.placement_rules import compile_operator, validate_rule
from macro_agent.rule_evolution import trial
from research.algorithm_combiner.def_candidate import preview

FROZEN = Path(__file__).with_name("rule-v0.1.json")


def load_rule(path):
    program = read_json(path)
    rule = validate_rule(program["selected"])
    if (program["schema"] != "placement_rule_v1" or program["version"] != "0.1"
            or program["selected_hash"] != digest(rule) or program["source_hash"] != compile_operator(rule)[1]
            or rule != (program["proposed"] if program["validation"]["accepted"] else program["initial"])):
        raise ValueError("incompatible rule or operator revision")
    return rule


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rule", type=Path, default=FROZEN)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--budget", type=int, default=8, choices=range(9))
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--case", type=Path, help="teaching adapter JSON")
    group.add_argument("--def-folder", type=Path, help="offline V0.5 LEF/DEF subset")
    args = parser.parse_args()
    rule = load_rule(args.rule)
    if args.case:
        best, report = trial(load_case(args.case), rule, args.budget)
        args.out.mkdir(parents=True, exist_ok=False)
        if report["state_id"] != report["parent"]:
            write_json(args.out / "candidate.json", best)
        write_json(args.out / "report.json", report)
        keys = ("case", "before", "after", "evaluated", "rule_hash")
    else:
        report = preview(args.def_folder, args.out, args.budget, rule=rule)
        keys = ("design", "before_dbu", "after_dbu", "evaluated", "readback", "rule_hash")
    print(json.dumps({k: report[k] for k in keys}))


if __name__ == "__main__":
    main()
