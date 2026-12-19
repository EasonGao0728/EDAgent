"""Check the V0.1 sweep against the frozen cases, independent of the scheduler."""
from itertools import product
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from macro_agent.adapters.toy import load_case
from macro_agent.common import digest, read_json
from macro_agent.dsh_host import candidates
from macro_agent.evaluator import evaluate
from macro_agent.geometry import metrics

CASES = ("connected_groups", "blocked_channel", "connected_groups_variant")
BUDGETS = range(1, 41)
PAIR = ("neighbor_v1", "swap_v1")
GROUPS = (PAIR[:1], PAIR[1:], PAIR)


def verify(reports):
    cases = {name: load_case(ROOT / "cases/toy" / f"{name}.json") for name in CASES}
    catalogs = {(name, algorithm): {digest(batch["moves"]) for batch in candidates(case, algorithm, sys.maxsize)}
                for name, case in cases.items() for algorithm in PAIR}
    expected = set(product(CASES, BUDGETS, GROUPS, ("host", "guided")))
    scores = {}
    replays = 0
    for report in reports:
        name, budget = report["case_id"], report["total_budget"]
        group = tuple(report["algorithms"])
        key = (name, budget, group, report["order"])
        if key not in expected or report["seed"] != 7 or report["version"] != "0.1":
            raise ValueError(f"duplicate or unexpected run {key}")
        expected.remove(key)
        case = cases[name]
        targets = [m["id"] for m in case["macros"] if not m["fixed"]]
        if report["parent_state_id"] != digest(case) or report["before"] != metrics(case):
            raise ValueError(f"changed baseline {key}")
        trials = report["trials"]
        used = sum(t["evaluated"] for t in trials.values())
        capacity = sum(len(catalogs[name, algorithm]) for algorithm in group)
        if (set(trials) != set(group) or used != report["evaluated"] or used != min(budget, capacity)
                or report["unused_budget"] != budget - used):
            raise ValueError(f"inconsistent budget {key}")
        selected, winner, best = case, None, None
        for algorithm, trial in trials.items():
            catalog = catalogs[name, algorithm]
            if not (0 <= trial["improving"] <= trial["legal"] <= trial["evaluated"]
                    <= trial["generated"] <= len(catalog)):
                raise ValueError(f"inconsistent counts {key}")
            moves = trial["best_moves"]
            if not moves:
                if trial["improving"] or trial["after_weighted_hpwl"] != metrics(case)["weighted_hpwl"]:
                    raise ValueError(f"missing moves {key}")
                continue
            candidate, record = evaluate(case, {"moves": moves}, targets)
            if (not trial["improving"] or digest(moves) not in catalog
                    or not record["improved"] or record["state_id"] != trial["best_state_id"]
                    or record["after"]["weighted_hpwl"] != trial["after_weighted_hpwl"]):
                raise ValueError(f"failed replay {key} {algorithm}")
            replays += 1
            rank = (record["after"]["weighted_hpwl"], len(moves), algorithm)
            if best is None or rank < best:
                selected, winner, best = candidate, algorithm, rank
        if (report["winner"] != winner or report["state_id"] != digest(selected)
                or report["after"] != metrics(selected)):
            raise ValueError(f"incorrect selection {key}")
        scores[key] = report["after"]["weighted_hpwl"]
    if expected:
        raise ValueError(f"missing {len(expected)} runs")
    print(f"Verified {len(scores)} runs and replayed {replays} improving proposals")
    for name in CASES:
        host = [scores[name, b, PAIR, "host"] for b in BUDGETS]
        guided = [scores[name, b, PAIR, "guided"] for b in BUDGETS]
        single = [min(scores[name, b, g, "guided"] for g in GROUPS[:2]) for b in BUDGETS]
        if host[-1] != guided[-1] or host[-1] != single[-1]:
            raise ValueError(f"full-budget results disagree for {name}")
        for label, control in (("host", host), ("best single", single)):
            diff = [x - y for x, y in zip(guided, control)]
            print(f"{name} vs {label} (wins/ties/losses):",
                  sum(d < 0 for d in diff), diff.count(0), sum(d > 0 for d in diff))
        print("First budget matching full search (host/guided):",
              host.index(host[-1]) + 1, guided.index(host[-1]) + 1)


if __name__ == "__main__":
    verify(read_json(ROOT / "runs/algorithm_combiner/sweep.json")["runs"])
