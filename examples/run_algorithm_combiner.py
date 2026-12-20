"""Offline toy placement experiment. Run with --help for the comparison matrix."""
import argparse
import csv
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from macro_agent.adaptive_scheduler import PUBLIC_POLICIES
from macro_agent.algorithm_combiner import ALGORITHMS, ORDERS, combine
from macro_agent.common import read_json, write_json

DEFAULT_CASES = [ROOT / "cases/toy" / f"{name}.json"
                 for name in ("connected_groups", "blocked_channel")]


def configurations(args):
    names = tuple(args.algorithms)
    if args.regional:
        return [(names, args.order, "regional", 1)]
    if args.adaptive:
        return [(names, args.order, "adaptive", 1)]
    singles = [(name,) for name in names] if len(names) > 1 else []
    if args.compare:
        return [(group, order, "independent", 1)
                for group in [*singles, names] for order in ("host", "guided")]
    if args.compare_relay:
        # One-step baselines, two fixed orders, then matched-depth single controls.
        return ([(group, args.order, "independent", 1) for group in [*singles, names]]
                + [(group, args.order, "relay", args.rounds) for group in (names, names[::-1])]
                + [(group, args.order, "relay", 2 * args.rounds) for group in singles])
    return [(names, args.order, "relay" if args.relay else "independent", args.rounds)]


def summary(report, include_relay=False):
    staged = "stages" in report
    trials = report["stages"] if staged else report["trials"].values()
    if report.get("mode") == "regional":
        trials = (attempt for stage in trials for attempt in stage["attempts"])
    row = {
        "case": report["case_id"], "budget": report["total_budget"], "seed": report["seed"],
        "algorithms": "+".join(report["algorithms"]), "order": report["order"],
        "evaluated": report["evaluated"], "legal": sum(t["legal"] for t in trials),
        "before": report["before"]["weighted_hpwl"], "after": report["after"]["weighted_hpwl"],
        "improvement_pct": report["improvement_pct"],
        "winner": "" if staged else report["winner"] or "baseline",
        "elapsed_seconds": report["elapsed_seconds"], "parent_state_id": report["parent_state_id"],
        "state_id": report["state_id"],
    }
    if include_relay:
        row.update(mode=report.get("mode", "independent"), rounds=report.get("rounds", 1),
                   accepted_path=">".join(report.get("accepted_path", [])),
                   stop_reason=report.get("stop_reason", ""))
    return row


