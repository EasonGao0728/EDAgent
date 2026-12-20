"""Audit V0.3 from recorded evidence, without importing the scheduler or combiner."""
import csv
import gzip
from math import isclose, log1p, sqrt
from pathlib import Path
from random import Random
from statistics import mean, median
import sys

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from macro_agent.common import digest, loads
from macro_agent.dsh_host import candidates
from macro_agent.geometry import metrics
from research.algorithm_combiner.adaptive_experiment import OUT, configurations, matrix, parse_pilot
from research.algorithm_combiner.verify_relay import PAIR, check_trial, replay


def require(ok, message):
    if not ok:
        raise ValueError(message)


def preview_scores(case, report):
    """Direct endpoint enumeration for the initial geometric estimate."""
    centers = {m["id"]: (m["x"] + m["width"] / 2, m["y"] + m["height"] / 2)
               for m in case["macros"]}
    centers.update({p["id"]: (p["x"], p["y"]) for p in case["ports"]})
    anchors = {}
    for m in case["macros"]:
        key = m["id"]
        peers = [(centers[p], net["weight"] / (len(net["nodes"]) - 1))
                 for net in case["nets"] if key in net["nodes"] for p in net["nodes"] if p != key]
        w = sum(weight for _, weight in peers)
        if w:
            x = sum(p[0] * weight for p, weight in peers) / w - m["width"] / 2
            y = sum(p[1] * weight for p, weight in peers) / w - m["height"] / 2
            anchors[key] = (x, y, w, abs(m["x"] - x) + abs(m["y"] - y))

    def projected(batch):
        value = 0
        for move in batch["moves"]:
            if move["macro_id"] in anchors:
                x, y, w, distance = anchors[move["macro_id"]]
                value += w * (distance - abs(move["x"] - x) - abs(move["y"] - y))
        return value / len(batch["moves"])

    cap = min(report["total_budget"], 4) if report["order"] == "host" else sys.maxsize
    return {a: max(map(projected, candidates(case, a, cap))) for a in report["algorithms"]}


