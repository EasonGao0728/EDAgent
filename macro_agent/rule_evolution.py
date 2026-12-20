"""Learn one conditional rewrite from paid, frozen-parent trials."""
from __future__ import annotations

from itertools import combinations, product
from math import isfinite
from statistics import mean
from time import perf_counter

from .adapters.toy import validate_case
from .common import digest
from .evaluator import evaluate
from .geometry import hpwl
from .placement_rules import FIELDS, PREDICATES, constant, rank, ranked, validate_rule, validate_scoring


def trial(case, rule, budget=8, seed=7, targets=None):
    """Score a single snapshot. No new action can spend a second budget on an improved child."""
    start = perf_counter()
    parent = validate_case(case)
    scope = sorted(m["id"] for m in parent["macros"] if not m["fixed"]) if targets is None else list(targets)
    actions, generated = ranked(parent, scope, rule, seed, budget)
    return _measure(parent, scope, actions, generated, budget, seed, start,
                    rule=validate_scoring(rule), rule_hash=digest(rule))


def _measure(parent, scope, actions, generated, budget, seed, start, **method):
    """Charge one host evaluation per action, including unsuccessful trials."""
    if len(actions) > budget:
        raise ValueError("trial exceeds budget")
    before = best = hpwl(parent)
    if not isfinite(before):
        raise ValueError("non-finite initial score")
    selected = parent
    records = []
    for row, batch in actions:
        candidate, receipt = evaluate(parent, batch, scope)
        outcome = dict(features=row, batch=batch, legal=receipt["legal"])
        if receipt["legal"]:
            score = receipt["after"]["weighted_hpwl"]
            if not isfinite(score):
                raise ValueError("non-finite candidate score")
            outcome.update(after=score, state_id=receipt["state_id"])
            if receipt["improved"] and score < best:
                selected, best = candidate, score
        else:
            outcome["error"] = receipt["error"]
        records.append(outcome)
    return selected, dict(case=parent["case_id"], parent=digest(parent), targets=scope,
                          **method, budget=budget, seed=seed,
                          generated=generated, evaluated=len(records), records=records, state_id=digest(selected),
                          before=before, after=best, gain=(before - best) / before if before else 0.0,
                          elapsed_seconds=perf_counter() - start)


def _preferences(reports):
    # Compare only observations from the same parent. All non-improving legal
    # actions tie at zero. Illegal moves lose to any legal action.
    for report in reports:
        for earlier, later in combinations(report["records"], 2):
            def utility(record):
                return max(0, report["before"] - record["after"]) if record["legal"] else -1
            a, b = utility(earlier), utility(later)
            if a != b:
                yield (earlier, later) if a > b else (later, earlier)


def evidence(reports, initial):
    """Only lossy comparisons and feature counts may be sent to a model."""
    pairs = list(_preferences(reports))
    regressions = [(good, bad) for good, bad in pairs
                   if rank(initial, good["features"]) > rank(initial, bad["features"])]
    counts = {}
    for key in PREDICATES[1:]:
        counts[key] = dict(
            better_only=sum(g["features"][key] and not b["features"][key] for g, b in regressions),
            worse_only=sum(b["features"][key] and not g["features"][key] for g, b in regressions))
    return dict(comparisons=len(pairs), inversions=len(regressions), features=counts,
                illegal=sum(not t["legal"] for r in reports for t in r["records"]),
                evaluated=sum(r["evaluated"] for r in reports))


def _feedback(reports, initial, probes):
    initial = validate_rule(initial)
    if any(r["rule"] != initial or r["rule_hash"] != digest(initial) for r in reports):
        raise ValueError("training rule mismatch")
    feedback = evidence(reports, initial)
    # Failures can occur below the fused cutoff. Use observations already
    # paid for by single-rule controls on training snapshots only.
    allowed = {r["parent"] for r in reports}
    if any(p["parent"] not in allowed or p["rule"] not in (constant("centroid"), constant("pair"))
           for p in probes):
        raise ValueError("probe outside the training split")
    failures = [a["features"] for report in [*reports, *probes] for a in report["records"] if not a["legal"]]
    feedback["unsafe"] = {key: sum(f[key] for f in failures) for key in PREDICATES[1:]}
    feedback["probe_evaluated"] = sum(p["evaluated"] for p in probes)
    feedback["failure_count"] = len(failures)
    return feedback, failures


