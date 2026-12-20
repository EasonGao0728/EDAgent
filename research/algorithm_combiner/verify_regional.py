"""Independent checks of region membership, coupling, actions and full-layout decisions."""
import csv
import gzip
from itertools import combinations
from math import isclose, isfinite
from pathlib import Path
from statistics import mean, median
import sys

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from macro_agent.common import digest, loads
from macro_agent.evaluator import evaluate
from macro_agent.geometry import hpwl, legality, metrics
from research.algorithm_combiner.regional_experiment import CONFIGS, DEMO, OUT, PAIR, matrix
from research.algorithm_combiner.verify_adaptive import audit, require
from research.algorithm_combiner.verify_relay import replay


def check_partition(case, report):
    movable = sorted(m["id"] for m in case["macros"] if not m["fixed"])
    regions = report["regions"]
    require(sorted(k for group in regions.values() for k in group) == movable, "region coverage")
    require(all(0 < len(group) <= report["region_size"] for group in regions.values()), "region size")
    owner = {k: region for region, members in regions.items() for k in members}
    links, weights = {}, {}
    for net in case["nets"]:
        for a, b in combinations(sorted(set(net["nodes"]) & owner.keys()), 2):
            pair = tuple(sorted([owner[a], owner[b]]))
            if pair[0] != pair[1]:
                links.setdefault(pair, set()).add((a, b))
                weights[pair] = weights.get(pair, 0) + net["weight"] / (len(net["nodes"]) - 1)
    recorded = report["couplings"]
    require(len(recorded) == len(links) and {tuple(c["regions"]) for c in recorded} == set(links),
            "coupling coverage")
    for item in recorded:
        pair = tuple(item["regions"])
        require(item["endpoints"] == [list(p) for p in sorted(links[pair])]
                and isclose(item["strength"], weights[pair]), "coupling strength or endpoints")
    return owner, links


def check_action(current, trial, targets, endpoints):
    moves, name = trial["moves"], trial["algorithm"]
    keys = [m["macro_id"] for m in moves]
    require(set(keys) <= targets and len(set(keys)) == len(keys), "out-of-scope move")
    if endpoints:
        require(tuple(sorted(keys)) in endpoints, "unlinked endpoints")
    positions = {m["id"]: (m["x"], m["y"]) for m in current["macros"]}
    new = [(m["x"], m["y"]) for m in moves]
    old = [positions[k] for k in keys]
    if name == "swap_v1":
        require(len(moves) == 2 and new == old[::-1], "invalid swap")
    else:
        require(name == "neighbor_v1" and len(moves) == (2 if endpoints else 1), "invalid translation")
        step = 5 * current["grid"]
        require(any(all(x + dx == xx and y + dy == yy for (x, y), (xx, yy) in zip(old, new))
                    for dx, dy in [(step, 0), (-step, 0), (0, step), (0, -step), (step, step), (-step, -step)]),
                "inconsistent offsets")
    require(all(set(m) == {"macro_id", "x", "y"} for m in moves), "unexpected move fields")


def projected_gain(case, moves):
    """Independent before/after clique distances without the scheduler's cache or correction."""
    points = {m["id"]: (m["x"] + m["width"] / 2, m["y"] + m["height"] / 2) for m in case["macros"]}
    points.update({p["id"]: (p["x"], p["y"]) for p in case["ports"]})
    after = points.copy()
    macros = {m["id"]: m for m in case["macros"]}
    for move in moves:
        key = move["macro_id"]
        after[key] = move["x"] + macros[key]["width"] / 2, move["y"] + macros[key]["height"] / 2
    gain = 0.0
    for net in case["nets"]:
        delta = sum(abs(points[a][axis] - points[b][axis]) - abs(after[a][axis] - after[b][axis])
                    for a, b in combinations(net["nodes"], 2) for axis in (0, 1))
        gain += delta * net["weight"] / (len(net["nodes"]) - 1)
    return gain


def check_projection(current, stage):
    require(len(stage["attempts"]) == 1, "gain requires one trial")
    saving = projected_gain(current, stage["attempts"][0]["moves"])
    gain = stage["projected_gain"]
    require(gain > 1e-9 and isclose(gain, saving, abs_tol=1e-9), "incorrect projected gain")
    if stage["regions"]:
        heads = [stage["best_local_gain"], stage["best_joint_gain"]]
        require(all(h is None or (isfinite(h) and h > 1e-9) for h in heads), "invalid gain forecast")
        require(heads[len(stage["regions"]) - 1] == gain == max(h or 0 for h in heads), "wrong queue winner")


