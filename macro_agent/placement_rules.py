"""Small placement scoring language. Only validated data crosses the generator boundary."""
from __future__ import annotations

import inspect
from collections import defaultdict
from math import fsum, isfinite
from random import Random

from .algorithm_combiner import _build_priority
from .common import digest
from .dsh_host import _neighbor_offsets, candidates
from .geometry import rect_overlap
from .regional_gain import Projection, _destinations, _distance, _neighbors
from .shared_nets import _outside, _peer_bounds, shared_features, shared_rank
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


ACTION_CLASSES = ("move", "swap", "shared")
SHARED_FIELDS = ("two_pin", "multi_pin")


def validate_scoring(rule):
    """The original model protocol stays restricted to validate_rule's enums."""
    if type(rule) is not dict or set(rule) not in (set(ACTION_CLASSES), set(SHARED_FIELDS)):
        return validate_rule(rule)
    if any(type(value) is not int or not 0 <= value <= 4 for value in rule.values()):
        raise ValueError("expected integer interval weights in 0..4")
    return {key: rule[key] for key in (ACTION_CLASSES if "move" in rule else SHARED_FIELDS)}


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


def _peer_intervals(case):
    """Index frozen peer ranges once. A joint exchange is not two independent pulls."""
    points = {m["id"]: (m["x"] + m["width"] / 2, m["y"] + m["height"] / 2)
              for m in case["macros"]}
    points.update({p["id"]: (p["x"], p["y"]) for p in case["ports"]})
    ranges = defaultdict(list)
    for net in case["nets"]:
        nodes = frozenset(net["nodes"])
        for key in net["nodes"]:
            xs, ys = zip(*(points[k] for k in nodes if k != key))
            ranges[key].append((nodes, net["weight"], min(xs), max(xs), min(ys), max(ys)))

    def estimate(keys, boxes):
        moved = {k for k, _, _ in keys}
        terms = []
        for key, x, y in keys:
            a, b = points[key]
            u, v = x + boxes[key]["width"] / 2, y + boxes[key]["height"] / 2
            for nodes, weight, left, right, bottom, top in ranges[key]:
                if len(moved) == 2 and moved <= nodes:
                    # Approximate a shared net as unchanged. Unequal macro sizes
                    # can make this wrong, so the host still measures every trial.
                    continue
                old = max(left - a, a - right, 0) + max(bottom - b, b - top, 0)
                new = max(left - u, u - right, 0) + max(bottom - v, v - top, 0)
                terms.append(weight * (old - new))
        return fsum(terms)
    return estimate


def local_features(case, targets, rng):
    estimate = _peer_intervals(case)
    boxes = {m["id"]: m for m in case["macros"]}
    core, gap = case["core"], case["min_spacing"]
    for row, batch in features(case, targets, rng):
        keys = _destinations(batch)
        moved = {k for k, _, _ in keys}
        placed = []
        conflict = row["fixed_risk"]
        for key, x, y in keys:
            box = dict(boxes[key], x=x, y=y)
            # Both old locations are vacated before either destination is checked.
            if (x < core["x"] or y < core["y"] or x + box["width"] > core["x"] + core["width"]
                    or y + box["height"] > core["y"] + core["height"]
                    or any(k not in moved and rect_overlap(box, other, gap) for k, other in boxes.items())
                    or any(rect_overlap(box, other, gap) for other in placed)):
                conflict = True
            placed.append(box)
        action = "shared" if row["shared"] else "swap" if row["swap"] else "move"
        interval = estimate(keys, boxes)
        if not isfinite(interval):
            raise ValueError("nonfinite interval estimate")
        yield dict(row, action=action, interval=interval, conflict=conflict), batch


def local_rank(rule, row):
    fraction = rule[row["action"]] / 4
    value = (1 - fraction) * row["pair"] + fraction * row["interval"]
    return row["conflict"], -value, row["tie"]


def _kernels(rule):
    if "two_pin" in rule:
        return shared_features, shared_rank
    return (local_features, local_rank) if "move" in rule else (features, rank)


def ranked(case, targets, rule, seed, budget):
    rule = validate_scoring(rule)
    if type(budget) is not int or not 0 <= budget <= 8 or type(seed) is not int:
        raise ValueError("expected integer seed and budget in 0..8")
    movable = {m["id"] for m in case["macros"] if not m["fixed"]}
    if not set(targets) <= movable or len(set(targets)) != len(targets) or len(targets) > 100:
        raise ValueError("invalid target scope")
    if not budget:
        return [], 0
    extract, score = _kernels(rule)
    rows = list(extract(case, targets, Random(seed)))
    rows.sort(key=lambda item: score(rule, item[0]))
    return rows[:budget], len(rows)


def compile_operator(rule):
    """Build propose_moves_v1 from the same trusted kernels used for offline ranking.

    Never execute this text in the host. Algorithm Agent runs the operator only in
    its existing AppContainer. The model can supply three enum values, no source.
    """
    rule = validate_scoring(rule)
    extract, score = _kernels(rule)
    helpers = (_neighbor_offsets, candidates, rect_overlap, _distance)
    if extract is shared_features:
        helpers += (_peer_bounds, _outside, shared_features)
    else:
        helpers += (_destinations, _neighbors, Projection, _build_priority, features)
        if extract is local_features:
            helpers += (_peer_intervals, local_features)
    helpers += (score,)
    code = "from collections import defaultdict\nfrom math import fsum, isfinite\n\n"
    code += "\n".join(inspect.getsource(obj) for obj in helpers)
    code += f"""
def propose_moves(context, budget, rng):
    rule = {rule!r}
    case = context.summary()
    case.update(macros=context.macros(), nets=context.nets(), ports=context.ports())
    rows = list({extract.__name__}(case, budget['target_macro_ids'], rng))
    rows.sort(key=lambda item: {score.__name__}(rule, item[0]))
    return [batch for _, batch in rows[:budget['max_candidates']]]
"""
    result = {"source": code, "description": "Frozen placement scoring rule " + digest(rule)}
    _, sha = check_code(result)
    return result, sha
