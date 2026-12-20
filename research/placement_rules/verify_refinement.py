"""Replay paid actions and parent changes without using the iterative driver."""
from math import isfinite

from macro_agent.common import digest
from macro_agent.evaluator import evaluate
from macro_agent.geometry import hpwl, legality
from macro_agent.placement_rules import ranked
from research.placement_rules.experiment import require


def replay_path(case, rule, cap, seed, width, report, *, check_queue=None, targets=None):
    scope = sorted(m["id"] for m in case["macros"] if not m["fixed"]) if targets is None else list(targets)
    current, remaining = case, cap
    accepted = generated = 0
    stages = report["stages"]
    for step, stage in enumerate(stages):
        require(remaining > 0 and stage["parent"] == digest(current) and stage["before"] == hpwl(current),
                "incorrect parent or budget")
        queue, count = ranked(current, scope, rule, seed, remaining)
        generated += count
        require(queue and count == stage["generated"], "incorrect proposal count")
        if check_queue is not None:
            check_queue(current, scope, remaining, [batch for _, batch in queue])
        records = stage["records"]
        require(0 < len(records) <= len(queue), "incorrect charged prefix")
        improvements = []
        for i, record in enumerate(records):
            features, batch = queue[i]
            candidate, receipt = evaluate(current, batch, scope)
            expected = dict(features=features, batch=batch, legal=receipt["legal"])
            if receipt["legal"]:
                score = hpwl(candidate)
                expected.update(after=score, state_id=digest(candidate))
                if score < hpwl(current) - 1e-9:
                    improvements.append((score, i, candidate))
            else:
                expected["error"] = receipt["error"]
            require(digest(record) == digest(expected), "wrong proposal, features or measurement")

        if improvements:
            # The first improving index fixes the last payable batch on this parent.
            end = (improvements[0][1] // width + 1) * width
            require(len(records) == min(end, len(queue)), "incorrect refresh point")
            _, index, current = min(improvements, key=lambda x: (x[0], x[1]))
            require(type(stage["winner"]) is int and stage["winner"] == index, "wrong retained action")
            accepted += 1
        else:
            require(len(records) == len(queue) and stage["winner"] is None and step + 1 == len(stages),
                    "incomplete or repeated queue")
        remaining -= len(records)
        require(stage["state_id"] == digest(current) and not legality(current)
                and stage["after"] == hpwl(current) and stage["remaining"] == remaining, "bad retained state")
    if remaining and (not stages or stages[-1]["winner"] is not None):
        require(not ranked(current, scope, rule, seed, remaining)[0], "unspent budget")
    elapsed = report["elapsed_seconds"]
    require(type(elapsed) in (float, int) and isfinite(elapsed) and elapsed >= 0, "invalid time")
    before, after = hpwl(case), hpwl(current)
    expected = dict(version="0.4", mode="iterative", case=case["case_id"], metric="weighted_macro_center_hpwl",
                    parent=digest(case), state_id=digest(current), rule=rule, rule_hash=digest(rule),
                    seed=seed, targets=scope, width=width, budget=cap, evaluated=cap - remaining,
                    unused=remaining, generated=generated, accepted=accepted, elapsed_seconds=elapsed,
                    stop_reason="budget" if remaining == 0 else "no_candidates",
                    before=before, after=after, gain=(before - after) / before if before else 0.0)
    require(digest({k: v for k, v in report.items() if k != "stages"}) == digest(expected), "bad path summary")
    return current
