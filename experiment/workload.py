"""Deterministic synthetic questions. No private data or live endpoint needed."""

from dataclasses import dataclass
from itertools import product
from random import Random

from fixtures import DAY, HI, LO, Edge, Graph

PLANS = ("point", "batch", "fused")
POSITIONS = ("early", "middle", "last", "absent")
ORDERS = ("ABDC", "BCAD", "CDBA", "DACB")


@dataclass(frozen=True)
class Case:
    num: int
    graph: Graph
    size: int
    position: str
    fanout: int
    version: int

    def meta(self):
        return dict(
            index=self.num,
            kind=self.graph.mode,
            n=self.size,
            pos=self.position,
            fan=self.fanout,
        )

    def question(self):
        typ = self.graph.mode
        if typ == "linked":
            predicate = (
                "The recipient must receive another payment from account 2 after the source payment and no more than a day later.",
                "Only consider recipients also paid by account 2 in the following 24 hours, excluding the original instant and including hour 24.",
                "The destination must also receive funds from account 2 at a time in (source time, source time + 86400000 milliseconds].",
            )[self.version]
        else:
            predicate = f"Only payments to account {self.graph.recipient} qualify."
        lead = (
            "Check the earliest qualifying payment",
            "Locate the first eligible transfer",
            "Investigate the earliest payment meeting this test",
        )[self.version]
        return f"{lead} from account 1 in [{LO},{HI}) milliseconds. {predicate} Did its recipient's next strictly later transfer go to its registered settlement account? Order ties by event ID."


def build(num, kind, n, pos, fan, seed, version):
    rng = Random(seed)
    dest = rng.sample(range(100, 9999), n + 1)
    event = iter(rng.sample(range(100000, 999999), (fan + 5) * n + 12))
    edges = []
    regs = []
    rank = {"early": 2, "middle": n // 2, "last": n, "absent": 0}[pos]
    for j, who in enumerate(dest[:n], 1):
        ts = LO + 10 * j
        edges.append(Edge(ts, next(event), 1, who))
        for t in range(fan):
            invalid = ts - t if t % 2 == 0 else ts + DAY + t
            edges.append(Edge(invalid, next(event), 2, who))
        if j == rank and kind == "linked":
            edges.append(Edge(ts + DAY, next(event), 2, who))
        reg = 12000 + j * 2
        regs.append((who, reg))
        edges.append(
            Edge(
                HI + 10,
                next(event),
                who,
                reg + (seed % 2 if j == rank else rng.randrange(2)),
            )
        )
    target = dest[rank - 1] if kind == "id" else 0
    graph = Graph(f"payments-{seed}", tuple(edges), tuple(regs), target, kind)
    return Case(num, graph, n, pos, fan, version)


def cases(split):
    if split == "dev":
        return [
            build(i, *v, 82200 + i, i % 3)
            for i, v in enumerate(
                [
                    ("linked", 16, "early", 1),
                    ("linked", 24, "absent", 6),
                    ("id", 24, "middle", 1),
                    ("id", 32, "absent", 6),
                    ("linked", 32, "last", 1),
                    ("linked", 128, "middle", 6),
                ]
            )
        ]
    if split != "test":
        raise ValueError("unknown split")
    combos = product(("id", "linked"), (32, 128), POSITIONS, (1, 6), range(6))
    return [
        build(i, m, n, p, f, 912300 + i, k % 3)
        for i, (m, n, p, f, k) in enumerate(combos)
    ]


def schedule(cohort, rep):
    order = list(cohort)
    Random(77100 + rep).shuffle(order)
    for item in order:
        yield item, (item.num + rep) % 3, ORDERS[(item.num + rep) % 4]
