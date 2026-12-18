"""Cost-aware online scheduling for one toy placement call. No persistent learning."""
from math import log1p, sqrt
from random import Random

# Only the two public policies are exposed through the desktop bridge.
PUBLIC_POLICIES = ("adaptive", "budget_aware")
BUDGET_POLICIES = ("budget_aware", "unconditional", "single_clock", "unscaled_bonus", "full_probe")
POLICIES = ("adaptive", "random", "cycle", "greedy", "no_decay", "fixed_batch") + BUDGET_POLICIES
DECAY = 0.75
EXPLORATION = 0.01
INITIAL_BATCH = 4
MIN_BATCH = 2
MAX_BATCH = 8
MAX_MISSES = 2


class Scheduler:
    """Track discounted fractional savings and actual evaluation costs separately."""

    def __init__(self, algorithms, policy, seed):
        self.names = tuple(algorithms)
        self.policy = policy
        self.rng = Random(f"{seed}/schedule")
        self.gains = dict.fromkeys(self.names, 0.0)
        self.costs = dict.fromkeys(self.names, 0.0)
        self.evidence = dict.fromkeys(self.names, 0.0)
        self.used = dict.fromkeys(self.names, 0)
        self.width = dict.fromkeys(self.names, INITIAL_BATCH)
        self.misses = dict.fromkeys(self.names, 0)
        self.cursor = 0

    def _budget_scores(self, active, remaining):
        """Reduce the incentive to explore expensive streams late in a run."""
        log_cost = log1p(sum(self.evidence.values()))
        scores = {}
        for name in active:
            mean = self.gains[name] / self.costs[name]
            factor = min(1, remaining / MAX_BATCH) * (MIN_BATCH / self.width[name])
            if self.policy == "unscaled_bonus":
                factor = 1.0
            bonus = EXPLORATION * sqrt(log_cost / self.evidence[name]) * factor
            scores[name] = {"mean": mean, "bonus": bonus, "score": mean + bonus,
                            "evidence": self.evidence[name], "bonus_factor": factor}
        return scores

    def choose(self, available, remaining):
        """Return a decision based solely on prior outcomes and remaining capacity."""
        active = [a for a in self.names if available[a] and self.misses[a] < MAX_MISSES]
        if not active:
            return None
        cold = [a for a in active if not self.used[a]]
        scores = {}
        if cold:
            name, reason = cold[0], "initial_probe"
        elif self.policy == "random":
            name, reason = self.rng.choice(active), "random"
        elif self.policy == "cycle":
            order = self.names[self.cursor:] + self.names[:self.cursor]
            name, reason = next(a for a in order if a in active), "cycle"
        elif self.policy in BUDGET_POLICIES:
            scores = self._budget_scores(active, remaining)
            best_mean = max(active, key=lambda a: scores[a]["mean"])
            name = max(active, key=lambda a: scores[a]["score"])
            reason = "budget_probe" if name != best_mean else "budget_score"
        else:
            scale = 0.0 if self.policy == "greedy" else EXPLORATION
            log_cost = log1p(sum(self.costs.values()))
            for a in active:
                mean = self.gains[a] / self.costs[a]
                bonus = scale * sqrt(log_cost / self.costs[a])
                scores[a] = {"mean": mean, "bonus": bonus, "score": mean + bonus}
            name = max(active, key=lambda a: scores[a]["score"])
            reason = {"greedy": "greedy", "no_decay": "score"}.get(self.policy, "discounted_score")
        # Keep one trial for each still-unseen alternative whenever affordable.
        reserve = max(0, len(cold) - 1)
        limit = min(self.width[name], available[name], max(1, remaining - reserve))
        if reason == "budget_probe" and self.policy != "full_probe":
            limit = min(limit, MIN_BATCH)
        return {"algorithm": name, "allocated_budget": limit, "target_batch": self.width[name],
                "reason": reason, "scores": scores}

    def observe(self, name, spent, gain, accepted):
        decay = 1.0 if self.policy == "no_decay" else DECAY
        # A failed batch updates the reward rate but leaves the layout intact.
        # Evidence about the other stream stays current until a layout changes.
        evidence_decay = DECAY if accepted or self.policy == "single_clock" else 1.0
        for a in self.names:
            self.costs[a] *= decay
            self.gains[a] *= decay
            self.evidence[a] *= evidence_decay
        self.costs[name] += spent
        self.evidence[name] += spent
        self.gains[name] += gain
        self.used[name] += spent
        self.cursor = (self.names.index(name) + 1) % len(self.names)
        if self.policy != "fixed_batch":
            # Poll productive streams more often. Search deeper after a miss.
            self.width[name] = (max(MIN_BATCH, self.width[name] // 2) if accepted
                                else min(MAX_BATCH, 2 * self.width[name]))
        if accepted:
            self.misses = dict.fromkeys(self.names, 0)
        else:
            self.misses[name] += 1
