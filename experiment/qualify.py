"""Local integration tests. No call to a serving endpoint and no timing metrics."""

from dataclasses import replace
from hashlib import sha256
from collections import Counter
import json
from graphdb import embedded
from fixtures import DAY, LO, HI, Graph, Edge, families, family, oracle
from paths import run

PATHS = ("full", "keyset", "select", "fused")


def equal(actual, expected, context):
    if actual != expected:
        raise AssertionError((context, actual, expected))


def boundaries():
    # tie between two source edges, two T witnesses and two later destination edges
    source = Graph(
        "ties",
        (
            Edge(LO, 8, 1, 3),
            Edge(LO, 7, 1, 4),
            Edge(HI, 0, 1, 5),
            Edge(LO - 1, 20, 1, 4),
            Edge(LO, 2, 2, 4),
            Edge(LO + DAY, 5, 2, 4),
            Edge(LO + DAY, 6, 2, 4),
            Edge(LO + DAY + 1, 9, 2, 4),
            Edge(LO + 1, 1, 2, 3),
            Edge(LO, 17, 4, 6),
            Edge(LO + 1, 11, 4, 10),
            Edge(LO + 1, 10, 4, 9),
            Edge(LO + 2, 19, 3, 9),
        ),
        ((4, 9), (3, 10)),
        4,
        "linked",
    )
    yield source, ("match", 7, 4, 5, 9, 10, 9)
    yield replace(source, until=LO + DAY), ("hold",)
    yield replace(source, until=LO + DAY + 1), ("match", 7, 4, 5, 9, 10, 9)
    yield (
        replace(source, edges=tuple(e for e in source.edges if e.eid not in {5, 6})),
        ("different", 8, 3, 1, 10, 19, 9),
    )
    yield replace(source, mode="id", recipient=5), ("absent",)
    yield replace(source, mode="id", recipient=5, until=HI - 1), ("hold",)
    yield replace(source, edges=()), ("absent",)
    yield replace(source, settlements=()), ("hold",)
    yield (
        replace(source, edges=tuple(e for e in source.edges if e.eid not in {10, 11})),
        ("hold",),
    )
    yield (
        replace(source, edges=source.edges + (Edge(LO + 3, 23, 1, 4),)),
        ("match", 7, 4, 5, 9, 10, 9),
    )


def qualify():
    counts = Counter()
    checks = []
    with embedded() as db:

        def verify(g, expected, size=4):
            db.load(g)
            equal(oracle(g), expected, g.name)
            visible = {}
            for arm in PATHS:
                result, rows = run(db, g, arm, size=size)
                equal(result, expected, (g.name, arm))
                visible[arm] = rows
            checks.append((g.key, expected, visible))
            return visible

        for base, edit, control in families():
            truth = oracle(base)
            equal(oracle(control), truth, base.name)
            equal(oracle(edit)[0] != truth[0], True, edit.name)
            equal(
                {g.question() for g in [base, edit, control]},
                {base.question()},
                base.name,
            )
            for g in [base, edit, control]:
                expected = oracle(g)
                verify(g, expected)
                counts[expected[0]] += 1
                counts["worlds"] += 1
            counts["triples"] += 1
        for g, outcome in boundaries():
            verify(g, outcome, 1)
            counts["extra_boundaries"] += 1
        g = family("id", 769, 87161, 1024)[0]
        rows = verify(g, oracle(g), 128)
        equal(rows, dict(full=1024, keyset=896, select=1, fused=1), "wide")
        for arm in ("full", "keyset"):
            equal(run(db, g, arm, size=128, cap=768)[0], ("hold",), "truncated")
            equal(run(db, g, arm, size=128, cap=769)[0], oracle(g), "enough")
            counts["cap_tests"] += 2
        absent = family("linked", None, 8231)[0]
        db.load(absent)
        for arm in ("full", "keyset"):
            equal(run(db, absent, arm, cap=15)[0], ("hold",), "absent-truncated")
            counts["cap_tests"] += 1
        try:
            db.read(g, "RETURN 1", rid=12345)
        except (TypeError, ValueError):
            counts["binding_tests"] += 1
        else:
            raise AssertionError("unbound")
    equal(counts["worlds"], 72, "design")
    return dict(
        counts=dict(counts),
        proof_comparisons=len(checks) * len(PATHS),
        wide_candidate_rows=rows,
        sha256=sha256(json.dumps(checks, sort_keys=True).encode()).hexdigest(),
    )


if __name__ == "__main__":
    print(json.dumps(qualify(), sort_keys=True, indent=2))
