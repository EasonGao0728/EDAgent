"""V0.3 paired experiment. Run from a checkout, offline, without an LLM."""
import gzip
import argparse
from itertools import product
import json
from pathlib import Path
from random import Random
import sys

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from macro_agent.adapters.toy import load_case, validate_case
from research.algorithm_combiner.verify_relay import CASES, PAIR

OUT = ROOT / "runs/algorithm_combiner/adaptive"
SEEDS = (3, 7, 19, 41, 97)
ORDERS = ("guided", "host")
BUDGETS = (8, 20, 40, 80)


def inputs(pilot=False):
    for name in CASES:
        yield load_case(ROOT / "cases/toy" / f"{name}.json")

    # Hand-specified development topologies. The experiment seed never changes
    # the input geometry, ports, or net weights.
    slots = [(5, 5), (82, 80), (82, 5), (5, 80), (35, 5), (57, 80), (5, 42), (82, 42)]
    designs = {
        "zigzag_chain": (6, ["ab", "bc", "cd", "de", "ef", "aW", "fE"]),
        "port_pairs": (8, ["aE", "bW", "cW", "dE", "eE", "fW", "gE", "hW", "ae", "bf"]),
        "fanout": (7, ["abcdefg", "acg", "bdf", "agW", "ceE", "ab", "dg"]),
        "dual_hub": (8, ["acgX", "bdfY", "eX", "hY", "fW", "aE", "bc", "gh"]),
        "narrow_gap": (8, ["ab", "cd", "ef", "gh", "acf", "bdg", "deW", "ahE"]),
        "dense_rows": (10, ["aj", "bi", "ch", "dg", "ef", "acg", "bdf", "ehW", "ijE"]),
    }
    for name, (size, groups) in designs.items():
        positions = slots
        blocks = []
        if name == "dense_rows":
            positions = [(8 + 17 * i, y) for y in (34, 50) for i in range(5)]
        if name == "narrow_gap":
            blocks = [dict(x=22, y=y, width=54, height=20) for y in (19, 58)]
        macros = [dict(id=chr(97 + i), x=x, y=y, width=8 + i % 3 * 2, height=10 + i % 2 * 2)
                  for i, (x, y) in enumerate(positions[:size])]
        if name == "dual_hub":
            macros.extend(dict(id=key, x=x, y=43, width=12, height=14, fixed=True)
                          for key, x in (("X", 28), ("Y", 60)))
        yield validate_case(dict(
            case_id=name, adapter="toy", units="abstract_units", grid=1, min_spacing=2,
            core=dict(x=0, y=0, width=100, height=100), macros=macros, blockages=blocks,
            ports=[dict(id="W", x=0, y=50), dict(id="E", x=100, y=50)],
            nets=[dict(id=f"net{i}", nodes=list(keys), weight=1 + (3 * i + 4) % 7)
                  for i, keys in enumerate(groups)],
        ))
    if pilot:
        return
    # Freeze a second set before examining the preview policy's performance.
    # Geometry and net generation are independent of the search RNG.
    for family, index in product(("local", "mixed", "permuted"), (1, 2)):
        rng = Random(f"layout/{family}/{index}")
        nodes = [f"m{i}" for i in range(6 * index)]
        positions = rng.sample([(x, y) for x in range(8, 120, 27) for y in range(8, 90, 24)], len(nodes))
        macros = [dict(id=name, x=x, y=y, width=rng.choice((8, 12, 14)), height=10)
                  for name, (x, y) in zip(nodes, positions)]
        targets = positions.copy()
        if family == "permuted":
            rng.shuffle(targets)
        ports = [dict(id=f"p{i}", x=x + rng.randint(0, 16), y=y + rng.randint(0, 16))
                 for i, (x, y) in enumerate(targets)]
        nets = [dict(id=f"pin{i}", nodes=[name, f"p{i}"], weight=rng.randint(3, 7))
                for i, name in enumerate(nodes)]
        edges = len(nodes) if family == "mixed" else len(nodes) // 3
        nets.extend(dict(id=f"link{i}", nodes=rng.sample(nodes, rng.randint(2, 4)),
                         weight=rng.randint(1, 4)) for i in range(edges))
        yield validate_case(dict(case_id=f"validation_{family}_{index}", adapter="toy",
                                 units="abstract_units", grid=1, min_spacing=2,
                                 core=dict(x=0, y=0, width=140, height=110),
                                 macros=macros, nets=nets, ports=ports))


def configurations(budget, pilot=False):
    # The fast relays target two evaluations per stage for every budget here.
    yield "independent", dict(algorithms=PAIR, mode="independent")
    for key, rounds in (("relay", 2), ("fast", budget // 4)):
        for suffix, names in (("ms", PAIR), ("sm", PAIR[::-1])):
            yield f"{key}_{suffix}", dict(algorithms=names, mode="relay", rounds=rounds)
    for label, names in (("move_only", PAIR[:1]), ("swap_only", PAIR[1:]), ("reverse", PAIR[::-1])):
        yield label, dict(algorithms=names, mode="adaptive", policy="adaptive", initial="listed")
    if not pilot:
        yield "forward", dict(algorithms=PAIR, mode="adaptive", policy="adaptive", initial="listed")
    for policy in ("cycle", "random", "greedy", "no_decay", "fixed_batch", "adaptive"):
        yield policy, dict(algorithms=PAIR, mode="adaptive", policy=policy,
                           initial="listed" if pilot else "preview")


def matrix(pilot=False):
    return product(inputs(pilot), ORDERS, BUDGETS, SEEDS)


def parse_pilot():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot", action="store_true", help="original nine cases, listed probe order")
    return parser.parse_args().pilot


def main():
    from macro_agent.algorithm_combiner import combine

    pilot = parse_pilot()
    OUT.mkdir(parents=True, exist_ok=True)
    dest = OUT / ("pilot.jsonl.gz" if pilot else "reports.jsonl.gz")
    temp = dest.with_suffix(".tmp")
    count = 0
    with gzip.open(temp, "wt", encoding="utf-8", compresslevel=2) as stream:
        for case, order, budget, seed in matrix(pilot):
            for label, options in configurations(budget, pilot):
                _, report = combine(case, order=order, total_budget=budget, seed=seed, **options)
                stream.write(json.dumps([label, report], allow_nan=False, separators=(",", ":")) + "\n")
                count += 1
    temp.replace(dest)
    print(f"Wrote {count} reports to {OUT}")


if __name__ == "__main__":
    main()
