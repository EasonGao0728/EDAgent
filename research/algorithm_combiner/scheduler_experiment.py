"""V0.3.1 study with separate development, diagnostic and final confirmation sets."""
import argparse
import csv
import gzip
from itertools import product
import json
from pathlib import Path
from random import Random
from statistics import mean, median
import sys

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from macro_agent.adapters.toy import validate_case
from macro_agent.common import loads
from macro_agent.geometry import metrics
from research.algorithm_combiner.adaptive_experiment import BUDGETS, ORDERS, SEEDS, inputs
from research.algorithm_combiner.verify_adaptive import PAIR, audit, require

OUT = ROOT / "runs/algorithm_combiner/scheduler"
LABELS = ("adaptive", "greedy", "no_decay", "single_clock", "unscaled_bonus", "full_probe",
          "unconditional", "budget_aware")


def fresh_cases(confirm=False):
    """Freeze new geometry, sizes and two extra topologies for final confirmation."""
    families = ("lanes", "crossbar", "tree", "ring")
    if confirm:
        families += ("mesh", "clusters")
    for family, n in product(families, (8, 11, 14) if confirm else (6, 9, 12)):
        name = ("confirm_" if confirm else "") + f"{family}_{n}"
        rng = Random(f"scheduler-holdout/{name}")
        slots = [(x, y) for x in (6, 28, 50, 88, 110, 132) for y in (6, 29, 52, 75)]
        positions = rng.sample(slots, n)
        ids = [f"m{i}" for i in range(n)]
        macros = [dict(id=key, x=x, y=y, width=rng.choice((8, 11, 15)), height=rng.choice((9, 13)))
                  for key, (x, y) in zip(ids, positions)]
        ports = [dict(id=f"p{i}", x=150 * (i % 2), y=12 + 24 * (i // 2)) for i in range(8)]
        blocks, nets = [], []

        def link(nodes, weight):
            nets.append(dict(id=f"n{len(nets)}", nodes=nodes, weight=weight))

        if family == "lanes":
            blocks = [dict(x=68, y=y, width=15, height=36) for y in (0, 64)]
            for i, key in enumerate(ids):
                link([key, f"p{i % 8}"], rng.randint(2, 6))
                if i >= 2:
                    link([key, ids[i - 2]], 3)
        elif family == "crossbar":
            for i, key in enumerate(ids):
                link([key, f"p{(i + 1) % 8}"], 6)
            for i in range(0, n, 3):
                link(ids[i:i + 3], rng.randint(1, 5))
            link(ids[::3] + ["p7"], 4)
        elif family == "tree":
            macros[0]["fixed"] = True
            link([ids[0], "p3"], 2)
            for i in range(1, n):
                link([ids[(i - 1) // 2], ids[i]], rng.randint(3, 9))
                if i >= n // 2:
                    link([ids[i], f"p{i % 8}"], 2)
        elif family == "mesh":
            for i, key in enumerate(ids):
                if i % 4:
                    link([ids[i - 1], key], rng.randint(1, 6))
                else:
                    link([key, f"p{i // 2}"], 2)
                if i >= 4:
                    link([ids[i - 4], key], rng.randint(1, 6))
        elif family == "clusters":
            macros[0]["fixed"] = macros[-1]["fixed"] = True
            for group in (ids[:n // 2], ids[n // 2:]):
                for key in group[1:]:
                    link([group[0], key], rng.randint(3, 8))
                link(group + [rng.choice(ports)["id"]], 3)
            link([ids[1], ids[-2]], 1)
        else:
            for i, key in enumerate(ids):
                link([key, ids[i - 1]], rng.randint(1, 7))
                if i % 3 == 0:
                    link([key, f"p{i % 8}"], 3)
            link(ids[::2], 2)
        yield validate_case(dict(case_id=name, adapter="toy", units="abstract_units", grid=1,
                                 min_spacing=2, core=dict(x=0, y=0, width=150, height=100),
                                 macros=macros, ports=ports, blockages=blocks, nets=nets))


def matrix():
    for split, cases in (("development", inputs()), ("diagnostic", fresh_cases()),
                         ("confirmation", fresh_cases(confirm=True))):
        for case, order, budget, seed in product(cases, ORDERS, BUDGETS, SEEDS):
            yield split, case, order, budget, seed


def run():
    from macro_agent.algorithm_combiner import combine

    OUT.mkdir(parents=True, exist_ok=True)
    temp = OUT / "reports.tmp"
    with gzip.open(temp, "wt", compresslevel=2, encoding="utf-8") as stream:
        for _, case, order, budget, seed in matrix():
            for label in LABELS:
                _, report = combine(case, mode="adaptive", policy=label, total_budget=budget,
                                    order=order, seed=seed)
                stream.write(json.dumps(report, allow_nan=False, separators=(",", ":")) + "\n")
    temp.replace(OUT / "reports.jsonl.gz")


def compare(rows):
    print("Wins/ties/losses count budget_aware relative to the named row.")
    for label in LABELS:
        delta = [100 * (r[label] - r["budget_aware"]) / r["baseline"] for r in rows]
        print(label, "gain %", round(mean(100 * (1 - r[label] / r["baseline"]) for r in rows), 4),
              "win/tie/loss", sum(x > 0 for x in delta), delta.count(0), sum(x < 0 for x in delta),
              "mean spent", round(mean(r[label + "_used"] for r in rows), 2),
              "median ms", round(median(r[label + "_ms"] for r in rows), 3))


def verify():
    rows = []
    stages = accepted = 0
    with gzip.open(OUT / "reports.jsonl.gz", "rt", encoding="utf-8") as stream:
        for split, case, order, budget, seed in matrix():
            row = dict(split=split, case=case["case_id"], order=order, budget=budget,
                       seed=seed, baseline=metrics(case)["weighted_hpwl"])
            for label in LABELS:
                report = loads(stream.readline())
                version = "0.3" if label in ("adaptive", "greedy", "no_decay") else "0.3.1"
                require(report["case_id"] == row["case"] and report["mode"] == "adaptive"
                        and report["order"] == order and report["seed"] == seed
                        and report["version"] == version and report["initial"] == "preview"
                        and report["algorithms"] == list(PAIR) and report["policy"] == label
                        and report["total_budget"] == budget, "unexpected run")
                audit(case, report)
                stages += len(report["stages"])
                accepted += len(report["accepted_path"])
                row[label] = report["after"]["weighted_hpwl"]
                row[label + "_used"] = report["evaluated"]
                row[label + "_ms"] = report["elapsed_seconds"] * 1000
                if label == "budget_aware":
                    probes = [s for s in report["stages"] if s["reason"] == "budget_probe"]
                    row["probe_cost"] = sum(s["evaluated"] for s in probes)
                    row["probe_accepts"] = sum(s["accepted"] for s in probes)
                    row["move_used"] = report["evaluations_by_algorithm"][PAIR[0]]
            reference = "adaptive" if order == "host" else "unconditional"
            require(row[reference] == row["budget_aware"] and
                    row[reference + "_used"] == row["budget_aware_used"], "unexpected order fallback")
            rows.append(row)
        require(not stream.read().strip(), "extra records")
    with (OUT / "summary.csv").open("w", newline="", encoding="utf-8") as stream:
        fields = [k for k in rows[0] if not k.endswith("_ms")]
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"Verified {len(rows)} groups, {len(rows) * len(LABELS)} runs, {stages} stages, {accepted} accepted")
    for split in ("development", "diagnostic", "confirmation"):
        print(split)
        compare([r for r in rows if r["split"] == split])
    print("confirmation, guided only")
    compare([r for r in rows if r["split"] == "confirmation" and r["order"] == "guided"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-only", action="store_true")
    if not parser.parse_args().verify_only:
        run()
    verify()
