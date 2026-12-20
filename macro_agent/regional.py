"""Serial, connectivity-based macro regions. Only the whole-layout evaluator commits moves."""
from collections import defaultdict
from functools import partial
from itertools import combinations, zip_longest
from math import ceil, isfinite, sqrt
from random import Random
import sys
from time import perf_counter

from .common import digest
from .dsh_host import candidates
from .evaluator import evaluate
from .geometry import hpwl, legality, metrics
from .regional_gain import GainQueue


def partition(case, size):
    """Merge strongly connected components up to size, then retain all cut edges."""
    movable = sorted(m["id"] for m in case["macros"] if not m["fixed"])
    groups = {key: (key,) for key in movable}
    edges = defaultdict(float)
    for net in case["nets"]:
        pins = sorted(key for key in net["nodes"] if key in groups)
        share = net["weight"] / (len(net["nodes"]) - 1)
        for pair in combinations(pins, 2):
            edges[pair] += share
    for a, b in sorted(edges, key=lambda pair: (-edges[pair], pair)):
        left, right = groups[a], groups[b]
        if left == right or len(left) + len(right) > size:
            continue
        merged = tuple(sorted(left + right))
        for key in merged:
            groups[key] = merged
    regions = {f"R{i}": list(group) for i, group in enumerate(sorted(set(groups.values())), 1)}
    owner = {key: region for region, members in regions.items() for key in members}
    links = defaultdict(list)
    for a, b in sorted(edges):
        if owner[a] != owner[b]:
            links[tuple(sorted((owner[a], owner[b])))].append((a, b))
    couplings = [dict(regions=list(pair), strength=sum(edges[p] for p in pins),
                      endpoints=[list(p) for p in pins]) for pair, pins in sorted(links.items())]
    return regions, couplings


def _schedule(case, regions, nets, links):
    """Interleave local and boundary work, reprioritized at the start of each pass."""
    demand = {key: 0.0 for key in regions}
    boundary = defaultdict(float)
    for net, owners in nets:
        if not owners:
            continue
        cost = hpwl({**case, "nets": [net]})
        for region in owners:
            demand[region] += cost / len(owners)
        count = len(owners) * (len(owners) - 1) // 2
        for pair in combinations(owners, 2):
            boundary[pair] += cost / count
    local = sorted(demand, key=lambda r: (-demand[r], r))
    joint = sorted(links, key=lambda pair: (-boundary[pair], pair))
    for region, pair in zip_longest(local, joint):
        if region is not None:
            yield (region,), demand[region]
        if pair is not None:
            yield pair, boundary[pair]


def _stream(case, by_id, members, endpoints, algorithm):
    # Keep the full design for ranking and evaluation. Only proposal generation
    # is restricted to the movable macros belonging to this scope.
    if not endpoints:
        yield from candidates({**case, "macros": [by_id[k] for k in members]}, algorithm, sys.maxsize)
        return
    for a, b in endpoints:
        if algorithm == "swap_v1":
            yield from candidates({**case, "macros": [by_id[a], by_id[b]]}, algorithm, 1)
        else:
            # Corresponding offsets translate the two cut-net pins together.
            left = candidates({**case, "macros": [by_id[a]]}, algorithm, sys.maxsize)
            right = candidates({**case, "macros": [by_id[b]]}, algorithm, sys.maxsize)
            for x, y in zip(left, right, strict=True):
                yield {"moves": x["moves"] + y["moves"]}


def _pick(stream, paid, priority, seed):
    rng = Random(seed)
    best = key = None
    for batch in stream:
        tie = rng.random()
        if paid and digest(batch) in paid:
            continue
        if priority is None:
            return batch
        rank = (priority(batch), tie)
        if key is None or rank < key:
            key, best = rank, batch
    return best


def _streams(case, regions, links, algorithms, phase):
    by_id = {m["id"]: m for m in case["macros"]}
    scopes = ([()], ((r,) for r in regions), links)[phase]
    for scope in scopes:
        members = [k for r in (scope or regions) for k in regions[r]]
        for name in (algorithms if scope else ("swap_v1",)):
            yield scope, name, _stream(case, by_id, members, links.get(scope), name)


def _interleaved_choices(case, algorithms, scope, members, endpoints, paid, priority, seed):
    by_id = {m["id"]: m for m in case["macros"]}
    for name in (algorithms if scope else ("swap_v1",)):
        stream = _stream(case, by_id, members, endpoints, name)
        batch = _pick(stream, paid, priority, f"{seed}/{name}/{'-'.join(scope)}")
        if batch is not None:
            paid.add(digest(batch))
            yield name, batch


