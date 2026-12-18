"""Recompute the paired database analysis from public, synthetic aggregates."""

import argparse
from collections import defaultdict
from itertools import groupby
import json
from math import ceil
from pathlib import Path
from random import Random
from statistics import median, mean
from workload import PLANS


def percentiles(xs):
    return dict(
        p50=round(median(xs), 5),
        p95=round(sorted(xs)[ceil(0.95 * len(xs)) - 1], 5),
        mean=round(mean(xs), 5),
    )


def blocks(path):
    done = json.loads((path / "done.json").read_text())
    groups = defaultdict(list)
    profiles = {}
    for line in (path / "profile.jsonl").read_text().splitlines():
        x = json.loads(line)
        k = (x["index"], x["plan"])
        if k in profiles or not x["proof"] or x["hits"] < 1:
            raise ValueError("profile")
        profiles[k] = x
    for line in (path / "times.jsonl").read_text().splitlines():
        x = json.loads(line)
        p = profiles[x["index"], x["plan"]]
        if (
            not x["proof"]
            or x["db_ms"] <= 0
            or any(
                x[k] != p[k] for k in ("calls", "records", "kind", "fan", "pos", "n")
            )
        ):
            raise ValueError("coverage")
        groups[x["index"], x["plan"]].append(x)
    count = done["base_graphs"]
    if (
        len(profiles) != 3 * count
        or len(groups) != len(profiles)
        or count != (192 if done["split"] == "test" else 6)
    ):
        raise ValueError("sizes")
    bases = []
    for i in range(count):
        b = {"idx": i}
        for plan in PLANS:
            rows = groups[i, plan]
            for attr in ("repeat", "slot"):
                if sorted(x[attr] for x in rows) != [0, 1, 2]:
                    raise ValueError("balance")
            if plan == "point":
                b.update({k: rows[0][k] for k in ("kind", "fan", "pos", "n")})
            times = [x["db_ms"] for x in rows]
            b[plan] = dict(
                ms=median(times),
                ranges=(max(times) - min(times)) / median(times),
                calls=rows[0]["calls"],
                hits=profiles[i, plan]["hits"],
                records=rows[0]["records"],
            )
        bases.append(b)
    return bases


def group(xs, resample=False):
    def compare(b, delay=0.0):
        def cost(name):
            return b[name]["ms"] + delay * b[name]["calls"]

        return 100 * (1 - cost("fused") / cost("batch"))

    obj = dict(bases=len(xs))
    for p in PLANS:
        obj[p] = {
            m: percentiles([b[p][m] for b in xs])
            for m in ("ms", "calls", "hits", "records")
        }
    obj["median_saving_pct"] = {
        str(d): round(median(compare(b, d) for b in xs), 4) for d in (0, 2, 10)
    }
    obj["fused_faster"] = sum(compare(b) > 0 for b in xs)
    obj["variation_pct"] = round(
        100 * median(b[p]["ranges"] for b in xs for p in ("batch", "fused")), 4
    )
    if resample:

        def key(b):
            return (b["n"], b["pos"], b["fan"])

        strata = [
            [compare(b) for b in members]
            for _, members in groupby(sorted(xs, key=key), key)
        ]
        if len(strata) != 16 or any(len(s) != 6 for s in strata):
            raise ValueError("missing strata")
        rng = Random(501)
        values = sorted(
            median(v for s in strata for v in rng.choices(s, k=len(s)))
            for _ in range(10000)
        )
        obj["ci95"] = [round(values[i], 4) for i in (249, 9749)]
        obj["threshold_pass"] = (
            obj["median_saving_pct"]["0"] > max(10, obj["variation_pct"])
            and obj["ci95"][0] > 0
        )
    return obj


def summarize(path):
    bases = blocks(path)
    sub = defaultdict(list)
    for b in bases:
        typ = b["kind"]
        for k in (
            typ,
            typ + "/" + b["pos"],
            typ + "/fan" + str(b["fan"]),
            typ + "/size" + str(b["n"]),
            f"{typ}/{b['n']}/{b['pos']}/{b['fan']}",
        ):
            sub[k].append(b)
    return {k: group(v, k == "linked" and len(bases) == 192) for k, v in sub.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    print(json.dumps(summarize(parser.parse_args().path), sort_keys=True, indent=2))
