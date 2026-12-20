"""V0.3: calibrate shared-net corrections on distinct probes and replay paired experiments."""
from itertools import product
from pathlib import Path
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from macro_agent.placement_rules import compile_operator
from macro_agent.rule_calibration import CAPS, INTERVAL, calibrate
from macro_agent.rule_distillation import check_splits
from research.placement_rules.experiment import SEEDS, require
from research.placement_rules.layouts import (development, holdout, local_development, local_holdout,
                                             shared_development, shared_holdout)
from research.placement_rules.local_experiment import run_study
from research.placement_rules.run_rule import LOCAL, load_rule


def develop():
    training, validation = shared_development()
    baseline = load_rule(LOCAL)

    def arm(random_probe):
        start = perf_counter()
        program = calibrate(training, validation, baseline, random_probe=random_probe)
        program["source_hash"] = compile_operator(program["selected"])[1]
        program["generation_seconds"] = perf_counter() - start
        return program

    feedback, control = arm(False), arm(True)
    require(feedback["generation_evaluations"] == control["generation_evaluations"], "unmatched cost")
    return feedback, control


def methods(feedback, control):
    # The previous random search winner is frozen in the V0.2 report (LOCAL.md).
    return dict(v02=feedback["initial"], random_v02=dict(move=2, swap=3, shared=4), interval=INTERVAL,
                two_only=dict(two_pin=4, multi_pin=0), multi_only=dict(two_pin=0, multi_pin=4),
                random_probe=control["selected"], selected=feedback["selected"])


def matrix():
    unseen = shared_holdout()
    check_splits(*shared_development(), development()[1], holdout(), local_development()[1], local_holdout(), unseen)
    return product(unseen, CAPS, SEEDS)


if __name__ == "__main__":
    run_study(__doc__, develop, methods, matrix)
