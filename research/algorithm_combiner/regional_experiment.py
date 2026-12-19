"""Paired regional experiment. All configurations share a parent, order, seed and budget cap."""
import gzip
from itertools import chain, product
import json
from pathlib import Path
from random import Random
import sys

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from macro_agent.adapters.toy import load_case, validate_case
from research.algorithm_combiner.adaptive_experiment import CASES, PAIR, inputs
from research.algorithm_combiner.scheduler_experiment import fresh_cases

OUT = ROOT / "runs/algorithm_combiner/regions"
DEMO = (*CASES, "coupled_rows")
CONFIGS = {
    "move": dict(mode="adaptive", algorithms=PAIR[:1]),
    "swap": dict(mode="adaptive", algorithms=PAIR[1:]),
    "move_first": dict(mode="relay", rounds=2),
    "swap_first": dict(mode="relay", rounds=2, algorithms=PAIR[::-1]),
    "adaptive": dict(mode="adaptive"),
    "budget_aware": dict(mode="adaptive", policy="budget_aware"),
    "regional_move": dict(mode="regional", algorithms=PAIR[:1]),
    "regional_swap": dict(mode="regional", algorithms=PAIR[1:]),
    "local": dict(mode="regional", coordinate=False, global_swaps=False),
    "joint": dict(mode="regional", global_swaps=False),
    "global_local": dict(mode="regional", coordinate=False),
    "regional": dict(mode="regional"),
}


def check_cases():
    """Separate layouts for testing the global swap pass after the initial study."""
    for family, n in product(("spokes", "banks", "chain", "pairs"), (6, 9, 12)):
        key = f"check_{family}_{n}"
        rng = Random(key)
        ids = [f"c{i}" for i in range(n)]
        slots = [(x, y) for x in range(10, 140, 24) for y in range(10, 100, 22)]
        macros = [dict(id=name, x=x, y=y, width=rng.choice((8, 10, 14)), height=rng.choice((8, 12)))
                  for name, (x, y) in zip(ids, rng.sample(slots, n))]
        ports = [dict(id=f"io{i}", x=80 * i, y=60) for i in range(3)]
        links = []
        for i, name in enumerate(ids):
            links.append([name, f"io{i % 3}"])
            if family == "spokes" and i:
                links.append([name, ids[0]])
            elif family == "banks" and i % 3 == 0:
                links.append(ids[i:i + 3])
            elif family == "chain" and i:
                links.append([name, ids[i - 1]])
            elif family == "pairs" and i < n // 2:
                links.append([name, ids[-1 - i]])
        nets = [dict(id=f"link{i}", nodes=nodes, weight=rng.randint(1, 9)) for i, nodes in enumerate(links)]
        yield validate_case(dict(case_id=key, adapter="toy", units="abstract_units", grid=1, min_spacing=2,
                                 core=dict(x=0, y=0, width=160, height=120), macros=macros, nets=nets, ports=ports))


def matrix():
    demo = load_case(ROOT / "cases/toy/coupled_rows.json")
    cases = chain([demo], inputs(), fresh_cases(), fresh_cases(confirm=True), check_cases())
    return product(cases, (8, 40, 80), (7, 19, 41))


def run():
    from macro_agent.algorithm_combiner import combine

    OUT.mkdir(exist_ok=True, parents=True)
    path = OUT / "reports.jsonl.gz"
    temp = path.with_suffix(".tmp")
    count = 0
    with gzip.open(temp, "wt", encoding="utf-8", compresslevel=2) as stream:
        for case, budget, seed in matrix():
            for label, options in CONFIGS.items():
                _, report = combine(case, total_budget=budget, seed=seed, order="guided", **options)
                stream.write(json.dumps([label, report], separators=(",", ":"), allow_nan=False) + "\n")
                count += 1
    temp.replace(path)
    print("Recorded", count, "runs")


if __name__ == "__main__":
    run()
