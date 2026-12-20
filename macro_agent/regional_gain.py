"""Rank regional proposals by a weighted clique model. No candidate layouts are built here."""
from collections import defaultdict
from heapq import heapify, heappop
from math import isfinite
from random import Random

from .geometry import rect_overlap


def _distance(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def _destinations(batch):
    # Equivalent swaps can be emitted with the two macros in opposite orders.
    return tuple(sorted((m["macro_id"], m["x"], m["y"]) for m in batch["moves"]))


def _neighbors(case):
    graph = {m["id"]: defaultdict(float) for m in case["macros"] if not m["fixed"]}
    for net in case["nets"]:
        share = net["weight"] / (len(net["nodes"]) - 1)
        for a in net["nodes"]:
            if a in graph:
                for b in net["nodes"]:
                    if a != b:
                        graph[a][b] += share
    return graph


class Projection:
    """Cache each single-pin displacement once per parent, even across region pairs."""

    def __init__(self, case, graph, *, accumulate=sum):
        self.graph = graph
        self.accumulate = accumulate
        self.half = {m["id"]: (m["width"] / 2, m["height"] / 2) for m in case["macros"]}
        self.points = {m["id"]: self.center(m["id"], m["x"], m["y"]) for m in case["macros"]}
        self.points.update({p["id"]: (p["x"], p["y"]) for p in case["ports"]})
        self.cache = {}

    def center(self, key, x, y):
        w, h = self.half[key]
        return x + w, y + h

    def single(self, move):
        if move not in self.cache:
            key = move[0]
            old, new = self.points[key], self.center(*move)
            self.cache[move] = self.accumulate(
                weight * (_distance(old, self.points[b]) - _distance(new, self.points[b]))
                for b, weight in self.graph[key].items())
        return self.cache[move]

    def gain(self, moves):
        gain = sum(self.single(move) for move in moves)
        if len(moves) == 2:
            a, b = moves[0][0], moves[1][0]
            weight = self.graph[a].get(b, 0)
            if weight:
                # Remove both frozen-peer contributions and charge the common edge once.
                x, y = self.points[a], self.points[b]
                u, v = self.center(*moves[0]), self.center(*moves[1])
                gain += weight * (_distance(u, y) + _distance(x, v) - _distance(x, y) - _distance(u, v))
        if not isfinite(gain):
            raise ValueError("non-finite projected gain")
        return gain


class GainQueue:
    """One paid attempt per selection. Retain the heaps across misses on one parent."""

    def __init__(self, parent, seed):
        self.graph = _neighbors(parent)
        self.seed = seed
        self.heaps = {}
        self.paid = set()
        self.blocked = {}
        self.generated = 0

    def _fill(self, case, phase, streams):
        if phase in self.heaps:
            return
        if not self.heaps:
            self.projection = Projection(case, self.graph)
        if phase != 2:
            self.rng = Random(self.seed)
        heap = []
        for scope, name, stream in streams(phase):
            for batch in stream:
                self.generated += 1
                key = _destinations(batch)
                if key in self.paid or key in self.blocked:
                    continue
                gain = self.projection.gain(key)
                if gain > 1e-9:
                    heap.append((-gain, len(key), self.rng.random(), self.generated, scope, name, batch))
        heapify(heap)
        self.heaps[phase] = heap

    def choose(self, case, global_phase, streams, local_first):
        if global_phase:
            self._fill(case, 0, streams)
            heaps = {0: self.heaps[0]}
        else:
            self._fill(case, 1, streams)
            # With room for a local pass, preserve the full local-only trajectory.
            # Do not even enumerate joint moves until the local queue runs dry.
            if not local_first or not self.heaps[1]:
                self._fill(case, 2, streams)
            heaps = {1: self.heaps[1], 2: self.heaps.get(2, [])}
        heads = [h[0] for h in heaps.values() if h]
        if not heads:
            return None
        neg_gain, _, _, _, scope, name, batch = min(heads)
        info = {"projected_gain": -neg_gain}
        if not global_phase:
            for k, label in ((1, "local"), (2, "joint")):
                info[f"best_{label}_gain"] = -heaps[k][0][0] if heaps[k] else None
        heappop(heaps[len(scope)])
        self.paid.add(_destinations(batch))
        return scope, name, batch, info

    def rejected_geometry(self, case, batch):
        # Remember only *paid* geometry failures. An unrelated improvement does
        # not clear a collision. Release the destination when any blocker moves.
        key = _destinations(batch)
        by_id = {m["id"]: m for m in case["macros"]}
        moved = {k for k, _, _ in key}
        targets = [{**by_id[k], "x": x, "y": y} for k, x, y in key]
        self.blocked[key] = {k for k, m in by_id.items() if k not in moved
                             and any(rect_overlap(t, m, case["min_spacing"]) for t in targets)}

    def accepted(self, batch):
        changed = {m["macro_id"] for m in batch["moves"]}
        self.blocked = {k: ids for k, ids in self.blocked.items() if ids.isdisjoint(changed)}
        self.heaps.clear()
        self.paid.clear()
