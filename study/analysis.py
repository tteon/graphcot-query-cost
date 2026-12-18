"""Descriptive paired quality counts. Path scores share prefixes."""

from collections import Counter, defaultdict
from statistics import mean


def describe(units):
    paths = [u["paths"] for u in units]

    def count(k):
        return sum(p[k]["correct"] for p in paths)

    def difference(hi, lo):
        a = sum(p[hi]["correct"] and not p[lo]["correct"] for p in paths)
        b = sum(not p[hi]["correct"] and p[lo]["correct"] for p in paths)
        by_graph = defaultdict(list)
        for u, p in zip(units, paths, strict=True):
            by_graph[u["cluster"]].append(int(p[hi]["correct"]) - int(p[lo]["correct"]))
        return dict(
            gain=a,
            loss=b,
            cluster_mean_pp=round(
                100 * mean(mean(vals) for vals in by_graph.values()), 3
            ),
        )

    return dict(
        n=len(units),
        clusters=len({u["cluster"] for u in units}),
        correct={k: count(k) for k in "ABCD"},
        malformed={k: sum(p[k]["malformed"] for p in paths) for k in "ABCD"},
        errors={k: sum(p[k]["error"] for p in paths) for k in "ABCD"},
        outcomes={k: dict(Counter(p[k]["answer"] for p in paths)) for k in "ABCD"},
        plans={
            k: dict(
                Counter(p[k]["plan"][-1] if p[k]["plan"] else "invalid" for p in paths)
            )
            for k in "ABCD"
        },
        contrasts={h + low: difference(h, low) for h, low in ("BA", "CB", "DC")},
        changed_plan_BC=sum(p["B"]["plan"] != p["C"]["plan"] for p in paths),
    )


def summarize(units):
    groups = defaultdict(list)
    triples = defaultdict(dict)
    for u in units:
        group, world, rep = u["cluster"], u["world"], u["rep"]
        triple = triples[group, rep]
        if world in triple:
            raise ValueError("duplicate world")
        triple[world] = u["paths"]
        for name in [
            "overall",
            u["exposure"],
            u["shape"],
            u["shape"] + "/" + u["position"] + "/" + u["exposure"],
            u["order"],
        ]:
            groups[name].append(u)
    complete = [p for p in triples.values() if set(p) == {0, 1, 2}]
    counts = {}
    for k in "ABCD":
        accepted = [
            p for p in complete if all(case[k]["correct"] for case in p.values())
        ]
        counts[k] = dict(
            proved_triples=len(accepted),
            same_plan=sum(
                all(p[0][k]["plan"] == p[i][k]["plan"] for i in (1, 2))
                for p in accepted
            ),
        )
    return dict(
        groups={name: describe(items) for name, items in groups.items()},
        triples=len(complete),
        counterfactual=counts,
    )
