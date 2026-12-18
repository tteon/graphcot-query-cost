"""Aggregate-only report; run inside the isolated experiment directory."""

from collections import Counter, defaultdict
from math import ceil
from statistics import median, mean
import json
from pathlib import Path
from plan import CELLS, SEEDS, TARGETS, PROFILES
from client import digest


def stats(xs):
    if not xs:
        return None
    x = sorted(xs)
    return dict(
        n=len(x),
        mean=round(mean(x), 4),
        p50=round(median(x), 4),
        p95=round(x[ceil(0.95 * len(x)) - 1], 4),
        low=round(x[0], 4),
        high=round(x[-1], 4),
    )


def session(block, s):
    c = s["calls"]
    rank = str((s["seed"] - SEEDS[0] + s["rep"]) % 3)
    if c:
        rank = str(c[0]["rank"])
    valid = (
        block["rank_match"]
        and block["apc_match"]
        and block["complete"]
        and all(str(call["rank"]) == rank for call in c)
    )
    delta = block["delta"].get(rank, {}) if valid else {}
    vals = dict(
        pages=s.get("pages", 0),
        calls=len(c),
        reads=len(s["reads"]),
        elapsed=s["ms"],
        model_http=sum(e.get("ms", 0) for e in c),
        db_sum=sum(e["ms"] for e in s["reads"]),
        tokens=sum(e.get("inp", 0) for e in c),
        generated=sum(e.get("out", 0) for e in c),
    )
    if c and all(call.get("cached") is not None for call in c):
        vals["cached"] = sum(e["cached"] for e in c)
        vals["uncached"] = vals["tokens"] - vals["cached"]
    for phase in ("queue", "prefill", "decode"):
        key = f"request_{phase}_time_seconds_sum"
        if key in delta:
            vals[phase] = 1000 * delta[key]
    for k in (
        "prefix_cache_hits_total",
        "prefix_cache_queries_total",
        "num_preemptions_total",
        "spec_decode_num_accepted_tokens_total",
        "spec_decode_num_draft_tokens_total",
    ):
        if k in delta:
            vals[k] = delta[k]
    for k, v in s.get("fanout", {}).items():
        if k.endswith("_ms"):
            vals[k] = v
    ok = (
        s["done"]
        and s.get("terminal") not in ("http", "exception", "timeout")
        and all(call["status"] == "ok" for call in c)
    )
    work = digest(
        [
            sorted((r["op"], r["result"]) for r in s["reads"]),
            [(e.get("body"), e.get("ih"), e.get("out"), e.get("rank")) for e in c],
            s.get("route"),
        ]
    )
    return dict(
        v=vals,
        aligned=valid,
        complete=ok,
        reason=s.get("terminal", "unknown"),
        work=work,
        correct=bool(s.get("correct")),
        strict=bool(s.get("strict")),
        http=[q["status"] for q in c],
    )


def group(rows):
    reasons = Counter(r["reason"] for r in rows)
    measures = defaultdict(list)
    for r in rows:
        for k, v in r["v"].items():
            measures[k].append(v)
    return dict(
        n=len(rows),
        complete=sum(r["complete"] for r in rows),
        aligned=sum(r["aligned"] for r in rows),
        proved=reasons.get("proved", 0),
        strict=sum(r["strict"] for r in rows),
        reasons=dict(reasons),
        requests=dict(Counter(z for r in rows for z in r["http"])),
        metrics={k: stats(v) for k, v in measures.items()},
    )


def analyze(data):
    out = {}
    for cell, table in data.items():
        by = defaultdict(list)
        for (job, seed, rep, profile), r in table.items():
            pos = TARGETS[SEEDS.index(seed)] or "absent"
            by[f"{job}/{profile}/all"].append(r)
            if job == "agent":
                by[f"{job}/{profile}/{pos}"].append(r)
        out[cell] = {k: group(rows) for k, rows in by.items()}
    deltas = {}
    for cell, table in data.items():
        metrics = defaultdict(list)
        for seed in SEEDS:
            for field in ("prefill", "tokens", "elapsed", "model_http", "uncached"):
                pairs = []
                for rep in range(3):
                    left, right = [
                        table.get(("fixed", seed, rep, x)) for x in ("early", "late")
                    ]
                    if (
                        not left
                        or not right
                        or not all(
                            r["complete"] and r["aligned"] and r["v"].get(field, 0) > 0
                            for r in (left, right)
                        )
                    ):
                        continue
                    pairs.append((left["v"][field], right["v"][field]))
                if len(pairs) == 3:
                    a, b = zip(*pairs)
                    metrics[field].append(100 * (median(a) / median(b) - 1))
        deltas[cell] = {k: stats(v) for k, v in metrics.items()}
    comparisons = {}
    for pair in ("NA", "AB", "AD", "BC", "DC"):
        for suffix in ("1", "2"):
            a, b = [data.get(x + suffix, {}) for x in pair]
            for job in ("fixed", "agent"):
                for p in PROFILES:
                    keys = [k for k in a.keys() & b.keys() if k[0] == job and k[3] == p]
                    if not keys:
                        continue
                    exact = [
                        k
                        for k in keys
                        if a[k]["complete"]
                        and b[k]["complete"]
                        and a[k]["aligned"]
                        and b[k]["aligned"]
                        and a[k]["work"] == b[k]["work"]
                    ]
                    comparisons[f"{pair}{suffix}/{job}/{p}"] = dict(
                        pairs=len(keys),
                        same_work=len(exact),
                        gains=sum(
                            b[k]["correct"] and not a[k]["correct"] for k in keys
                        ),
                        losses=sum(
                            a[k]["correct"] and not b[k]["correct"] for k in keys
                        ),
                        matched_p50_delta_pct=round(
                            (
                                median(b[k]["v"]["elapsed"] for k in exact)
                                / median(a[k]["v"]["elapsed"] for k in exact)
                                - 1
                            )
                            * 100,
                            3,
                        )
                        if exact
                        else None,
                    )
    return dict(by_cell=out, fixed_early_vs_late_pct=deltas, comparisons=comparisons)


def load():
    data = {}
    receipts = {}
    for idx, cell in enumerate(CELLS):
        base = Path(f"boot-{idx:02}-{cell}")
        path = base / "blocks.private.jsonl"
        if not path.is_file():
            continue
        table = {}
        n = 0
        aligned = 0
        for line in path.open():
            if not line.endswith("\n"):
                continue
            block = json.loads(line)
            n += 1
            aligned += int(
                block["rank_match"] and block["apc_match"] and block["complete"]
            )
            if block["job"] == "warmup":
                continue
            for s in block["sessions"]:
                k = (block["job"], s["seed"], s["rep"], s["arm"])
                if k in table:
                    raise ValueError("duplicate")
                table[k] = session(block, s)
        data[cell] = table
        receipts[cell] = dict(
            blocks=n,
            reconciled=aligned,
            offers=len(table),
            finished=(base / "finish.json").exists(),
        )
    return dict(receipts=receipts, **analyze(data))


if __name__ == "__main__":
    print(json.dumps(load(), indent=2, sort_keys=True))
