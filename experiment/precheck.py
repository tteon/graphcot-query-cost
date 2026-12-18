"""Development-only semantic checks. No scored TEST read or timing output."""

from collections import Counter
import json
from graphdb import embedded
from fixtures import oracle
from qualify import boundaries
from strategy import execute
from workload import PLANS, cases


def main():
    stats = Counter()
    with embedded() as db:
        for g, truth in list(boundaries()) + [
            (c.graph, oracle(c.graph)) for c in cases("dev")
        ]:
            db.load(g)
            for p in PLANS:
                for profile in (False, True):
                    proof, metrics = execute(
                        db, g, p, profile=profile, size=1 if g.name == "ties" else 8
                    )
                    if proof != truth:
                        raise ValueError((g.name, p, proof, truth))
                    if profile and (not metrics["operators"] or metrics["hits"] <= 0):
                        raise ValueError("no db hits")
                    stats["profiled" if profile else "regular"] += 1
                    if p == "fused" and metrics["calls"] != 1:
                        raise ValueError("query count")
            stats["graphs"] += 1
    print(json.dumps(stats, sort_keys=True))


if __name__ == "__main__":
    main()
