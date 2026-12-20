"""V0.4.1 paired trials. Keep the V0.4 rows and new layouts in separate cohorts."""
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
from macro_agent.geometry import hpwl
from research.algorithm_combiner.regional_experiment import DEMO, PAIR, matrix as previous_matrix
from research.algorithm_combiner.verify_adaptive import audit, require
from research.algorithm_combiner.verify_regional import audit_regions

OUT = ROOT / "runs/algorithm_combiner/gain-final"
CONFIGS = {
    "budget_aware": dict(mode="adaptive", policy="budget_aware"),
    "global_local": dict(mode="regional", coordinate=False),
    "regional": dict(mode="regional"),
    "gain_moves": dict(mode="regional", region_policy="gain", algorithms=PAIR[:1]),
    "gain_swaps": dict(mode="regional", region_policy="gain", algorithms=PAIR[1:]),
    "no_global": dict(mode="regional", region_policy="gain", global_swaps=False),
    "no_joint": dict(mode="regional", region_policy="gain", coordinate=False),
    "eager": dict(mode="regional", region_policy="eager_gain"),
    "gain": dict(mode="regional", region_policy="gain"),
}


def diagnostic():
    """Different geometry, fixed endpoints, obstructions and multi-pin fanouts."""
    for family, n in product(("ladder", "broadcast", "tiles", "mixed"), (6, 10, 14, 18)):
        key = f"hold_{family}_{n}"
        rng = Random(key)
        ids = [f"u{i}" for i in range(n)]
        slots = [(x, y) for x in (5, 28, 51, 95, 118, 141) for y in (5, 29, 53, 77, 101)]
        macros = [dict(id=k, x=x, y=y, width=rng.choice((7, 10, 15)), height=rng.choice((9, 12, 16)),
                       fixed=k == ids[-1]) for k, (x, y) in zip(ids, rng.sample(slots, n))]
        ports = [dict(id=f"p{i}", x=164 * (i % 2), y=16 + i * 16) for i in range(6)]
        nets = []

        def connect(nodes, weight):
            nets.append(dict(id=f"n{len(nets)}", nodes=nodes, weight=weight))

        for i, name in enumerate(ids):
            if i % 2 == 0:
                connect([name, rng.choice(ports)["id"]], rng.randint(1, 5))
            if family == "ladder":
                if i % 2:
                    connect([ids[i - 1], name], 8)
                if i >= 2:
                    connect([ids[i - 2], name], rng.randint(2, 6))
            elif family == "broadcast" and i % 2 == 0:
                connect([name, *rng.sample(ids[:i] + ids[i + 1:], 4), f"p{i % 6}"], rng.randint(2, 8))
            elif family == "tiles" and i % 2 == 0:
                connect(ids[i:i + 2], 9)
                connect([name, ids[(i + 2) % n], ids[i + 1]], rng.randint(1, 5))
            elif family == "mixed":
                peers = rng.sample(ids[:i] + ids[i + 1:], rng.choice((1, 1, 2, 4)))
                connect([name, *peers], rng.randint(1, 8))
        yield validate_case(dict(case_id=key, adapter="toy", units="abstract_units", grid=1, min_spacing=3,
                                 core=dict(x=0, y=0, width=164, height=124), macros=macros, nets=nets, ports=ports,
                                 blockages=[dict(x=73, y=y, width=14, height=46) for y in (0, 78)]))


