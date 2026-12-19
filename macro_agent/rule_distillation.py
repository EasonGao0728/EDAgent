"""Bounded coordinate search on paid local placement trials, with one validation gate."""
from collections import Counter
from itertools import product
from random import Random

from .adapters.toy import validate_case
from .common import digest
from .placement_rules import ACTION_CLASSES, local_rank, validate_rule
from .rule_evolution import _preferences, compare_on_validation, trial

GUARDED = dict.fromkeys(ACTION_CLASSES, 0)
WIDTH = 4
MAX_ROUNDS = 3


def check_splits(*groups):
    seen = set()
    for cases in groups:
        if not cases:
            raise ValueError("empty split")
        for case in cases:
            snapshot = validate_case(case)
            key = digest({k: v for k, v in snapshot.items() if k not in ("case_id", "description")})
            if key in seen:
                raise ValueError("duplicate snapshot across splits")
            seen.add(key)


def _pool(reports):
    """A repeated measurement costs another call but contributes no extra vote."""
    parents = {}
    for report in reports:
        parent = parents.setdefault(report["parent"], dict(before=report["before"], actions={}))
        for record in report["records"]:
            key = digest(record["batch"])
            if parent["actions"].setdefault(key, record) != record:
                raise ValueError("inconsistent local trial")
    observations = [dict(before=p["before"], records=list(p["actions"].values())) for p in parents.values()]
    pairs = [(a["features"], b["features"]) for a, b in _preferences(observations)]
    return pairs, sum(len(p["records"]) for p in observations)


def _errors(rule, pairs):
    return [(a, b) for a, b in pairs if local_rank(rule, a) > local_rank(rule, b)]


def _round(training, seed, incumbent, reports, remaining, controls):
    pairs, count = _pool(reports)
    errors = _errors(incumbent, pairs)
    hits = Counter(key for a, b in errors for key in {a["action"], b["action"]})
    if controls is None:
        # Use the most frequently implicated action class once, in stable tie order.
        axis = max(remaining, key=lambda key: hits[key])
        if not hits[axis]:
            return None
        remaining.remove(axis)
        proposals = [dict(incumbent, **{axis: w}) for w in range(5) if w != incumbent[axis]]
    else:
        axis, proposals = None, controls
    calls = [trial(case, rule, 8, seed)[1] for rule, case in product(proposals, training)]
    reports.extend(calls)
    updated, unique = _pool(reports)
    # Re-score the incumbent too. A new prefix can expose missed actions.
    scores = [dict(rule=r, mistakes=len(_errors(r, updated))) for r in [incumbent, *proposals]]
    winner = min(scores, key=lambda s: s["mistakes"])
    return dict(axis=axis, feedback=dict(unique=count, comparisons=len(pairs), mistakes=len(errors),
                                        implicated={k: hits[k] for k in ACTION_CLASSES}),
                evaluated=sum(r["evaluated"] for r in calls), unique=unique, comparisons=len(updated),
                scores=scores, selected=winner["rule"], changed=winner["rule"] != incumbent)


def distill(training, validation, initial, seed=7, *, random_rounds=None):
    """Only training observations influence rewrites. The random arm samples without feedback."""
    check_splits(training, validation)
    initial = validate_rule(initial)
    if type(seed) is not int:
        raise ValueError("invalid seed")
    limit = MAX_ROUNDS if random_rounds is None else random_rounds
    if type(limit) is not int or not 0 <= limit <= MAX_ROUNDS:
        raise ValueError("invalid round limit")
    queue = None
    if random_rounds is not None:
        population = [dict(zip(ACTION_CLASSES, weights)) for weights in product(range(5), repeat=3) if any(weights)]
        queue = Random(seed).sample(population, WIDTH * limit)

    incumbent = GUARDED.copy()
    reports = [trial(case, incumbent, 8, seed)[1] for case in training]
    remaining = list(ACTION_CLASSES)
    history = []
    for i in range(limit):
        controls = None if queue is None else queue[i * WIDTH:(i + 1) * WIDTH]
        step = _round(training, seed, incumbent, reports, remaining, controls)
        if step is None:
            break
        history.append(step)
        incumbent = step["selected"]

    selected, gate = compare_on_validation(validation, initial, incumbent, seed=seed)
    cost = sum(r["evaluated"] for r in reports) + sum(r["evaluated"] for r in gate["rows"])
    return dict(schema="placement_rule_v2", version="0.2", seed=seed, initial=initial, proposed=incumbent,
                generator="local_feedback" if queue is None else "random_search", model_calls=0,
                rounds=history, training=reports, validation=gate, selected=selected, selected_hash=digest(selected),
                generation_evaluations=cost, cross_design_certified=False)
