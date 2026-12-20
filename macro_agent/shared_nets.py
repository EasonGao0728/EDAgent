"""Frozen-site estimates for simultaneous macro exchanges. No candidate layouts are built."""
from collections import defaultdict
from math import fsum, isfinite

from .dsh_host import candidates
from .geometry import rect_overlap
from .regional_gain import _distance


def _peer_bounds(case, points, targets):
    """Index each pin's peer box using the two extremes on each side, including ties."""
    index = defaultdict(list)
    for net in case["nets"]:
        nodes = frozenset(net["nodes"])
        xs, ys = [sorted((points[k][axis], k) for k in nodes) for axis in (0, 1)]
        for key in net["nodes"]:
            if key not in targets:
                continue
            bounds = (xs[1 if xs[0][1] == key else 0][0], xs[-2 if xs[-1][1] == key else -1][0],
                      ys[1 if ys[0][1] == key else 0][0], ys[-2 if ys[-1][1] == key else -1][0])
            index[key].append((nodes, net["weight"], bounds))
    return index


def _outside(point, bounds):
    x, y = point
    left, right, bottom, top = bounds
    return max(left - x, x - right, 0) + max(bottom - y, y - top, 0)


def shared_features(case, targets, rng):
    boxes = {m["id"]: m for m in case["macros"]}
    half = {k: (m["width"] / 2, m["height"] / 2) for k, m in boxes.items()}
    points = {k: (m["x"] + half[k][0], m["y"] + half[k][1]) for k, m in boxes.items()}
    points.update({p["id"]: (p["x"], p["y"]) for p in case["ports"]})
    index = _peer_bounds(case, points, set(targets))
    core, gap = case["core"], case["min_spacing"]
    scope = {"grid": case["grid"], "macros": [boxes[k] for k in sorted(targets)]}
    n = len(targets)
    for tool, cap in (("neighbor_v1", 6 * n), ("swap_v1", n * (n - 1) // 2)):
        for batch in candidates(scope, tool, cap):
            moves = batch["moves"]
            ids = [m["macro_id"] for m in moves]
            swap = len(ids) == 2
            dest = [(m["x"] + half[k][0], m["y"] + half[k][1]) for k, m in zip(ids, moves)]
            conflict = False
            placed, private, two, multi = [], [], [], []
            for i, (key, move) in enumerate(zip(ids, moves)):
                x, y = move["x"], move["y"]
                box = dict(boxes[key], x=x, y=y)
                if (x < core["x"] or y < core["y"] or x + box["width"] > core["x"] + core["width"]
                        or y + box["height"] > core["y"] + core["height"]
                        or any(rect_overlap(box, b, gap) for b in case["blockages"])
                        or any(k not in ids and rect_overlap(box, b, gap) for k, b in boxes.items())
                        or any(rect_overlap(box, b, gap) for b in placed)):
                    conflict = True
                placed.append(box)
                old = points[key]
                for nodes, weight, bounds in index[key]:
                    if not swap or ids[1 - i] not in nodes:
                        private.append(weight * (_outside(old, bounds) - _outside(dest[i], bounds)))
                    elif len(nodes) == 2:
                        if i == 0:
                            two.append(weight * (_distance(old, points[ids[1]]) - _distance(*dest)))
                    else:
                        # The other macro replaces us at this site. Approximate the two
                        # small center shifts independently against the frozen peers.
                        replacement = dest[1 - i]
                        multi.append(weight * (_outside(old, bounds) - _outside(replacement, bounds)))
            values = (fsum(private), fsum(two), fsum(multi))
            if not all(isfinite(v) for v in values):
                raise ValueError("nonfinite shared-net estimate")
            yield dict(interval=values[0], two_pin=values[1], multi_pin=values[2],
                       conflict=conflict, swap=swap, tie=rng.random()), batch


def shared_rank(rule, row):
    estimate = fsum((row["interval"], row["two_pin"] * (rule["two_pin"] / 4),
                     row["multi_pin"] * (rule["multi_pin"] / 4)))
    return row["conflict"], -estimate, row["tie"]
