"""Host-owned iterative refinement with one budget across all accepted parents."""
from math import isfinite
from time import perf_counter

from .adapters.toy import validate_case
from .common import digest
from .evaluator import evaluate
from .geometry import hpwl
from .placement_rules import ranked, validate_scoring


def walk(initial, before, rule, budget, seed, targets, *, width, view, measure):
    """Rank once per parent. Pay for each attempt and discard stale queues on acceptance.

    view returns the ranking geometry. measure constructs and checks a fresh candidate
    and returns (layout, measured score, error). Only the host supplies these callbacks.
    """
    rule = validate_scoring(rule)
    if type(width) is not int or not 1 <= width <= 8:
        raise ValueError("expected width in 1..8")
    if type(budget) is not int or not 0 <= budget <= 8 or type(seed) is not int:
        raise ValueError("expected integer seed and budget in 0..8")
    if not isfinite(before):
        raise ValueError("nonfinite initial score")
    current, score, remaining = initial, before, budget
    stages = []
    if not remaining:
        ranked(view(initial), targets, rule, seed, 0)  # validate scope even on an empty run
    while remaining:
        queue, generated = ranked(view(current), targets, rule, seed, remaining)
        if not queue:
            break
        stage = dict(parent=digest(current), before=score, generated=generated, records=[], winner=None)
        for offset in range(0, len(queue), width):
            best, best_score = current, score
            for features, batch in queue[offset:offset + width]:
                remaining -= 1
                candidate, value, error = measure(current, batch)
                item = dict(features=features, batch=batch, legal=error is None)
                if error is not None:
                    item["error"] = error
                else:
                    if not isfinite(value):
                        raise ValueError("nonfinite candidate score")
                    item.update(after=value, state_id=digest(candidate))
                    if value < score - 1e-9 and value < best_score:
                        best, best_score = candidate, value
                        stage["winner"] = len(stage["records"])
                stage["records"].append(item)
            if stage["winner"] is not None:
                current, score = best, best_score
                break
        stage.update(state_id=digest(current), after=score, remaining=remaining)
        stages.append(stage)
        if stage["winner"] is None:
            break

    return current, dict(version="0.4", mode="iterative", parent=digest(initial), state_id=digest(current),
                         rule=rule, rule_hash=digest(rule), seed=seed, targets=targets, width=width,
                         budget=budget, evaluated=budget - remaining, unused=remaining, stages=stages,
                         generated=sum(s["generated"] for s in stages),
                         accepted=sum(s["winner"] is not None for s in stages),
                         stop_reason="budget" if not remaining else "no_candidates",
                         before=before, after=score, gain=(before - score) / before if before else 0.0)


def refine(case, rule, budget=8, seed=7, targets=None, *, width=1):
    """Optimize a copy of a teaching snapshot. Never interpret supplied Python."""
    start = perf_counter()
    parent = validate_case(case)
    scope = sorted(m["id"] for m in parent["macros"] if not m["fixed"]) if targets is None else list(targets)

    def measure(current, batch):
        candidate, receipt = evaluate(current, batch, scope)
        if not receipt["legal"]:
            return None, None, receipt["error"]
        return candidate, receipt["after"]["weighted_hpwl"], None

    result, report = walk(parent, hpwl(parent), rule, budget, seed, scope, width=width,
                          view=lambda state: state, measure=measure)
    report.update(case=parent["case_id"], metric="weighted_macro_center_hpwl",
                  elapsed_seconds=perf_counter() - start)
    return result, report
