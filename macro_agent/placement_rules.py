"""Small placement scoring language. Only validated data crosses the generator boundary."""
from __future__ import annotations

import inspect
from math import fsum, isfinite
from random import Random

from .algorithm_combiner import _build_priority
from .common import digest
from .dsh_host import _neighbor_offsets, candidates
from .geometry import rect_overlap
from .regional_gain import Projection, _destinations, _distance, _neighbors
from .synthesis import check_code

PREDICATES = ("always", "tight", "fixed_risk", "fanout", "swap", "opposed", "shared", "overshoot")
SCORES = ("centroid", "pair", "mean", "minimum", "per_macro", "defer")
FIELDS = {"when": PREDICATES, "use": SCORES, "otherwise": SCORES[:-1]}
RULE_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {k: {"type": "string", "enum": list(v)} for k, v in FIELDS.items()},
    "required": list(FIELDS),
}


def validate_rule(rule):
    if (type(rule) is not dict or set(rule) != set(FIELDS)
            or any(type(rule[k]) is not str or rule[k] not in values for k, values in FIELDS.items())):
        raise ValueError("unsupported placement rule")
    if (rule["when"] == "always") != (rule["use"] == rule["otherwise"]):
        raise ValueError("conditional branches must differ and constants must be canonical")
    return {k: rule[k] for k in FIELDS}


def constant(score):
    return validate_rule(dict(when="always", use=score, otherwise=score))


def features(case, targets, rng):
    """Compute estimates on the frozen parent. Retain every proposal for host accounting."""
    lookup = {m["id"]: m for m in case["macros"]}
    graph = _neighbors(case)
    # Python 3.12 changed float sum(). Keep near-ties identical during training and replay.
    projection = Projection(case, graph, accumulate=fsum)
    centroid = _build_priority(case)
    many = {k for net in case["nets"] if len(net["nodes"]) > 3 for k in net["nodes"]}
    scope = {"grid": case["grid"], "macros": [lookup[k] for k in sorted(targets)]}
    # A one-grid clearance band is a risk flag. It can flag legal positions;
    # it never certifies legality, discards a proposal, or scores a layout.
    gap = case["min_spacing"] + case["grid"]
    core = case["core"]
    obstacles = case["blockages"] + [m for m in case["macros"] if m["fixed"]]
    n = len(targets)
    for tool, cap in (("neighbor_v1", 6 * n), ("swap_v1", n * (n - 1) // 2)):
        for batch in candidates(scope, tool, cap):
            keys = _destinations(batch)
            moved = {k for k, _, _ in keys}
            tight = fixed_risk = False
            for k, x, y in keys:
                box = dict(lookup[k], x=x, y=y)
                if any(rect_overlap(box, obstacle, case["min_spacing"]) for obstacle in obstacles):
                    fixed_risk = True
                if (x < core["x"] or y < core["y"] or x + box["width"] > core["x"] + core["width"]
                        or y + box["height"] > core["y"] + core["height"]
                        or any(rect_overlap(box, b, gap) for b in case["blockages"])
                        or any(key not in moved and rect_overlap(box, m, gap) for key, m in lookup.items())):
                    tight = True
            a, b = -centroid(batch), projection.gain(keys)
            if not all(isfinite(v) for v in (a, b, a + b)):
                raise ValueError("nonfinite placement estimate")
            swap = len(keys) == 2
            row = dict(centroid=a, pair=b, tight=tight, fixed_risk=fixed_risk, fanout=bool(moved & many), swap=swap,
                       opposed=(a > 0) != (b > 0), shared=swap and keys[1][0] in graph[keys[0][0]],
                       overshoot=a > 2 * max(b, 0), tie=rng.random())
            yield row, batch


def rank(rule, row):
    """Lower tuple wins. 'defer' moves an action behind all non-deferred ones."""
    test = rule["when"]
    name = rule["use"] if test == "always" or row[test] else rule["otherwise"]
    a, b = row["centroid"], row["pair"]
    avg = (a + b) / 2
    value = {"centroid": a, "pair": b, "mean": avg, "minimum": min(a, b),
             "per_macro": avg / (2 if row["swap"] else 1), "defer": avg}[name]
    return name == "defer", -value, row["tie"]


def ranked(case, targets, rule, seed, budget):
    rule = validate_rule(rule)
    if type(budget) is not int or not 0 <= budget <= 8 or type(seed) is not int:
        raise ValueError("expected integer seed and budget in 0..8")
    movable = {m["id"] for m in case["macros"] if not m["fixed"]}
    if not set(targets) <= movable or len(set(targets)) != len(targets) or len(targets) > 100:
        raise ValueError("invalid target scope")
    if not budget:
        return [], 0
    rows = list(features(case, targets, Random(seed)))
    rows.sort(key=lambda item: rank(rule, item[0]))
    return rows[:budget], len(rows)


def compile_operator(rule):
    """Build propose_moves_v1 from the same trusted kernels used for offline ranking.

    Never execute this text in the host. Algorithm Agent runs the operator only in
    its existing AppContainer. The model can supply three enum values, no source.
    """
    rule = validate_rule(rule)
    helpers = (_neighbor_offsets, candidates, rect_overlap, _distance, _destinations, _neighbors,
               Projection, _build_priority, features, rank)
    code = "from collections import defaultdict\nfrom math import fsum, isfinite\n\n"
    code += "\n".join(inspect.getsource(obj) for obj in helpers)
    code += f"""
def propose_moves(context, budget, rng):
    rule = {rule!r}
    case = context.summary()
    case.update(macros=context.macros(), nets=context.nets(), ports=context.ports())
    rows = list(features(case, budget['target_macro_ids'], rng))
    rows.sort(key=lambda item: rank(rule, item[0]))
    return [batch for _, batch in rows[:budget['max_candidates']]]
"""
    result = {"source": code, "description": "Frozen placement scoring rule " + digest(rule)}
    _, sha = check_code(result)
    return result, sha
