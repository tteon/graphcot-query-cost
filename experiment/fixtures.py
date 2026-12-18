"""Original DEV fixtures and independent reference. TEST is generated separately."""

from dataclasses import dataclass, replace
from functools import cached_property
from random import Random
from hashlib import sha256
import json

DAY = 86_400_000
LO = 1_000_000
HI = LO + 100_000
END = HI + DAY + 1


@dataclass(frozen=True, order=True)
class Edge:
    ms: int
    eid: int
    src: int
    dst: int


@dataclass(frozen=True)
class Graph:
    name: str
    edges: tuple[Edge, ...]
    settlements: tuple[tuple[int, int], ...]
    recipient: int
    mode: str
    until: int = END
    lo: int = LO
    hi: int = HI

    @cached_property
    def key(self):
        return sha256(repr(self).encode()).hexdigest()

    def params(self):
        return dict(
            g=self.key,
            lo=self.lo,
            hi=self.hi,
            until=self.until,
            rid=self.recipient,
            day=DAY,
        )

    def question(self):
        condition = (
            f"sent to {self.recipient}"
            if self.mode == "id"
            else "whose recipient also received a payment from account 2 strictly later and at most 86400000 milliseconds after that payment"
        )
        return (
            f"Find account 1's first payment in [{self.lo},{self.hi}) {condition}. "
            "Does the recipient's registered settlement account match the destination of its first strictly later payment? "
            "Break timestamp ties by the smallest event ID. Use the recorded snapshot. Evidence must cover earlier candidates."
        )


def family(mode, rank, seed, n=16):
    rng = Random(seed)
    dest = rng.sample(range(100, 5000), n + 2)
    eid = iter(rng.sample(range(10000, 999999), n * 6 + 20))
    target = dest[rank - 1] if rank else dest[n]
    edges = [Edge(LO + i * 10 + 10, next(eid), 1, a) for i, a in enumerate(dest[:n])]
    if mode == "linked" and rank:
        edges.append(Edge(LO + rank * 10 + DAY, next(eid), 2, target))
    # Counterexamples at the strict lower bound and immediately beyond the upper bound.
    for i, a in enumerate(dest[:n]):
        edges.extend(
            [
                Edge(LO + 10 * i + 10, next(eid), 2, a),
                Edge(LO + 10 * i + 11 + DAY, next(eid), 2, a),
            ]
        )
    edges.append(Edge(HI, next(eid), 1, target))
    registrations = []
    for i, a in enumerate(dest):
        settlement = 10000 + i
        registrations.append((a, settlement))
        # Give the edited candidate and the original choice opposite outcomes.
        delta = (seed % 2) if a == target else (1 - seed % 2)
        edges.append(Edge(HI + 1, next(eid), a, settlement + delta))
    if mode == "id":
        edges.append(
            Edge(LO + 1, next(eid), target, 10000 + dest.index(target) + 1 - seed % 2)
        )
    name = f"{mode}-{rank}-{seed}"
    base = Graph(name, tuple(edges), tuple(registrations), target, mode)
    extra = next(eid)
    if mode == "id":
        yes = Edge(LO, extra, 1, target)
        no = Edge(LO, extra, 1, dest[-1])
    else:
        yes = Edge(LO + 11, extra, 2, dest[0])
        no = Edge(LO + 11, extra, 2, dest[-1])
    return [
        replace(base, name=f"{name}-{label}", edges=base.edges + events)
        for label, events in [("base", ()), ("edit", (yes,)), ("placebo", (no,))]
    ]


def families():
    for i, mode in enumerate(("id", "linked")):
        for j, rank in enumerate((2, 9, 16, None)):
            for k in range(3):
                yield family(mode, rank, 7600 + 100 * i + 10 * j + k)


def oracle(graph):
    """Full enumeration over immutable records, independent of Cypher and pagination."""
    seen = [e for e in graph.edges if e.ms < graph.until]
    for e in sorted(seen):
        if e.src != 1 or not graph.lo <= e.ms < graph.hi:
            continue
        witness = None
        if graph.mode == "id":
            if e.dst != graph.recipient:
                continue
        elif graph.mode == "linked":
            witness = min(
                (
                    f
                    for f in seen
                    if f.src == 2 and f.dst == e.dst and 0 < f.ms - e.ms <= DAY
                ),
                default=None,
            )
            if witness is None:
                if graph.until <= e.ms + DAY:
                    return ("hold",)
                continue
        else:
            raise ValueError(graph.mode)
        next_payment = min(
            (p for p in seen if p.src == e.dst and p.ms > e.ms), default=None
        )
        registered = dict(graph.settlements).get(e.dst)
        if next_payment is None or registered is None:
            return ("hold",)
        return (
            "match" if registered == next_payment.dst else "different",
            e.eid,
            e.dst,
            witness.eid if witness else None,
            registered,
            next_payment.eid,
            next_payment.dst,
        )
    return ("absent",) if graph.until >= graph.hi else ("hold",)


if __name__ == "__main__":
    print(json.dumps([[g.key for g in triplet] for triplet in families()]))