def confirmation():
    """New positions and topologies after freezing the local-first rule."""
    for family, n in product(("ring", "spine", "fanout", "islands"), (7, 12, 17)):
        key = f"final_{family}_{n}"
        rng = Random(key)
        ids = [f"x{i}" for i in range(n)]
        slots = [(x, y) for x in (6, 29, 52, 75, 98, 121) for y in (5, 31, 76, 102)]
        macros = [dict(id=k, x=x, y=y, width=rng.randint(7, 17), height=rng.randint(8, 16),
                       fixed=k == ids[0]) for k, (x, y) in zip(ids, rng.sample(slots, n))]
        ports = [dict(id=f"io{i}", x=20 + i * 33, y=128 * (i % 2)) for i in range(4)]
        nets = []
        for i, name in enumerate(ids):
            if family == "ring":
                link = [name, ids[i - 1]]
            elif family == "spine":
                link = [name, ids[i // 2]] if i else [name, "io3"]
            elif family == "fanout":
                others = rng.sample(ids[:i] + ids[i + 1:], rng.randint(2, 5))
                link = [name, *others, f"io{i % 4}"]
            else:
                group = ids[4 * (i // 4):4 * (i // 4 + 1)]
                link = group if i % 4 == 0 and len(group) > 1 else [name, ids[i - 1]]
            nets.append(dict(id=f"net{i}", nodes=link, weight=rng.randint(2, 10)))
            if i % 3 == 0:
                nets.append(dict(id=f"port{i}", nodes=[name, rng.choice(ports)["id"]], weight=rng.randint(2, 7)))
        yield validate_case(dict(case_id=key, adapter="toy", units="abstract_units", grid=1, min_spacing=3,
                                 core=dict(x=0, y=0, width=146, height=128), macros=macros, nets=nets, ports=ports,
                                 blockages=[dict(x=25, y=55, width=87, height=13)]))


def matrix():
    for case, cap, seed in previous_matrix():
        name = case["case_id"]
        cohort = "demo" if name in DEMO else "previous_check" if name.startswith("check_") else "development"
        yield cohort, case, cap, seed
    for label, cases in (("diagnostic", diagnostic()), ("confirmation", confirmation())):
        for case, cap, seed in product(cases, (8, 40, 80), (7, 19, 41)):
            yield label, case, cap, seed


def run():
    from macro_agent.algorithm_combiner import combine

    OUT.mkdir(exist_ok=True, parents=True)
    path = OUT / "reports.jsonl.gz"
    temp = path.with_suffix(".tmp")
    count = 0
    with gzip.open(temp, "wt", encoding="utf-8", compresslevel=2) as stream:
        for cohort, case, budget, seed in matrix():
            for label, options in CONFIGS.items():
                _, report = combine(case, total_budget=budget, seed=seed, order="guided", **options)
                stream.write(json.dumps([label, report], separators=(",", ":"), allow_nan=False) + "\n")
                count += 1
    temp.replace(path)
    print("Recorded", count, "runs", flush=True)


def verify():
    rows = []
    trials = 0
    with Path(__file__).with_name("regions-v0.4.csv").open(encoding="utf-8") as source:
        previous = list(csv.DictReader(source))
    with gzip.open(OUT / "reports.jsonl.gz", "rt", encoding="utf-8") as stream:
        for cohort, case, budget, seed in matrix():
            row = dict(cohort=cohort, case=case["case_id"], budget=budget, seed=seed, baseline=hpwl(case))
            for label, options in CONFIGS.items():
                key, r = loads(stream.readline())
                require(label == key and r["case_id"] == row["case"] and r["total_budget"] == budget
                        and r["order"] == "guided" and r["seed"] == seed and r["mode"] == options["mode"]
                        and r["algorithms"] == list(options.get("algorithms", PAIR)), "wrong experiment")
                if r["mode"] == "regional":
                    for field, default in (("coordinate", True), ("global_swaps", True), ("region_policy", None)):
                        require(r.get(field) == options.get(field, default), "wrong " + field)
                    audit_regions(case, r)
                    trials += r["evaluated"]
                else:
                    require(r["policy"] == "budget_aware" and r["initial"] == "preview", "wrong adaptive policy")
                    audit(case, r)
                row[label] = r["after"]["weighted_hpwl"]
                row[label + "_used"] = r["evaluated"]
                row[label + "_ms"] = r["elapsed_seconds"] * 1000
                if label == "gain":
                    row.update(generated=r["generated"], global_used=r["global_used"], links=len(r["couplings"]),
                               joint_evaluated=r["joint_evaluated"], joint_accepted=r["joint_accepted"],
                               joint_rule=r["joint_rule"], stop_reason=r["stop_reason"])
            if row["joint_rule"] == "local_first":
                require(row["gain"] <= row["no_joint"], "lost local-only progress")
            else:
                require(row["gain"] == row["eager"] and row["gain_used"] == row["eager_used"], "eager mismatch")
            if cohort not in ("diagnostic", "confirmation"):
                old = previous[len(rows)]
                for field in ("case", "budget", "seed", "baseline", "budget_aware", "regional", "global_local",
                              "budget_aware_used", "regional_used", "global_local_used"):
                    require(str(row[field]) == old[field], "V0.4 baseline mismatch " + field)
            rows.append(row)
        require(not stream.read().strip() and len(previous) == sum(r["cohort"] in
                ("demo", "development", "previous_check") for r in rows),
                "unexpected records")
    with (OUT / "summary.csv").open("w", encoding="utf-8", newline="") as stream:
        fields = [k for k in rows[0] if not k.endswith("_ms")]
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"Verified {len(rows)} groups, {len(rows) * len(CONFIGS)} runs, {trials} regional trials")
    for cohort in ("demo", "development", "previous_check", "diagnostic", "confirmation"):
        group = [r for r in rows if r["cohort"] == cohort]
        print(cohort, len(group), "mean gain % at 8/40/80 and overall, mean spent, median ms, gain W/T/L")
        for name in CONFIGS:
            diff = [r[name] - r["gain"] for r in group]
            gains = [round(mean(100 * (1 - r[name] / r["baseline"]) for r in group
                                if cap is None or r["budget"] == cap), 3) for cap in (8, 40, 80, None)]
            print(name, *gains, round(mean(r[name + "_used"] for r in group), 2),
                  round(median(r[name + "_ms"] for r in group), 3),
                  sum(x > 0 for x in diff), diff.count(0), sum(x < 0 for x in diff))


if __name__ == "__main__":
    if sys.argv[1:] == ["--verify-only"]:
        verify()
    elif not sys.argv[1:]:
        run()
        verify()
    else:
        raise SystemExit("usage: gain_experiment.py [--verify-only]")
