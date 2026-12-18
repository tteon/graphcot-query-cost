"""Aggregate completed blocks. Keep every attempted outcome in its denominator."""

from collections import Counter, defaultdict
import json
from pathlib import Path
from statistics import median, mean
from random import Random
import argparse

from score_db import percentiles
from workload import ORDERS, PLANS


def stats(rows):
    completed = [x for x in rows if x["status"] in ("ok", "wrong")]
    turns = [t for x in rows for t in x["turns"]]
    cached = [t["cached"] for t in turns if t["cached"] is not None]
    inputs = sum(t["inp"] for t in turns)
    plans = Counter(x["plan"] for x in rows if "plan" in x)
    status = Counter(x["status"] for x in rows)
    matched = [x for x in rows if x["correct"]]
    count = len(rows)
    result = dict(
        n=count,
        status=dict(status),
        completed=len(completed),
        proof=sum(x["proof"] for x in rows),
        correct=len(matched),
        timed_out=status["timeout"],
        timeout_at_least_5pct=count > 0 and status["timeout"] >= 0.05 * count,
        choices=dict(plans),
        proposals=dict(Counter(x["proposed"] for x in rows if "proposed" in x)),
        requests=sum(x["requested"] for x in rows),
        inp=inputs,
        out=sum(t["out"] for t in turns),
        capped=sum(t["limit"] for t in turns),
        cache_observed_turns=len(cached),
        cached=sum(cached) if len(cached) == len(turns) else None,
        completed_ms=percentiles([x["ms"] for x in completed]) if completed else None,
        correct_db_ms=percentiles([x["db_ms"] for x in matched]) if matched else None,
        correct_calls=percentiles([x["calls"] for x in matched]) if matched else None,
    )
    engine = defaultdict(list)
    for x in rows:
        for name, value in x.get("engine", {}).items():
            engine[name].append(value)
    result["engine"] = {
        name: dict(covered_sessions=len(v), total=round(sum(v), 7))
        for name, v in engine.items()
    }
    return result


def paired(rows, low, high):
    groups = defaultdict(dict)
    for x in rows:
        if x["arm"] in (low, high):
            groups[x["index"], x["rep"]][x["arm"]] = x
    complete = 0
    by_size = defaultdict(list)
    quality = defaultdict(list)
    times = defaultdict(list)
    same = defaultdict(list)
    for (i, r), group in groups.items():
        if set(group) != {low, high}:
            raise ValueError("broken pairing")
        a, b = group[low], group[high]
        if i not in quality:
            by_size[(a["n"], a["pos"], a["fan"])].append(i)
        quality[i].append(int(b["correct"]) - int(a["correct"]))
        if a["correct"] and b["correct"]:
            complete += 1
            delta = 100 * (1 - b["ms"] / a["ms"])
            times[i].append(delta)
            if a["turns"][1]["question"] != b["turns"][1]["question"]:
                raise ValueError("unequal evidence prompts")
            if low == "B" and high == "C":
                keys = ("question", "response", "inp", "out")
                if all(
                    x[k] == y[k]
                    for x, y in zip(a["turns"], b["turns"], strict=True)
                    for k in keys
                ):
                    same[i].append(delta)

    def summary(table):
        x = [median(v) for v in table.values()]
        return dict(
            graphs=len(x),
            pairs=sum(map(len, table.values())),
            median_saving_pct=round(median(x), 4) if x else None,
        )

    base = {i: 100 * mean(v) for i, v in quality.items()}
    rng = Random(81901)
    values = []
    if len(base) == 96:
        if len(by_size) != 16 or any(len(v) != 6 for v in by_size.values()):
            raise ValueError("incorrect strata")
        for _ in range(10000):
            values.append(
                sum(
                    base[i]
                    for members in by_size.values()
                    for i in rng.choices(members, k=len(members))
                )
                / len(base)
            )
        values.sort()
    return dict(
        pairs=len(groups),
        both_correct=complete,
        quality_pp=round(mean(base.values()), 4),
        ci95_pp=[round(values[i], 4) for i in (249, 9749)] if values else None,
        discordant=sum(d != 0 for v in quality.values() for d in v),
        both_correct_timing=summary(times),
        identical_work=summary(same) if low == "B" else None,
    )


def summarize(folder):
    manifest = json.loads((folder / "summary.json").read_text())
    records = [
        json.loads(s) for s in (folder / "observations.jsonl").read_text().splitlines()
    ]
    if (
        len(records) != manifest["sessions"]
        or Counter(x["status"] for x in records) != manifest["status"]
    ):
        raise ValueError("terminal accounting")
    if sum(x["requested"] for x in records) + manifest["setup"] != manifest["sent"]:
        raise ValueError("HTTP total")
    live = manifest["live"]
    n = manifest["cohort"]
    if live and (
        n != 96
        or manifest["sent"] != manifest["engine_terminals"]
        or manifest["sent"] > 2352
    ):
        raise ValueError("serving receipt")
    keys = set()
    results = {}
    repeats = manifest["finished_reps"]
    for row in records:
        k = (row["index"], row["rep"], row["arm"])
        if (
            k in keys
            or row["arm"] != ORDERS[(k[0] + k[1]) % 4][row["slot"]]
            or row["rank"] != (k[0] + k[1]) % 3
        ):
            raise ValueError("ordering")
        if row.get("plan") not in (*PLANS, None) or (
            row["correct"]
            and (not row["proof"] or row["status"] != "ok" or len(row["turns"]) != 2)
        ):
            raise ValueError("unproven")
        keys.add(k)
    full = [x for x in records if x["rep"] < repeats]
    if len(full) != repeats * n * 4 or repeats > 3:
        raise ValueError("repeat cardinality")
    if live and {x["index"] for x in full} != set(range(96, 192)) and full:
        raise ValueError("missing graphs")
    for a in "ABCD":
        rows = [x for x in records if x["arm"] == a]
        results[a] = stats(rows)
        results[a]["repeats"] = [
            stats([x for x in rows if x["rep"] == r]) for r in range(repeats)
        ]
    return dict(
        manifest=manifest,
        by_arm=results,
        planned=12 * n,
        unoffered=12 * n - len(records),
        complete_blocks_only={k: paired(full, *k) for k in ("BC", "AD")}
        if repeats
        else {},
        window_gpu_seconds=round(3 * manifest["active_s"], 3) if live else None,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    print(json.dumps(summarize(parser.parse_args().path), indent=2, sort_keys=True))
