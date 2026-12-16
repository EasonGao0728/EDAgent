"""Offline toy placement experiment. Run with --help for the comparison matrix."""
import argparse
import csv
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from macro_agent.algorithm_combiner import ALGORITHMS, ORDERS, combine
from macro_agent.common import read_json, write_json

DEFAULT_CASES = [ROOT / "cases/toy" / f"{name}.json"
                 for name in ("connected_groups", "blocked_channel")]


def configurations(args):
    names = tuple(args.algorithms)
    if not args.compare:
        return [(names, args.order)]
    groups = [(name,) for name in names] if len(names) > 1 else []
    return [(group, order) for group in [*groups, names] for order in ("host", "guided")]


def summary(report):
    return {
        "case": report["case_id"], "budget": report["total_budget"], "seed": report["seed"],
        "algorithms": "+".join(report["algorithms"]), "order": report["order"],
        "evaluated": report["evaluated"], "legal": sum(t["legal"] for t in report["trials"].values()),
        "before": report["before"]["weighted_hpwl"], "after": report["after"]["weighted_hpwl"],
        "improvement_pct": report["improvement_pct"], "winner": report["winner"] or "baseline",
        "elapsed_seconds": report["elapsed_seconds"], "parent_state_id": report["parent_state_id"],
        "state_id": report["state_id"],
    }


def show(report):
    row = summary(report)
    print(f"\n{row['case']} | budget={row['budget']} | {row['order']} | seed={row['seed']}"
          f" | weighted HPWL={row['before']:g}")
    for name, trial in report["trials"].items():
        legal = trial["legal_rate"]
        rate = "n/a" if legal is None else f"{legal:.1%}"
        pct = trial["improvement_pct"]
        gain = "n/a" if pct is None else f"{pct:.2f}%"
        print(f"  {name:12} generated={trial['generated']:4} evaluated={trial['evaluated']:4}"
              f" legal={rate:>6} retained={trial['after_weighted_hpwl']:g}"
              f" gain={gain} time={trial['elapsed_seconds'] * 1000:.3f} ms")
    print(f"  => {row['winner']} ({report['selection_reason']}) | HPWL={row['after']:g}"
          f" | used={row['evaluated']}/{row['budget']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", action="append", type=Path, help="toy JSON path, repeatable")
    parser.add_argument("--algorithms", nargs="+", choices=ALGORITHMS, default=ALGORITHMS)
    parser.add_argument("--budget", nargs="+", type=int, default=[40], help="per-run evaluation caps")
    parser.add_argument("--seed", type=int, default=7)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--order", choices=ORDERS, default="guided")
    mode.add_argument("--compare", action="store_true",
                      help="run singles and combination under both orders, also write a CSV")
    parser.add_argument("--output", type=Path, default=ROOT / "runs/algorithm_combiner/report.json")
    args = parser.parse_args()
    paths = args.case or DEFAULT_CASES
    if args.output.suffix.lower() != ".json" or args.output.resolve() in {p.resolve() for p in paths}:
        parser.error("--output must be a JSON file distinct from all input cases")
    reports = []
    try:
        for path in paths:
            case = read_json(path)
            for budget in args.budget:
                for algorithms, order in configurations(args):
                    _, report = combine(case, algorithms, total_budget=budget, seed=args.seed, order=order)
                    reports.append(report)
                    show(report)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    write_json(args.output, {"runs": reports})
    print(f"\nJSON: {args.output}")
    if args.compare:
        path = args.output.with_suffix(".csv")
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=summary(reports[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(map(summary, reports))
        print(f"CSV: {path}")


if __name__ == "__main__":
    main()