def audit_regions(case, report):
    owner, links = check_partition(case, report)
    current, left = case, report["total_budget"]
    ranked = report.get("region_policy") in ("gain", "eager_gain")
    require(report["version"] == ("0.4.1" if ranked else "0.4") and report["before"] == metrics(current)
            and report["parent_state_id"] == digest(current), "bad initial layout")
    used = dict.fromkeys(report["algorithms"], 0)
    path, paid, visited = [], set(), set()
    rejected = joint = previous_round = 0
    limit = (left // 3 if report["global_swaps"] and len(report["regions"]) > 1
             and "swap_v1" in report["algorithms"] else 0)
    global_used = failed_swaps = 0
    if ranked:
        require(report["order"] == "guided", "invalid gain order")
        n = len(owner)
        pairs = sum(map(len, links.values())) if report["coordinate"] else 0
        local_count = 6 * n if "neighbor_v1" in used else 0
        joint_count = 6 * pairs if "neighbor_v1" in used else 0
        if "swap_v1" in used:
            joint_count += pairs
            local_count += sum(len(g) * (len(g) - 1) // 2 for g in report["regions"].values())
        global_count = n * (n - 1) // 2
        # A heap is rebuilt on entry to a phase and after each accepted edit
        # if that phase still has budget. Misses reuse the previous heap.
        generated = global_count if limit else 0
        local_parents, joint_parents = set(), set()
        rule = report["joint_rule"]
    for stage in report["stages"]:
        scope = tuple(stage["regions"])
        require(stage["phase"] == {0: "global", 1: "local", 2: "joint"}.get(len(scope)), "wrong phase")
        if scope:
            require(stage["round"] in (previous_round, previous_round + 1) and stage["round"] > 0
                    and (stage["round"], scope) not in visited, "duplicate region visit or bad pass")
            require((len(scope) == 1 and scope[0] in report["regions"]) or
                    (report["coordinate"] and scope in links), "unavailable scope")
        else:
            require(previous_round == stage["round"] == 0 and failed_swaps < 2 and global_used < limit
                    and [t["algorithm"] for t in stage["attempts"]] == ["swap_v1"], "invalid global swap")
            global_used += 1
        previous_round = stage["round"]
        visited.add((previous_round, scope))
        if ranked:
            check_projection(current, stage)
            if scope:
                local_parents.add(stage["parent_state_id"])
                if rule == "compete" or len(scope) == 2:
                    joint_parents.add(stage["parent_state_id"])
                if rule == "local_first":
                    require(stage["best_joint_gain" if len(scope) == 1 else "best_local_gain"] is None,
                            "unexpected competing offer")
        targets = {k for k, group in owner.items() if not scope or group in scope}
        internal = [net for net in current["nets"] if targets.intersection(net["nodes"])
                    and not ((set(net["nodes"]) & owner.keys()) - targets)] if scope else current["nets"]
        inside = hpwl({**current, "nets": internal})
        require(stage["parent_state_id"] == digest(current) and inside == stage["internal_before"]
                and stage["before_weighted_hpwl"] == hpwl(current), "wrong stage parent")
        attempts = stage["attempts"]
        order = [report["algorithms"].index(t["algorithm"]) for t in attempts]
        require(len(attempts) == stage["evaluated"] > 0 and order == sorted(set(order)), "invalid attempts")
        winner = best = None
        selected = current
        for trial in attempts:
            check_action(current, trial, targets, links.get(scope))
            batch = {"moves": trial["moves"]}
            key = digest(sorted(trial["moves"], key=lambda m: m["macro_id"])) if ranked else digest(batch)
            require(key not in paid, "repeated charge on unchanged layout")
            paid.add(key)
            used[trial["algorithm"]] += 1
            left -= 1
            candidate, receipt = evaluate(current, batch, targets)
            require(receipt["legal"] == trial["legal"], "incorrect legality")
            if not receipt["legal"]:
                require(trial["error"] == receipt["error"], "incorrect rejection reason")
                continue
            score = receipt["after"]["weighted_hpwl"]
            local = hpwl({**candidate, "nets": internal})
            local_only = local < inside - 1e-9 and not receipt["improved"]
            require(trial["weighted_hpwl"] == score and trial["state_id"] == receipt["state_id"]
                    and trial["internal_hpwl"] == local and trial["local_only"] == local_only, "bad measurement")
            rejected += local_only
            rank = (score, len(batch["moves"]), receipt["state_id"])
            if receipt["improved"] and (best is None or rank < best):
                best, winner, selected = rank, trial["algorithm"], candidate
        if winner:
            paid.clear()
            path.append(winner)
            joint += len(scope) == 2
            if ranked and left:
                if not scope and global_used < limit:
                    generated += global_count
        if not scope:
            failed_swaps = 0 if winner else failed_swaps + 1
        current = selected
        require(stage["winner"] == winner and digest(current) == stage["state_id"]
                and hpwl(current) == stage["after_weighted_hpwl"], "wrong whole-layout decision")
        require(stage["remaining_budget"] == left >= 0, "incorrect budget")
    require(report["after"] == metrics(current) and not legality(current)
            and report["state_id"] == digest(current) and report["accepted_path"] == path
            and report["joint_accepted"] == joint and report["local_only_rejected"] == rejected,
            "incorrect final result")
    require(report["global_limit"] == limit and report["global_used"] == global_used, "global budget")
    if ranked:
        available = report["total_budget"] - global_used
        expected = "local_first" if report["region_policy"] == "gain" and available > n else "compete"
        require(rule == (expected if available else None), "incorrect joint rule")
        if left:
            local_parents.add(report["state_id"])
            joint_parents.add(report["state_id"])
        generated += local_count * len(local_parents) + joint_count * len(joint_parents)
        require(report["generated"] == generated and
                report["joint_evaluated"] == sum(s["phase"] == "joint" for s in report["stages"]),
                "incorrect proposal counts")
    early = ("no_projected_gain",) if ranked else ("no_candidates", "no_improvement")
    require(report["evaluations_by_algorithm"] == used and report["evaluated"] == sum(used.values())
            and report["unused_budget"] == left and report["stop_reason"] in
            (("evaluation_budget",) if left == 0 else early), "incorrect totals")


def verify():
    rows = []
    trials = 0
    with gzip.open(OUT / "reports.jsonl.gz", "rt", encoding="utf-8") as stream:
        for case, budget, seed in matrix():
            row = dict(case=case["case_id"], budget=budget, seed=seed, baseline=hpwl(case))
            for label, options in CONFIGS.items():
                key, r = loads(stream.readline())
                require(label == key and r["case_id"] == row["case"] and r["total_budget"] == budget
                        and r["order"] == "guided" and r["seed"] == seed and r["mode"] == options["mode"]
                        and r["algorithms"] == list(options.get("algorithms", PAIR)), "wrong experiment")
                if r["mode"] == "regional":
                    require(r["coordinate"] == options.get("coordinate", True), "wrong coordination setting")
                    require(r["global_swaps"] == options.get("global_swaps", True), "wrong initial pass")
                    audit_regions(case, r)
                    trials += r["evaluated"]
                elif r["mode"] == "adaptive":
                    require(r["policy"] == options.get("policy", "adaptive") and r["initial"] == "preview",
                            "wrong adaptive policy")
                    audit(case, r)
                else:
                    require(r["rounds"] == 2, "wrong number of rounds")
                    replay(case, r)
                row[label] = r["after"]["weighted_hpwl"]
                row[label + "_used"] = r["evaluated"]
                row[label + "_ms"] = r["elapsed_seconds"] * 1000
                if label == "regional":
                    row.update(regions=len(r["regions"]), links=len(r["couplings"]), global_used=r["global_used"],
                               joint_accepted=r["joint_accepted"], local_only_rejected=r["local_only_rejected"])
            rows.append(row)
        require(not stream.read().strip(), "extra records")
    with (OUT / "summary.csv").open("w", encoding="utf-8", newline="") as stream:
        fields = [k for k in rows[0] if not k.endswith("_ms")]
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"Verified {len(rows)} groups, {len(rows) * len(CONFIGS)} runs, {trials} regional trials")
    print("Other 42 cases. Mean gain %, average spent, median ms, regional wins/ties/losses")
    compare([r for r in rows if r["case"] not in DEMO and not r["case"].startswith("check_")])
    print("Final 12 cases")
    compare([r for r in rows if r["case"].startswith("check_")])


def compare(comparisons):
    for label in CONFIGS:
        diff = [r[label] - r["regional"] for r in comparisons]
        print(label, round(mean(100 * (1 - r[label] / r["baseline"]) for r in comparisons), 3),
              round(mean(r[label + "_used"] for r in comparisons), 2),
              round(median(r[label + "_ms"] for r in comparisons), 3),
              sum(x > 0 for x in diff), diff.count(0), sum(x < 0 for x in diff))


if __name__ == "__main__":
    verify()
