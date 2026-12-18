"""Derive small-cell aggregate checks on the execution host. No row export."""

import argparse
from collections import defaultdict, Counter
from itertools import product
import json
from pathlib import Path
from statistics import median

from score_db import percentiles
from workload import POSITIONS


def summarize(rows):
    cells = defaultdict(list)
    pairs = defaultdict(dict)
    for row in rows:
        key = row["index"], row["rep"]
        group = pairs[key]
        arm = row["arm"]
        if (
            arm in group
            or row["index"] not in range(96, 192)
            or row["rep"] not in range(3)
        ):
            raise ValueError("bad session key")
        group[arm] = row
        cells[row["n"], row["pos"], row["fan"], arm].append(row)
    combos = set(product((32, 128), POSITIONS, (1, 6), "ABCD"))
    if set(cells) != combos or len(pairs) != 288:
        raise ValueError("incomplete run")
    audit = Counter()
    saving = defaultdict(list)
    all_done = defaultdict(list)
    blocks = defaultdict(set)
    trend = defaultdict(Counter)
    graph_ok = Counter()
    for row in rows:
        trend[(row["index"] % 3, row["pos"])][row["status"]] += 1
        graph_ok[row["index"]] += int(row["correct"])

    for (i, _), group in sorted(pairs.items()):
        if set(group) != set("ABCD"):
            raise ValueError("missing arm")
        a, b, c, d = [group[k] for k in "ABCD"]
        if all(row["turns"] for row in (a, b, c)):
            ids = {x["turns"][0]["question"] for x in (a, b, c)}
            if len(ids) != 1:
                raise ValueError("different input in control")
            audit["same_initial_prompt_ABC"] += 1
            audit["same_initial_response_ABC"] += (
                len({x["turns"][0]["response"] for x in (a, b, c)}) == 1
            )
        if all(row["proof"] and len(row["turns"]) == 2 for row in group.values()):
            if len({x["turns"][1]["question"] for x in group.values()}) != 1:
                raise ValueError("different final prompt")
            audit["same_final_prompt_ABCD"] += 1
            audit["same_final_response_ABCD"] += (
                len({x["turns"][1]["response"] for x in group.values()}) == 1
            )
        if b["status"] in ("ok", "wrong") and c["status"] in ("ok", "wrong"):
            blocks[(b["n"], b["pos"], b["fan"])].add(i)
            all_done[i].append(100 * (1 - c["ms"] / b["ms"]))
        if b["correct"] and c["correct"]:
            saving[i].append(100 * (1 - c["ms"] / b["ms"]))
    results = []
    for (n, pos, fan, arm), group in sorted(cells.items()):
        if len(group) != 18 or len({r["index"] for r in group}) != 6:
            raise ValueError("missing cell")
        ok = [r for r in group if r["correct"]]
        done = [r for r in group if r["status"] in ("ok", "wrong")]
        results.append(
            dict(
                n=n,
                pos=pos,
                fan=fan,
                arm=arm,
                sessions=len(group),
                status=dict(Counter(x["status"] for x in group)),
                plans=dict(Counter(x["plan"] for x in group if "plan" in x)),
                http_means_ms=[
                    round(sum(r["turns"][t]["http_ms"] for r in done) / len(done), 5)
                    for t in range(2)
                ]
                if done
                else None,
                queries=sum(r.get("calls", 0) for r in group),
                completed_db_ms=percentiles([r["db_ms"] for r in done])
                if done
                else None,
                correct=len(ok),
                correct_calls=sum(x["calls"] for x in ok),
                correct_db_ms=percentiles([r["db_ms"] for r in ok]) if ok else None,
                completed_ms=percentiles([r["ms"] for r in done]) if done else None,
            )
        )
    # No graph identifiers. One median over successful paired repeats per base.
    return dict(
        checks=dict(audit),
        paired_completed_strata={
            f"{n}/{pos}/{fan}": sorted(round(median(all_done[i]), 7) for i in indices)
            for (n, pos, fan), indices in sorted(blocks.items())
        },
        graph_success_frequency=dict(Counter(graph_ok.values())),
        wording_position_status={f"{i}/{p}": dict(v) for (i, p), v in trend.items()},
        all_completed_by_arm={
            arm: dict(
                db_ms=percentiles(
                    [
                        r["db_ms"]
                        for r in rows
                        if r["arm"] == arm and r["status"] in ("ok", "wrong")
                    ]
                ),
                calls=percentiles(
                    [
                        r["calls"]
                        for r in rows
                        if r["arm"] == arm and r["status"] in ("ok", "wrong")
                    ]
                ),
            )
            for arm in "ABCD"
        },
        bc_completed_graph_savings_pct=sorted(
            round(median(v), 7) for v in all_done.values()
        ),
        cells=results,
        bc_graph_savings_pct=sorted(round(median(v), 7) for v in saving.values()),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    folder = parser.parse_args().path
    lines = (folder / "observations.jsonl").read_text().splitlines()
    print(
        json.dumps(summarize([json.loads(s) for s in lines]), indent=2, sort_keys=True)
    )
