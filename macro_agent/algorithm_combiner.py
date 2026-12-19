"""Independent, relay, adaptive and regional toy macro placement."""
from __future__ import annotations

from collections import deque
from copy import deepcopy
from heapq import nsmallest
from math import isfinite
from random import Random
import sys
from time import perf_counter

from .adapters.toy import validate_case
from .adaptive_scheduler import BUDGET_POLICIES, INITIAL_BATCH, MAX_MISSES, POLICIES, Scheduler
from .common import digest
from .dsh_host import candidate_capacity, candidates
from .evaluator import evaluate
from .geometry import metrics
from .regional import run_regions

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


def _allocate(capacities, budget):
    """Round robin, returning the share of exhausted streams to active ones."""
    shares = dict.fromkeys(capacities, 0)
    active = deque(name for name, count in capacities.items() if count)
    while active and budget:
        name = active.popleft()
        shares[name] += 1
        budget -= 1
        if shares[name] < capacities[name]:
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


def _relay(parent, algorithms, targets, before, total_budget, seed, order, rounds, started):
    """Each stage may commit one strict improvement. Regenerate only on its actual parent."""
    capacities = {name: candidate_capacity(name, len(targets)) for name in algorithms}
    current, current_id = parent, digest(parent)
    score = before["weighted_hpwl"]
    remaining = total_budget
    stages = []
    offsets = {}
    priority = None
    stop = "round_limit"
    for number in range(1, rounds + 1):
        if not remaining:
            stop = "evaluation_budget"
            break
        if not any(capacities.values()):
            stop = "no_candidates"
            break
        # Reserve later rounds, but let each nonempty strategy try at least one
        # proposal when possible. Unspent slots stay in the shared budget.
        left = rounds - number + 1
        quota = max(sum(n > 0 for n in capacities.values()), (remaining + left - 1) // left)
        shares = _allocate(capacities, min(quota, remaining))
        round_parent = current_id
        for name, share in shares.items():
            if not share:
                continue
            start = perf_counter()
            # A previous rejected stage on this exact parent already paid for
            # the prefix. The fixed seed makes the same ordering reproducible.
            offset = offsets.get(name, 0)
            limit = min(share, capacities[name] - offset)
            if not limit:
                continue
            if order == "guided" and priority is None:
                priority = _build_priority(current)
            pool, generated = _proposals(current, name, offset + limit, seed, priority)
            trial, candidate = _trial(current, targets, pool[offset:], score)
            remaining -= trial["evaluated"]
            parent_id, old = current_id, score
            if candidate is not None:
                current, current_id = candidate, trial["best_state_id"]
                score = trial["after_weighted_hpwl"]
                offsets.clear()
                priority = None
            else:
                offsets[name] = offset + trial["evaluated"]
            stages.append({
                "round": number, "algorithm": name, "parent_state_id": parent_id,
                "state_id": current_id, "before_weighted_hpwl": old,
                "allocated_budget": limit, "remaining_budget": remaining,
                "skipped_prefix": offset, "generated": generated, **trial,
                "accepted": candidate is not None, "elapsed_seconds": perf_counter() - start,
            })
        if not remaining:
            stop = "evaluation_budget"
            break
        if current_id == round_parent:
            stop = "no_improvement"
            break

    return current, {
        "version": "0.2", "mode": "relay", "case_id": parent["case_id"],
        "algorithms": list(algorithms), "rounds": rounds, "seed": seed, "order": order,
        "total_budget": total_budget, "evaluated": total_budget - remaining, "unused_budget": remaining,
        "parent_state_id": digest(parent), "state_id": current_id, "before": before,
        "after": metrics(current), "improvement_pct": _gain(before["weighted_hpwl"], score),
        "accepted_path": [s["algorithm"] for s in stages if s["accepted"]],
        "stages": stages, "stop_reason": stop, "elapsed_seconds": perf_counter() - started,
    }


def _adaptive(parent, algorithms, targets, before, total_budget, seed, order, policy, initial, started):
    capacities = {a: candidate_capacity(a, len(targets)) for a in algorithms}
    current, current_id = parent, digest(parent)
    score = before["weighted_hpwl"]
    remaining, stages = total_budget, []
    offsets, pools, priority = {}, {}, None
    ranking = list(algorithms)
    estimates = {}
    if remaining and initial == "preview" and sum(n > 0 for n in capacities.values()) > 1:
        # Compare each stream's best projected saving per moved macro. Do
        # not give a two-macro swap double credit merely for moving two ends.
        estimate = _build_priority(parent)
        priority = estimate if order == "guided" else None
        bound = min(remaining, INITIAL_BATCH * (2 ** MAX_MISSES - 1))
        for name in ranking:
            pools[name] = _proposals(parent, name, bound, seed, priority)
            preview = pools[name][0][:INITIAL_BATCH]
            estimates[name] = max(-estimate(batch) / len(batch["moves"]) for batch in preview)
        ranking.sort(key=lambda a: (-estimates[a], a))
    # Short probes rely on a ranked prefix. In arbitrary host order the
    # first few actions may all belong to the same macro. Keep V0.3 there.
    effective = "adaptive" if policy == "budget_aware" and order == "host" else policy
    scheduler = Scheduler(ranking, effective, seed)
    stop = "evaluation_budget"
    while remaining:
        start = perf_counter()
        available = {a: n - offsets.get(a, 0) for a, n in capacities.items()}
        decision = scheduler.choose(available, remaining)
        if decision is None:
            stop = "no_improvement" if any(available.values()) else "no_candidates"
            break
        name, limit = decision["algorithm"], decision["allocated_budget"]
        offset = offsets.get(name, 0)
        if name not in pools:
            if order == "guided" and priority is None:
                priority = _build_priority(current)
            # One ranking covers all possible retries on this parent. A miss
            # can at most double the next batch. Never pay twice for a prefix.
            bound = decision["target_batch"] * (2 ** MAX_MISSES - 1)
            pools[name] = _proposals(current, name, min(remaining, bound), seed, priority)
        pool, generated = pools[name]
        trial, candidate = _trial(current, targets, pool[offset:offset + limit], score)
        spent = trial["evaluated"]
        if spent != limit:
            raise RuntimeError("candidate stream shorter than scheduled batch")
        remaining -= spent
        parent_id, old = current_id, score
        if candidate is not None:
            current, current_id = candidate, trial["best_state_id"]
            score = trial["after_weighted_hpwl"]
            offsets, pools, priority = {}, {}, None
        else:
            offsets[name] = offset + spent
        gain = (old - score) / old if old else 0.0
        scheduler.observe(name, spent, gain, candidate is not None)
        stages.append({
            "step": len(stages) + 1, **decision, "parent_state_id": parent_id,
            "state_id": current_id, "before_weighted_hpwl": old,
            "remaining_budget": remaining, "skipped_prefix": offset,
            "generated": generated, "reused_pool": bool(offset), **trial,
            "accepted": candidate is not None, "reward_per_evaluation": gain / spent,
            "elapsed_seconds": perf_counter() - start,
        })
    return current, {
        "version": "0.3.1" if policy in BUDGET_POLICIES else "0.3",
        "mode": "adaptive", "policy": policy, "case_id": parent["case_id"],
        **({"effective_policy": effective} if policy in BUDGET_POLICIES else {}),
        "initial": initial, "probe_order": ranking, "preview_estimates": estimates,
        "algorithms": list(algorithms), "seed": seed, "order": order,
        "total_budget": total_budget, "evaluated": total_budget - remaining, "unused_budget": remaining,
        "evaluations_by_algorithm": scheduler.used, "parent_state_id": digest(parent),
        "state_id": current_id, "before": before, "after": metrics(current),
        "improvement_pct": _gain(before["weighted_hpwl"], score),
        "accepted_path": [s["algorithm"] for s in stages if s["accepted"]],
        "stages": stages, "stop_reason": stop, "elapsed_seconds": perf_counter() - started,
    }


def combine(case, algorithms=ALGORITHMS, *, total_budget=40, seed=7, order="guided",
            mode="independent", rounds=1, policy="adaptive", initial="preview",
            region_size=None, coordinate=True, global_swaps=True, region_policy="interleaved"):
    """Return (selected layout, JSON report) without changing the input.

    Each host evaluation, including an illegal proposal, costs one unit. The
    requested algorithm order breaks ties for indivisible budget shares. In
    relay mode it also fixes the sequence within each pass. One algorithm
    repeated over several passes serves as a matched single-strategy control.
    Adaptive mode orders initial probes by a geometry estimate. Select
    policy="budget_aware" to limit speculative batches in guided order. Other non-default
    policies and the initial override are for offline controls and ablations.
    Regional mode groups movable macros by connectivity. The offline
    coordinate=False control skips joint boundary trials. global_swaps=False
    removes the bounded whole-layout swap pass. With guided order,
    region_policy="gain" reserves local progress before joint trials when the
    remaining budget exceeds the movable count. "eager_gain" is an offline control.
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
    if mode not in ("independent", "relay", "adaptive", "regional") or type(rounds) is not int or rounds < 1:
        raise ValueError("expected a supported mode and a positive integer round count")
    if region_size is not None and (type(region_size) is not int or not 1 <= region_size <= 100):
        raise ValueError("region_size must be an integer from 1 to 100")
    if (type(coordinate) is not bool or type(global_swaps) is not bool or
            (mode != "regional" and (region_size is not None or not coordinate or not global_swaps))):
        raise ValueError("invalid regional options")
    if region_policy not in ("interleaved", "gain", "eager_gain"):
        raise ValueError("unsupported regional policy")
    if region_policy != "interleaved" and (mode != "regional" or order != "guided"):
        raise ValueError("gain requires regional mode and guided order")
    if mode != "relay" and rounds != 1:
        raise ValueError("multiple rounds require relay mode")
    if policy not in POLICIES or (mode != "adaptive" and policy != "adaptive"):
        raise ValueError("invalid adaptive policy for this mode")
    if initial not in ("preview", "listed") or (mode != "adaptive" and initial != "preview"):
        raise ValueError("invalid initial probe order for this mode")

    parent = validate_case(case)  # validates and deep-copies once before branching
    before = metrics(parent)
    baseline = before["weighted_hpwl"]
    if not isfinite(baseline):
        raise ValueError("non-finite baseline HPWL")
    targets = [m["id"] for m in parent["macros"] if not m["fixed"]]
    if mode == "regional":
        return run_regions(parent, algorithms, total_budget, seed, order, region_size, coordinate,
                           global_swaps, _build_priority, started, region_policy)
    if mode == "adaptive":
        return _adaptive(parent, algorithms, targets, before, total_budget, seed, order, policy, initial, started)
    if mode == "relay":
        return _relay(parent, algorithms, targets, before, total_budget, seed, order, rounds, started)
    priority = _build_priority(parent) if total_budget and order == "guided" else None
    pools, trials = {}, {}
    for name in algorithms:
        start = perf_counter()
        pools[name], generated = _proposals(parent, name, total_budget, seed, priority)
        trials[name] = {"generated": generated, "elapsed_seconds": perf_counter() - start}

    shares = _allocate({name: len(pool) for name, pool in pools.items()}, total_budget)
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
