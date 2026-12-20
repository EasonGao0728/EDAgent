"""Fixed geometry seeds are independent of ranking tie breakers."""
from itertools import product
from random import Random

from macro_agent.adapters.toy import validate_case
from research.algorithm_combiner.adaptive_experiment import inputs
from research.algorithm_combiner.scheduler_experiment import fresh_cases


def packed(split, n, family, replica):
    """Small floorplans with both slack and near-contact, and one fixed block."""
    key = f"rule_{split}_{family}_{n}_{replica}"
    rng = Random(key)
    cells = [f"m{i}" for i in range(n)]
    slots = [(x, y) for x in (4, 24, 44, 82, 102, 122) for y in (4, 26, 48, 70, 92)]
    macros = [dict(id=k, x=x, y=y, width=rng.choice([8, 13, 18]), height=rng.choice([10, 16, 20]),
                   fixed=(k == "m0")) for k, (x, y) in zip(cells, rng.sample(slots, n))]
    ports = [dict(id=f"io{i}", x=144 * (i % 2), y=12 + i * 18) for i in range(6)]
    nets = []
    for i, name in enumerate(cells):
        if family == "tree":
            peers = [cells[(i - 1) // 2]] if i else ["io0"]
        elif family == "fan":
            peers = rng.sample(cells[:i] + cells[i + 1:], rng.randint(3, 6))
        elif family == "cycle":
            peers = [cells[i - 1]]
        else:
            peers = rng.sample(cells[:i] + cells[i + 1:], rng.choice([1, 1, 2, 4]))
        nets.append(dict(id=f"edge{i}", nodes=[name, *peers], weight=rng.randint(1, 8)))
        if i % 2:
            nets.append(dict(id=f"io_net{i}", nodes=[name, rng.choice(ports)["id"]], weight=rng.randint(1, 7)))
    return validate_case(dict(case_id=key, adapter="toy", units="abstract_units", grid=1, min_spacing=2,
                              core=dict(x=0, y=0, width=144, height=116), macros=macros, ports=ports, nets=nets,
                              blockages=[dict(x=66, y=0, width=12, height=80)]))


def development():
    def extra(split):
        return [packed(split, n, f, 0) for n, f in product((9, 15, 21), ("fan", "mixed"))]

    return [*inputs(), *extra("fit")], [*fresh_cases(), *extra("validate")]


def holdout():
    return [packed("test", n, f, i)
            for n, f, i in product((8, 14, 20), ("fan", "cycle", "tree", "mixed"), (1, 2))]


def local_development():
    training, _ = development()
    validation = [packed("local_validate", n, f, i)
                  for n, f, i in product((9, 15, 21), ("fan", "tree", "mixed"), (1, 2))]
    return training, validation


def local_holdout():
    return [packed("local_test", n, f, i)
            for n, f, i in product((8, 14, 20), ("fan", "cycle", "tree", "mixed"), (1, 2))]


def shared_development():
    training, _ = development()
    validation = [packed("shared_validate", n, f, i)
                  for n, f, i in product((9, 15, 21), ("fan", "mixed"), (1, 2, 3))]
    return training, validation


def shared_holdout():
    return [packed("shared_test", n, f, i)
            for n, f, i in product((8, 14, 20), ("fan", "cycle", "tree", "mixed"), (1, 2, 3, 4))]


def iterative_holdout():
    return [packed("iterative_test", n, f, i)
            for n, f, i in product((8, 14, 20), ("fan", "cycle", "tree", "mixed"), (1, 2))]