def show(report):
    if report.get("mode") == "regional":
        print(f"\n{report['case_id']} | regions={report['regions']} | coupled pairs={len(report['couplings'])}")
        if report.get("region_policy") == "gain":
            print(f"  gain | generated={report['generated']} | joint evaluated={report['joint_evaluated']}")
        for stage in report["stages"]:
            print(f"  r{stage['round']} {stage['phase']} {'+'.join(stage['regions'])} {stage['winner'] or 'retain'}"
                  f" | HPWL={stage['after_weighted_hpwl']:g} | remaining={stage['remaining_budget']}")
        print(f"  => {report['before']['weighted_hpwl']:g} -> {report['after']['weighted_hpwl']:g}"
              f" | joint accepted={report['joint_accepted']} | local-only rejected={report['local_only_rejected']}"
              f" | used={report['evaluated']}/{report['total_budget']} | {report['stop_reason']}")
        return
    row = summary(report)
    print(f"\n{row['case']} | budget={row['budget']} | {row['order']} | seed={row['seed']}"
          f" | weighted HPWL={row['before']:g}")
    if "stages" in report:
        stages = [(f"#{t['step']} {t['algorithm']} {t['reason']}" if "step" in t
                   else f"r{t['round']} {t['algorithm']}", t) for t in report["stages"]]
        if "evaluations_by_algorithm" in report:
            print("  actual evaluations:", report["evaluations_by_algorithm"])
            if "effective_policy" in report:
                print("  effective policy:", report["effective_policy"])
        choice = " -> ".join(report["accepted_path"]) or "baseline"
        reason = report["stop_reason"]
    else:
        stages = report["trials"].items()
        choice, reason = row["winner"], report["selection_reason"]
    for name, trial in stages:
        legal = trial["legal_rate"]
        rate = "n/a" if legal is None else f"{legal:.1%}"
        pct = trial["improvement_pct"]
        gain = "n/a" if pct is None else f"{pct:.2f}%"
        print(f"  {name:12} generated={trial['generated']:4} evaluated={trial['evaluated']:4}"
              f" legal={rate:>6} retained={trial['after_weighted_hpwl']:g}"
              f" gain={gain} time={trial['elapsed_seconds'] * 1000:.3f} ms")
    print(f"  => {choice} ({reason}) | HPWL={row['after']:g}"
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
    strategy = parser.add_mutually_exclusive_group()
    strategy.add_argument("--regional", action="store_true", help="coordinate connected groups of movable macros")
    parser.add_argument("--region-size", type=int, help="maximum movable macros per group in regional mode")
    parser.add_argument("--region-policy", choices=("interleaved", "gain"),
                        help="regional scheduling, gain requires guided order (V0.4.1)")
    strategy.add_argument("--adaptive", action="store_true", help="choose strategies online by cost and gain")
    parser.add_argument("--policy", choices=PUBLIC_POLICIES,
                        help="with --adaptive, choose adaptive (V0.3) or budget_aware (V0.3.1)")
    strategy.add_argument("--relay", action="store_true", help="pass each accepted layout to the next tool")
    strategy.add_argument("--compare-relay", action="store_true",
                          help="compare both directions, independent selection and single-strategy controls")
    parser.add_argument("--rounds", type=int, default=1, help="maximum passes over the relay sequence")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if (args.region_size is not None or args.region_policy) and not args.regional:
        parser.error("--region-size and --region-policy require --regional")
    if args.policy and not args.adaptive:
        parser.error("--policy requires --adaptive")
    if args.compare and (args.relay or args.compare_relay or args.adaptive or args.regional):
        parser.error("--compare is for independent selection only, use --compare-relay instead")
    if args.compare_relay and len(args.algorithms) != 2:
        parser.error("--compare-relay requires both strategies")
    if args.rounds != 1 and not (args.relay or args.compare_relay):
        parser.error("--rounds requires --relay or --compare-relay")
    if not args.output:
        filename = "relay.json" if args.relay or args.compare_relay else "report.json"
        if args.adaptive:
            filename = "budget-aware.json" if args.policy == "budget_aware" else "adaptive.json"
        if args.regional:
            filename = "regional-gain.json" if args.region_policy == "gain" else "regional.json"
        args.output = ROOT / "runs/algorithm_combiner" / filename
    paths = args.case or DEFAULT_CASES
    if args.output.suffix.lower() != ".json" or args.output.resolve() in {p.resolve() for p in paths}:
        parser.error("--output must be a JSON file distinct from all input cases")
    reports = []
    try:
        for path in paths:
            case = read_json(path)
            for budget in args.budget:
                for algorithms, order, mode_name, rounds in configurations(args):
                    _, report = combine(case, algorithms, total_budget=budget, seed=args.seed, order=order,
                                        mode=mode_name, rounds=rounds, policy=args.policy or "adaptive",
                                        region_size=args.region_size, region_policy=args.region_policy or "interleaved")
                    reports.append(report)
                    show(report)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    write_json(args.output, {"runs": reports})
    print(f"\nJSON: {args.output}")
    if args.compare or args.compare_relay:
        path = args.output.with_suffix(".csv")
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=summary(reports[0], args.compare_relay), lineterminator="\n")
            writer.writeheader()
            writer.writerows(summary(report, args.compare_relay) for report in reports)
        print(f"CSV: {path}")


if __name__ == "__main__":
    main()