def synthesize(reports, initial, probes=()):
    """Enumerate one-branch programs. Penalize regressions on already correct pairs."""
    feedback, failures = _feedback(reports, initial, probes)
    if not feedback["inversions"] and not failures:
        return initial, dict(feedback=feedback, searched=0, remaining=0)
    pairs = [(good["features"], bad["features"]) for good, bad in _preferences(reports)]
    best = initial
    unhandled = sum(not rank(initial, row)[0] for row in failures)
    loss, searched = (unhandled, feedback["inversions"]), 0
    for key, yes, no in product(PREDICATES[1:], FIELDS["use"], FIELDS["otherwise"]):
        if yes == no or not (feedback["unsafe"][key] or any(x[key] != y[key] for x, y in pairs)):
            continue
        candidate = dict(when=key, use=yes, otherwise=no)
        mistakes = sum(rank(candidate, x) > rank(candidate, y) for x, y in pairs)
        searched += 1
        uncovered = len(failures) - (feedback["unsafe"][key] if yes == "defer" else 0)
        if (uncovered, mistakes) < loss:
            best, loss = candidate, (uncovered, mistakes)
    return best, dict(feedback=feedback, searched=searched, remaining=loss[1], uncovered=loss[0])


def compare_on_validation(cases, initial, proposal, budgets=(1, 4, 8), seed=7):
    """Freeze the proposed program before validation. Keep the original on ties."""
    if not cases or not budgets:
        raise ValueError("empty validation cohort")
    rows = []
    for case, budget in product(cases, budgets):
        _, reference = trial(case, initial, budget, seed)
        _, revised = trial(case, proposal, budget, seed)
        rows.append(dict(parent=reference["parent"], budget=budget,
                         baseline=reference["gain"], revised=revised["gain"],
                         evaluated=reference["evaluated"] + revised["evaluated"],
                         failures=[sum(not a["legal"] for a in r["records"]) for r in (reference, revised)]))
    delta = mean(row["revised"] - row["baseline"] for row in rows)
    fewer_errors = sum(r["failures"][1] - r["failures"][0] for r in rows) <= 0
    accept = delta > 1e-12 and fewer_errors
    return (proposal if accept else initial), dict(accepted=accept, delta=delta, rows=rows)


def evolve(training, validation, seed=7, initial=None, generate=None):
    """No holdout parameter by design. One fusion and at most one feedback rewrite."""
    if not training or not validation:
        raise ValueError("both training and validation inputs are required")
    fingerprints = [digest({k: v for k, v in validate_case(case).items() if k not in ("case_id", "description")})
                    for case in [*training, *validation]]
    if len(set(fingerprints)) != len(fingerprints):
        raise ValueError("duplicate snapshot across splits")
    initial = validate_rule(initial if initial is not None else constant("mean"))
    reports = [trial(case, initial, 8, seed)[1] for case in training]
    probes = [trial(case, constant(score), 8, seed)[1]
              for case, score in product(training, ("centroid", "pair"))]
    if generate is None:
        proposed, search = synthesize(reports, initial, probes)
    else:
        feedback, failures = _feedback(reports, initial, probes)
        revise = bool(feedback["inversions"] or failures)
        proposed = validate_rule(generate(initial, feedback)) if revise else initial
        search = dict(feedback=feedback, searched=int(revise), remaining=evidence(reports, proposed)["inversions"])
    selected, validation_report = compare_on_validation(validation, initial, proposed, seed=seed)
    return dict(schema="placement_rule_v1", seed=seed, initial=initial, proposed=proposed,
                training=reports, controls=probes, search=search, validation=validation_report,
                selected=selected, selected_hash=digest(selected), cross_design_certified=False)
