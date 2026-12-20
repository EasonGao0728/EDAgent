"""Replay retained V0.2 actions without importing the combiner or its ranking code."""
import csv
from itertools import product
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from macro_agent.adapters.toy import load_case
from macro_agent.common import digest, read_json
from macro_agent.dsh_host import candidates
from macro_agent.evaluator import evaluate
from macro_agent.geometry import metrics

RUNS = ROOT / "runs/algorithm_combiner/relay"
CASES = ("connected_groups", "blocked_channel", "connected_groups_variant")
PAIR = ("neighbor_v1", "swap_v1")


def check_trial(parent, name, trial):
    if (not 0 <= trial["improving"] <= trial["legal"] <= trial["evaluated"] <= trial["generated"]
            or sum(trial["errors"].values()) != trial["evaluated"] - trial["legal"]):
        raise ValueError("inconsistent trial counts")
    moves = trial["best_moves"]
    if not moves:
        if (trial["improving"] or trial["best_state_id"] is not None
                or trial["after_weighted_hpwl"] != metrics(parent)["weighted_hpwl"]):
            raise ValueError("invalid retained baseline")
        return parent
    if not any(b["moves"] == moves for b in candidates(parent, name, sys.maxsize)):
        raise ValueError("moves outside the specified strategy on this parent")
    targets = [m["id"] for m in parent["macros"] if not m["fixed"]]
    selected, receipt = evaluate(parent, {"moves": moves}, targets)
    if (not trial["improving"] or not receipt["improved"] or receipt["state_id"] != trial["best_state_id"]
            or receipt["after"]["weighted_hpwl"] != trial["after_weighted_hpwl"]):
        raise ValueError("failed host replay")
    return selected


def replay(case, report):
    if report["parent_state_id"] != digest(case) or report["before"] != metrics(case):
        raise ValueError("wrong initial layout")
    selected, used = case, 0
    if report.get("mode") == "relay":
        path = []
        sequence = report["algorithms"]
        previous = (0, -1)
        for stage in report["stages"]:
            name = stage["algorithm"]
            position = (stage["round"], sequence.index(name))
            if position <= previous or not 1 <= stage["round"] <= report["rounds"]:
                raise ValueError("out-of-order relay stage")
            previous = position
            if (stage["parent_state_id"] != digest(selected)
                    or stage["before_weighted_hpwl"] != metrics(selected)["weighted_hpwl"]):
                raise ValueError("broken parent chain")
            used += stage["evaluated"]
            if (not 0 < stage["evaluated"] <= stage["allocated_budget"]
                    or stage["remaining_budget"] != report["total_budget"] - used):
                raise ValueError("incorrect stage budget")
            selected = check_trial(selected, name, stage)
            if stage["state_id"] != digest(selected) or stage["accepted"] != bool(stage["best_moves"]):
                raise ValueError("wrong stage result")
            if stage["accepted"]:
                path.append(name)
        if report["accepted_path"] != path:
            raise ValueError("wrong accepted path")
    else:
        best = winner = None
        for name in report["algorithms"]:
            trial = report["trials"][name]
            candidate = check_trial(case, name, trial)
            used += trial["evaluated"]
            key = (trial["after_weighted_hpwl"], len(trial["best_moves"]), name)
            if candidate is not case and (best is None or key < best):
                best, winner, selected = key, name, candidate
        if winner != report["winner"]:
            raise ValueError("incorrect independent selection")
    if (used > report["total_budget"] or used != report["evaluated"]
            or report["unused_budget"] != report["total_budget"] - used):
        raise ValueError("incorrect total budget")
    if report["after"] != metrics(selected) or report["state_id"] != digest(selected):
        raise ValueError("incorrect final layout")


def verify():
    cases = {name: load_case(ROOT / "cases/toy" / f"{name}.json") for name in CASES}
    rows, stages, accepted = [], 0, 0
    for order, rounds in product(("guided", "host"), (1, 2)):
        names = {
            (PAIR[:1], 0): "move", (PAIR[1:], 0): "swap", (PAIR, 0): "independent",
            (PAIR, rounds): "move_swap", (PAIR[::-1], rounds): "swap_move",
            (PAIR[:1], 2 * rounds): "move_only", (PAIR[1:], 2 * rounds): "swap_only",
        }
        groups = {(name, b): {} for name, b in product(CASES, range(1, 41))}
        for report in read_json(RUNS / f"{order}-{rounds}.json")["runs"]:
            name, budget = report["case_id"], report["total_budget"]
            group = groups[name, budget]
            label = names[tuple(report["algorithms"]), report.get("rounds", 0)]
            expected = "0.2" if report.get("mode") == "relay" else "0.1"
            if (report["order"] != order or report["seed"] != 7 or report["version"] != expected
                    or label in group or bool(report.get("rounds")) != (expected == "0.2")):
                raise ValueError("duplicate or mismatched configuration")
            replay(cases[name], report)
            stages += len(report.get("stages", []))
            accepted += len(report.get("accepted_path", []))
            group[label] = report
        for (name, budget), group in groups.items():
            if set(group) != set(names.values()):
                raise ValueError(f"incomplete group: {name}, {budget}")
            row = dict(case=name, order=order, rounds=rounds, budget=budget,
                       baseline=metrics(cases[name])["weighted_hpwl"])
            for label in names.values():
                row[label] = group[label]["after"]["weighted_hpwl"]
                row[label + "_used"] = group[label]["evaluated"]
            rows.append(row)
    with (RUNS / "summary.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"Verified {len(rows)} groups of 7 runs, {stages} relay stages, {accepted} accepted moves")


if __name__ == "__main__":
    verify()
