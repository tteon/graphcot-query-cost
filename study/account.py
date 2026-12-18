"""Post hoc count of logical Cypher calls for A. No model or DB execution."""

from collections import Counter, defaultdict
from math import ceil
from pathlib import Path
import json
import sys

from fixtures import families, oracle


def extract(path):
    from analysis import summarize

    units = [json.loads(row) for row in path.read_text().splitlines()]
    original = json.loads(path.with_name("aggregate.json").read_text())
    if original["results"] != summarize(units):
        raise ValueError("Cannot reproduce path counts")
    graphs = list(families())
    expected = {(i, j, r) for i in range(24) for j in range(3) for r in range(3)}
    bins = Counter()
    extra = Counter()
    for unit in units:
        i, j, r = (unit[k] for k in ("cluster", "world", "rep"))
        expected.remove((i, j, r))
        g = graphs[i][j]
        a = unit["paths"]["A"]
        if not a["correct"] or g.mode != a["plan"][0]:
            raise ValueError("This accounting applies only to qualified initial plans")
        truth = oracle(g)
        payments = sorted(e for e in g.edges if e.src == 1 and g.lo <= e.ms < g.hi)
        hit = truth[0] != "absent"
        visited = (
            next(k for k, e in enumerate(payments, 1) if e.eid == truth[1])
            if hit
            else len(payments)
        )
        bins[g.mode, visited, int(hit), a["plan"][2]] += 1
        extra[unit["extra"]] += 1
    if expected:
        raise ValueError("Missing draws")
    return dict(
        extra_requests_histogram={str(k): v for k, v in sorted(extra.items())},
        initial=[
            dict(mode=m, examined=n, positive=bool(hit), plan=p, count=v)
            for (m, n, hit, p), v in sorted(bins.items())
        ],
    )


def count(histogram):
    costs = defaultdict(Counter)
    for b in histogram["initial"]:
        n, h, mode, k = b["examined"], int(b["positive"]), b["mode"], b["count"]
        for group in (mode, "overall"):
            v = costs[group]
            v["draws"] += k
            v["diagnostic"] += k * (1 + 4 * int(mode == "linked"))
            v["all_fused"] += k
            v["all_select"] += k * (1 + h)
            if b["plan"] == "keyset":
                v["pages"] += k * ceil(n / 4)
                v["witnesses"] += k * n * int(mode == "linked")
                v["details"] += k * h
            elif b["plan"] == "fused":
                v["joint"] += k
            elif b["plan"] == "select":
                v["select"] += k
                v["details"] += k * h
            else:
                raise ValueError("physical choice")
    for v in costs.values():
        v["initial_plan_calls"] = sum(
            v[t] for t in ("pages", "witnesses", "details", "joint", "select")
        )
    return dict(costs)


if __name__ == "__main__":
    p = Path(sys.argv[1])
    result = extract(p) if p.suffix == ".jsonl" else count(json.loads(p.read_text()))
    print(json.dumps(result, indent=2, sort_keys=True))