def run_regions(parent, algorithms, total_budget, seed, order, region_size, coordinate,
                global_swaps, priority_factory, started, region_policy):
    size = region_size or max(2, ceil(sqrt(sum(not m["fixed"] for m in parent["macros"]))))
    regions, couplings = partition(parent, size)
    owner = {key: region for region, members in regions.items() for key in members}
    nets = [(net, tuple(sorted({owner[k] for k in net["nodes"] if k in owner}))) for net in parent["nets"]]
    links = {tuple(link["regions"]): link["endpoints"] for link in couplings} if coordinate else {}
    before = metrics(parent)
    current, state_id = parent, digest(parent)
    score = before["weighted_hpwl"]
    stages, paid = [], set()
    used = dict.fromkeys(algorithms, 0)
    left, passes, stale = total_budget, 0, 0
    # Weighted connectivity can separate distant macros whose exchange helps
    # two unrelated nets. Give whole-layout swaps a bounded first pass.
    global_limit = total_budget // 3 if global_swaps and len(regions) > 1 and "swap_v1" in algorithms else 0
    global_left = global_limit
    global_used = 0
    queue = GainQueue(parent, seed) if region_policy != "interleaved" else None
    joint_rule = None
    priority = None
    stop = "evaluation_budget"
    while left:
        if queue:
            if not global_left and joint_rule is None:
                # Decide once. Rechecking after every attempt would steal the
                # last few evaluations from a productive local-only run.
                joint_rule = "local_first" if region_policy == "gain" and left > len(owner) else "compete"
            streams = partial(_streams, current, regions, links, algorithms)
            offer = queue.choose(current, bool(global_left), streams, joint_rule == "local_first")
            if offer is None:
                if global_left:
                    global_left = stale = 0
                    continue
                stop = "no_projected_gain"
                break
            scope, algorithm, proposal, info = offer
            passes += int(bool(scope))
            plan = [(scope, None)]
        elif global_left:
            plan = [((), score)]
        else:
            passes += 1
            plan = _schedule(current, regions, nets, links)
        start_id, initial_left = state_id, left
        for scope, demand in plan:
            members = [k for r in (scope or regions) for k in regions[r]]
            # Internal costs are diagnostics only. Nets crossing the scope are
            # never removed from the priority estimate or host evaluation.
            internal = [net for net, owners in nets if owners and all(r in scope for r in owners)]
            local = hpwl({**current, "nets": internal}) if scope else score
            if queue:
                choices = [(algorithm, proposal)]
            else:
                if priority is None and order == "guided":
                    priority = priority_factory(current)
                choices = _interleaved_choices(current, algorithms, scope, members, links.get(scope),
                                               paid, priority, seed)
            attempts = []
            winner = selected = best = None
            for name, batch in choices:
                candidate, receipt = evaluate(current, batch, members)
                left -= 1
                used[name] += 1
                trial = dict(algorithm=name, moves=batch["moves"], legal=receipt["legal"])
                if receipt["legal"]:
                    after = receipt["after"]["weighted_hpwl"]
                    if not isfinite(after):
                        raise ValueError("non-finite candidate HPWL")
                    inside = hpwl({**candidate, "nets": internal}) if scope else after
                    trial.update(weighted_hpwl=after, internal_hpwl=inside, state_id=receipt["state_id"],
                                 local_only=inside < local - 1e-9 and not receipt["improved"])
                    key = (after, len(batch["moves"]), receipt["state_id"])
                    if receipt["improved"] and (best is None or key < best):
                        best, winner, selected = key, name, candidate
                else:
                    trial["error"] = receipt["error"]
                    if queue:
                        queue.rejected_geometry(current, batch)
                attempts.append(trial)
                if not left:
                    break
            if not attempts:
                continue
            parent_id, previous = state_id, score
            if selected is not None:
                current, state_id, score = selected, best[2], best[0]
                paid.clear()
                priority = None
                if queue:
                    queue.accepted(proposal)
            phase = ("global", "local", "joint")[len(scope)]
            stages.append(dict(round=passes, phase=phase, regions=list(scope), parent_state_id=parent_id,
                               state_id=state_id, before_weighted_hpwl=previous, after_weighted_hpwl=score,
                               internal_before=local, attempts=attempts, winner=winner, evaluated=len(attempts),
                               remaining_budget=left, **(info if queue else {"demand": demand})))
            if not left:
                break
        if global_left:
            spent = initial_left - left
            global_used += spent
            global_left -= spent
            stale = stale + 1 if state_id == start_id else 0
            if not spent or stale == 2 or not global_left:
                global_left = stale = 0
            continue
        if not left:
            break
        if queue:
            continue
        if initial_left == left:
            stop = "no_candidates"
            break
        stale = stale + 1 if state_id == start_id else 0
        if stale >= 2:
            stop = "no_improvement"
            break

    after = metrics(current)
    if legality(current) or after["weighted_hpwl"] != score or digest(current) != state_id:
        raise RuntimeError("final whole-layout check failed")
    return current, dict(
        version="0.4.1" if queue else "0.4", mode="regional", case_id=parent["case_id"], algorithms=list(algorithms),
        **(dict(region_policy=region_policy, joint_rule=joint_rule, generated=queue.generated,
                joint_evaluated=sum(s["phase"] == "joint" for s in stages)) if queue else {}),
        seed=seed, order=order, region_size=size, coordinate=coordinate, regions=regions, couplings=couplings,
        global_swaps=global_swaps, global_limit=global_limit, global_used=global_used,
        total_budget=total_budget, evaluated=total_budget - left, unused_budget=left,
        evaluations_by_algorithm=used, parent_state_id=digest(parent), state_id=state_id, before=before,
        after=after, improvement_pct=100 * (1 - score / before["weighted_hpwl"]) if before["weighted_hpwl"] else None,
        stages=stages, stop_reason=stop, accepted_path=[s["winner"] for s in stages if s["winner"]],
        joint_accepted=sum(len(s["regions"]) == 2 and s["winner"] is not None for s in stages),
        local_only_rejected=sum(t.get("local_only", False) for s in stages for t in s["attempts"]),
        elapsed_seconds=perf_counter() - started,
    )
