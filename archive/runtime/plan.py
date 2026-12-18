"""Frozen development-only temporal density study, no task or tuning holdout."""

import json
from itertools import permutations

CELLS = "N1 A1 B1 C1 D1 D2 C2 B2 A2 N2".split()
DS = "deepseek-v4.1-flash"
SEEDS = tuple(range(31400, 31406))
PROFILES = ("early", "uniform", "late")
ORDERS = tuple(permutations(PROFILES))
TARGETS = (85, 85, 249, 249, None, None)
COUNTS = dict(
    early=(16,) + (28,) * 7 + (4,) * 7 + (16,),
    uniform=(16,) * 16,
    late=(16,) + (4,) * 7 + (28,) * 7 + (16,),
)


def config(cell):
    if cell not in CELLS:
        raise ValueError(cell)
    return dict(
        cell=cell,
        ranks=3,
        model=DS,
        apc=cell[0] != "N",
        rust=cell[0] in "BC",
        k=5 if cell[0] in "CD" else 0,
        asynchronous=True,
    )


def manifest():
    return dict(
        seed=42,
        dev=SEEDS,
        targets=TARGETS,
        windows=COUNTS,
        repeats=3,
        graph="agent-skew-v1",
        boots=[config(c) for c in CELLS],
        window_seconds=10800,
        reserve_s=900,
        paths=["fixed", "agent"],
        fixed_out=4,
        agent_cap=128,
        turn_cap=17,
        deadline_s=65,
    )


if __name__ == "__main__":
    print(json.dumps(manifest(), indent=2))
