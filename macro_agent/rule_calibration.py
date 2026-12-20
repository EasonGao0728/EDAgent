"""Learn shared-net corrections from at most eight distinct paid probes per snapshot."""
from collections import Counter
from itertools import product
from math import fsum
from random import Random
from statistics import mean
from time import perf_counter

from .adapters.toy import validate_case
from .common import digest
from .placement_rules import validate_scoring
from .rule_distillation import check_splits
from .rule_evolution import _measure, trial
from .shared_nets import shared_features, shared_rank

CAPS = (1, 2, 4, 8)
GRID = tuple(dict(two_pin=a, multi_pin=b) for a, b in product(range(5), repeat=2))
INTERVAL = dict(move=4, swap=4, shared=4)


def _probe(case, seed, random_probe):
    start = perf_counter()
    parent = validate_case(case)
    targets = sorted(m["id"] for m in parent["macros"] if not m["fixed"])
    actions = list(shared_features(parent, targets, Random(seed)))
    # Index the union of top-eight proposals. All rules share one enumeration
    # and tie sequence. There are no outcome reads before the sample is frozen.
    votes = Counter()
    for rule in GRID:
        order = sorted(range(len(actions)), key=lambda i: shared_rank(rule, actions[i][0]))
        for rank, i in enumerate(order[:8]):
            votes[i] += sum(rank < k for k in CAPS)
    if random_probe:
        population = sorted(votes)
        ids = Random(f"{seed}/{digest(parent)}").sample(population, min(len(population), 8))
    else:
        ids = sorted(votes, key=lambda i: (-votes[i], i))[:8]
    sample = [actions[i] for i in ids]
    return _measure(parent, targets, sample, len(actions), 8, seed, start,
                    sampler="random" if random_probe else "prefix_votes", pool=len(votes))[1]


def _gain(before, records):
    best = min((r["after"] for r in records if r["legal"]), default=before)
    return (before - best) / before if before and best < before - 1e-9 else 0.0


def _loss(rule, reports):
    """Compare only measured actions. Break prefix-regret ties with normalized gain error."""
    regret, errors = [], []
    for report in reports:
        before = report["before"]
        ranked = sorted(report["records"], key=lambda r: shared_rank(rule, r["features"]))
        for cap in CAPS:
            regret.append(report["gain"] - _gain(before, ranked[:cap]))
        residuals = [abs(-shared_rank(rule, r["features"])[1] - (before - r["after"]))
                     for r in ranked if r["legal"]]
        errors.append(fsum(residuals) / len(residuals) / before if residuals and before else 0.0)
    return dict(rule=rule, regret=mean(regret), error=mean(errors))


def gate_passes(delta, interval_delta, illegal):
    return delta > 1e-12 and interval_delta >= -1e-12 and illegal[2] <= min(illegal[:2])


def _validate(validation, initial, proposal, seed):
    rows, cost = [], 0
    for case in validation:
        # The prefix is independent of the cap. Measure it once per method,
        # and use the eight receipts to reconstruct each smaller budget.
        checks = [trial(case, rule, 8, seed)[1] for rule in (initial, INTERVAL, proposal)]
        cost += sum(r["evaluated"] for r in checks)
        rows.append(dict(parent=checks[0]["parent"],
                         gains=[[_gain(r["before"], r["records"][:k]) for k in CAPS] for r in checks],
                         illegal=[sum(not a["legal"] for a in r["records"]) for r in checks]))
    illegal = [sum(row["illegal"][i] for row in rows) for i in range(3)]
    delta, interval_delta = [mean(a - b for row in rows for a, b in zip(row["gains"][2], row["gains"][i]))
                             for i in (0, 1)]
    return dict(accepted=gate_passes(delta, interval_delta, illegal), delta=delta,
                interval_delta=interval_delta, illegal=illegal, comparisons=len(rows) * len(CAPS),
                evaluated=cost, rows=rows)


def calibrate(training, validation, initial, *, seed=7, random_probe=False):
    check_splits(training, validation)
    initial = validate_scoring(initial)
    if "move" not in initial or type(seed) is not int or type(random_probe) is not bool:
        raise ValueError("expected a V0.2 baseline, integer seed and boolean sampler")
    reports = [_probe(case, seed, random_probe) for case in training]
    scores = [_loss(rule, reports) for rule in GRID]
    # Grid order gives the weakest correction priority on exact ties.
    proposal = min(scores, key=lambda s: (s["regret"], s["error"]))["rule"]
    gate = _validate(validation, initial, proposal, seed)
    selected = proposal if gate["accepted"] else initial
    return dict(schema="placement_rule_v3", version="0.3", seed=seed, initial=initial, proposed=proposal,
                generator=reports[0]["sampler"], model_calls=0, training=reports, scores=scores,
                validation=gate, selected=selected, selected_hash=digest(selected),
                generation_evaluations=sum(r["evaluated"] for r in reports) + gate["evaluated"],
                cross_design_certified=False)