def audit(case, report):
    """Reconstruct pre-decision statistics from history and replay retained moves."""
    names, policy = report["probe_order"], report["policy"]
    if policy in ("budget_aware", "single_clock", "unscaled_bonus", "full_probe", "unconditional"):
        if policy == "budget_aware" and report["order"] == "host":
            policy = "adaptive"
        require(report["effective_policy"] == policy, "incorrect effective policy")
    budget_aware = policy in ("budget_aware", "single_clock", "unscaled_bonus", "full_probe", "unconditional")
    rng = Random(f"{report['seed']}/schedule")
    movable = sum(not m["fixed"] for m in case["macros"])
    capacity = {PAIR[0]: 6 * movable, PAIR[1]: movable * (movable - 1) // 2}
    left, current = report["total_budget"], case
    estimates = report["preview_estimates"]
    if left and report["initial"] == "preview" and sum(capacity[a] > 0 for a in names) > 1:
        independent = preview_scores(case, report)
        require(set(estimates) == set(independent) and all(
            isclose(estimates[a], v, abs_tol=1e-8) for a, v in independent.items()), "bad preview")
        require(names == sorted(estimates, key=lambda a: (-estimates[a], a)), "bad probe order")
    else:
        require(not estimates and names == report["algorithms"], "bad listed order")
    history, path, widths = [], [], dict.fromkeys(names, 4)
    used, offsets, misses = (dict.fromkeys(names, 0) for _ in range(3))
    require(report["parent_state_id"] == digest(case) and report["before"] == metrics(case), "initial layout")
    for index, stage in enumerate(report["stages"]):
        name = stage["algorithm"]
        hpwl = metrics(current)["weighted_hpwl"]
        require(stage["step"] == index + 1 and stage["parent_state_id"] == digest(current)
                and hpwl == stage["before_weighted_hpwl"], "broken parent chain")
        active = [a for a in names if misses[a] < 2 and offsets[a] < capacity[a]]
        fresh = [a for a in active if not used[a]]
        require(name in active and left > 0, "inactive strategy")
        scores = {}
        if fresh:
            expected, reason = fresh[0], "initial_probe"
        elif policy == "random":
            expected, reason = rng.choice(active), "random"
        elif policy == "cycle":
            pos = names.index(history[-1][0]) + 1
            expected = next(a for a in names[pos:] + names[:pos] if a in active)
            reason = "cycle"
        else:
            # Closed-form weighted history, independent of online accumulator updates.
            decay = 1 if policy == "no_decay" else .75
            weights = [(a, cost * decay ** i, gain * decay ** i)
                       for i, (a, cost, gain) in enumerate(reversed(history))]
            # The confidence clock counts accepted layout changes since a trial,
            # while mean reward keeps using all intervening decision steps.
            evidence = dict.fromkeys(names, 0.0)
            age = 0
            for a, spent, gain in reversed(history):
                evidence[a] += spent * decay ** age
                if gain > 0 or not budget_aware or policy == "single_clock":
                    age += 1
            total = sum(evidence.values())
            means = {}
            for a in active:
                cost = sum(c for key, c, _ in weights if key == a)
                rate = sum(g for key, _, g in weights if key == a) / cost
                means[a] = rate
                bonus = 0 if policy == "greedy" else .01 * sqrt(log1p(total) / evidence[a])
                actual = stage["scores"][a]
                if budget_aware:
                    factor = 1 if policy == "unscaled_bonus" else min(8, left) / (4 * widths[a])
                    require(isclose(actual["evidence"], evidence[a]) and
                            isclose(actual["bonus_factor"], factor), "incorrect exploration evidence")
                    bonus *= factor
                scores[a] = rate + bonus
                require(isclose(actual["mean"], rate) and isclose(actual["bonus"], bonus)
                        and isclose(actual["score"], scores[a]), "incorrect decision score")
            expected = max(active, key=scores.get)
            reason = {"greedy": "greedy", "no_decay": "score"}.get(policy, "discounted_score")
            if budget_aware:
                reason = "budget_probe" if expected != max(active, key=means.get) else "budget_score"
        require(set(stage["scores"]) == set(scores) and stage["reason"] == reason
                and name == expected, "incorrect selection")
        spent = min(widths[name], capacity[name] - offsets[name], max(1, left - max(0, len(fresh) - 1)))
        if reason == "budget_probe" and policy != "full_probe":
            spent = min(spent, 2)
        left -= spent
        require(stage["target_batch"] == widths[name] and stage["skipped_prefix"] == offsets[name]
                and stage["reused_pool"] == bool(offsets[name]) and stage["remaining_budget"] == left
                and stage["evaluated"] == stage["allocated_budget"] == spent, "incorrect budget")
        current = check_trial(current, name, stage)
        accepted = bool(stage["best_moves"])
        gain = (hpwl - stage["after_weighted_hpwl"]) / hpwl if hpwl else 0
        require(stage["state_id"] == digest(current) and stage["accepted"] == accepted
                and isclose(stage["reward_per_evaluation"], gain / spent)
                and stage["legal_rate"] == stage["legal"] / spent, "incorrect outcome")
        history.append((name, spent, gain))
        used[name] += spent
        if accepted:
            path.append(name)
            offsets, misses = dict.fromkeys(names, 0), dict.fromkeys(names, 0)
        else:
            offsets[name] += spent
            misses[name] += 1
        if policy != "fixed_batch":
            widths[name] = max(2, widths[name] // 2) if accepted else min(8, widths[name] * 2)
    if not left:
        stop = "evaluation_budget"
    else:
        pending = [a for a in names if offsets[a] < capacity[a]]
        require(all(misses[a] >= 2 for a in pending), "premature stop")
        stop = "no_improvement" if pending else "no_candidates"
    require(report["stop_reason"] == stop and report["accepted_path"] == path
            and report["evaluations_by_algorithm"] == used and report["evaluated"] == sum(used.values())
            and report["unused_budget"] == left and report["state_id"] == digest(current)
            and report["after"] == metrics(current), "incorrect final report")


def compare(rows, labels):
    print("method: wins/ties/losses of adaptive, mean HPWL reduction (%), mean evaluations, median ms")
    for label in labels:
        gaps = [row["adaptive"] - row[label] for row in rows]
        gains = [100 * (1 - row[label] / row["baseline"]) for row in rows]
        print(label, sum(x < 0 for x in gaps), gaps.count(0), sum(x > 0 for x in gaps),
              round(mean(gains), 3), round(mean(r[label + "_used"] for r in rows), 2),
              round(median(r[label + "_elapsed_ms"] for r in rows), 3))


def verify(pilot=False):
    rows = []
    count = stages = accepted = 0
    source = OUT / ("pilot.jsonl.gz" if pilot else "reports.jsonl.gz")
    with gzip.open(source, "rt", encoding="utf-8") as stream:
        for case, order, budget, seed in matrix(pilot):
            row = dict(case=case["case_id"], order=order, budget=budget, seed=seed,
                       baseline=metrics(case)["weighted_hpwl"])
            for label, options in configurations(budget, pilot):
                recorded, report = loads(stream.readline())
                mode = options["mode"]
                require(recorded == label and report["case_id"] == case["case_id"]
                        and report["order"] == order and report["total_budget"] == budget
                        and report["seed"] == seed and report["algorithms"] == list(options["algorithms"])
                        and report.get("mode", "independent") == mode
                        and report.get("policy") == options.get("policy")
                        and report.get("initial") == options.get("initial")
                        and report.get("rounds") == options.get("rounds")
                        and report["version"] == {"independent": "0.1", "relay": "0.2", "adaptive": "0.3"}[mode],
                        "mismatched configuration")
                if mode == "adaptive":
                    audit(case, report)
                    stages += len(report["stages"])
                    accepted += len(report["accepted_path"])
                else:
                    replay(case, report)
                count += 1
                row[label] = report["after"]["weighted_hpwl"]
                row[label + "_used"] = report["evaluated"]
                row[label + "_elapsed_ms"] = report["elapsed_seconds"] * 1000
                if label == "adaptive":
                    row["adaptive_move_used"] = report["evaluations_by_algorithm"][PAIR[0]]
                    row["adaptive_steps"] = len(report["stages"])
                    if not pilot:
                        row["first_probe"] = report["probe_order"][0]
            rows.append(row)
        require(not stream.read().strip(), "unexpected extra records")
    labels = list(dict(configurations(40, pilot)))
    fields = [k for k in rows[0] if not k.endswith("_elapsed_ms")]
    require(all(k in fields and k + "_used" in fields for k in labels), "missing comparison column")
    dest = OUT / ("pilot-check.csv" if pilot else "summary.csv")
    with dest.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"Verified {len(rows)} groups, {count} reports, {stages} online decisions, {accepted} accepted")
    compare(rows, labels)
    if not pilot:
        print("Six validation layouts only")
        compare([row for row in rows if row["case"].startswith("validation_")], labels)


if __name__ == "__main__":
    verify(parse_pilot())
