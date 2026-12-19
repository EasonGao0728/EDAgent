"""Single-round, shared-budget selection on a frozen toy placement."""
from __future__ import annotations

from collections import deque
from copy import deepcopy
from heapq import nsmallest
from math import isfinite
from random import Random
import sys
from time import perf_counter

from .adapters.toy import validate_case
from .common import digest
from .dsh_host import candidates
from .evaluator import evaluate
from .geometry import metrics

ALGORITHMS = ("neighbor_v1", "swap_v1")
ORDERS = ("guided", "host")


def _build_priority(case):
    """Cache one weighted peer centroid per macro, including fixed macros and IO."""
    centers = {m["id"]: (m["x"] + m["width"] / 2, m["y"] + m["height"] / 2)
               for m in case["macros"]}
    centers.update({p["id"]: (p["x"], p["y"]) for p in case["ports"]})
    sums = {key: [0.0, 0.0, 0.0] for key in centers}
    for net in case["nets"]:
        nodes, weight = net["nodes"], net["weight"]
        sx = sum(centers[key][0] for key in nodes)
        sy = sum(centers[key][1] for key in nodes)
        # Share a net's weight across peers without expanding it into all pairs.
        share = weight / (len(nodes) - 1)
        for key in nodes:
            x, y = centers[key]
            sums[key][0] += share * (sx - x)
            sums[key][1] += share * (sy - y)
            sums[key][2] += weight

    anchors = {}
    for macro in case["macros"]:
        key = macro["id"]
        sx, sy, weight = sums[key]
        if weight:
            x = sx / weight - macro["width"] / 2
            y = sy / weight - macro["height"] / 2
            old = abs(macro["x"] - x) + abs(macro["y"] - y)
            anchors[key] = (x, y, weight, old)

    def priority(batch):
        # Smaller is better. A joint move can change both endpoints, so this
        # cheap frozen-anchor estimate is only a queue key, never a measurement.
        delta = 0.0
        for move in batch["moves"]:
            point = anchors.get(move["macro_id"])
            if point:
                x, y, weight, old = point
                delta += weight * (abs(move["x"] - x) + abs(move["y"] - y) - old)
        return delta

    return priority


def _proposals(parent, algorithm, budget, seed, priority):
    """Keep at most the shared budget's worth of proposals per fixed tool."""
    if not budget:
        return [], 0
    snapshot = deepcopy(parent)
    if priority is None:
        pool = list(candidates(snapshot, algorithm, budget))
        return pool, len(pool)

    # The toy adapter bounds the search space to 100 macros. Count proposals
    # separately from calls to the host, including those that miss the cut.
    rng = Random(f"{seed}/{algorithm}")
    generated = 0

    def proposals():
        nonlocal generated
        for batch in candidates(snapshot, algorithm, sys.maxsize):
            generated += 1
            yield batch

    pool = nsmallest(budget, proposals(), key=lambda batch: (priority(batch), rng.random()))
    return pool, generated


def _allocate(pools, budget):
    """Round robin, returning the share of exhausted streams to active ones."""
    shares = dict.fromkeys(pools, 0)
    active = deque(name for name, pool in pools.items() if pool)
    while active and budget:
        name = active.popleft()
        shares[name] += 1
        budget -= 1
        if shares[name] < len(pools[name]):
            active.append(name)
    return shares


def _gain(before, after):
    return 100 * ((before - after) / before) if before else None


def _trial(parent, targets, batches, baseline):
    legal = improving = 0
    errors = {}
    best_case = best_record = best = None
    for batch in batches:
        candidate, record = evaluate(parent, batch, targets)
        if not record["legal"]:
            error = record["error"]
            errors[error] = errors.get(error, 0) + 1
            continue
        legal += 1
        improving += int(record["improved"])
        hpwl = record["after"]["weighted_hpwl"]
        if not isfinite(hpwl):
            raise ValueError("non-finite candidate HPWL")
        key = (hpwl, len(record["moves"]), record["state_id"])
        if best is None or key < best:
            best, best_case, best_record = key, candidate, record

    improved = best_record is not None and best_record["improved"]
    after = best[0] if improved else baseline
    summary = {
        "evaluated": len(batches), "legal": legal, "improving": improving,
        "legal_rate": legal / len(batches) if batches else None, "errors": errors,
        "best_legal_weighted_hpwl": best[0] if best else None,
        "after_weighted_hpwl": after, "improvement_pct": _gain(baseline, after),
        "best_moves": best_record["moves"] if improved else [],
        "best_state_id": best_record["state_id"] if improved else None,
    }
    return summary, best_case if improved else None


def combine(case, algorithms=ALGORITHMS, *, total_budget=40, seed=7, order="guided"):
    """Return (selected layout, JSON report) without changing the input.

    Each host evaluation, including an illegal proposal, costs one unit. The
    requested algorithm order breaks ties for indivisible budget shares.
    """
    started = perf_counter()
    if not isinstance(algorithms, (list, tuple)) or not algorithms:
        raise ValueError("provide a non-empty algorithm list")
    if any(name not in ALGORITHMS for name in algorithms) or len(set(algorithms)) != len(algorithms):
        raise ValueError("unknown or duplicate algorithm")
    if type(total_budget) is not int or total_budget < 0:
        raise ValueError("total_budget must be a non-negative integer")
    if type(seed) is not int or order not in ORDERS:
        raise ValueError("expected an integer seed and a supported order")

    parent = validate_case(case)  # validates and deep-copies once before branching
    before = metrics(parent)
    baseline = before["weighted_hpwl"]
    if not isfinite(baseline):
        raise ValueError("non-finite baseline HPWL")
    targets = [m["id"] for m in parent["macros"] if not m["fixed"]]
    priority = _build_priority(parent) if total_budget and order == "guided" else None
    pools, trials = {}, {}
    for name in algorithms:
        start = perf_counter()
        pools[name], generated = _proposals(parent, name, total_budget, seed, priority)
        trials[name] = {"generated": generated, "elapsed_seconds": perf_counter() - start}

    shares = _allocate(pools, total_budget)
    winner, selected, best = None, parent, None
    for name in algorithms:
        start = perf_counter()
        summary, candidate = _trial(parent, targets, pools[name][:shares[name]], baseline)
        trials[name].update(summary)
        if candidate is not None:
            key = (summary["after_weighted_hpwl"], len(summary["best_moves"]), name)
            if best is None or key < best:
                winner, selected, best = name, candidate, key
        trials[name]["elapsed_seconds"] += perf_counter() - start

    used = sum(shares.values())
    if winner:
        reason = "lowest_improving_legal_hpwl"
    elif not total_budget:
        reason = "zero_budget"
    elif not used:
        reason = "no_candidates"
    elif not any(row["legal"] for row in trials.values()):
        reason = "no_legal_candidates"
    else:
        reason = "no_strict_improvement"
    after = metrics(selected)
    return selected, {
        "version": "0.1", "case_id": parent["case_id"], "parent_state_id": digest(parent),
        "algorithms": list(algorithms), "seed": seed, "order": order,
        "total_budget": total_budget, "evaluated": used, "unused_budget": total_budget - used,
        "trials": trials, "winner": winner, "selection_reason": reason,
        "state_id": digest(selected), "before": before, "after": after,
        "improvement_pct": _gain(baseline, after["weighted_hpwl"]),
        "elapsed_seconds": perf_counter() - started,
    }
