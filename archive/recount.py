"""Reproduce the descriptive contrasts from the existing aggregate files only."""

import csv
import json
import sys
from itertools import accumulate
from pathlib import Path

SOURCE = Path(__file__).resolve().parent


def load(name):
    return json.loads((SOURCE / name).read_text(encoding="utf-8"))


def check(ok, detail):
    if not ok:
        raise ValueError(detail)


def observations(plan, data, boot, rank):
    rows = {}
    for profile, windows in plan["windows"].items():
        check(sum(windows) == 256, profile)
        key = f"agent/{profile}/{rank or 'absent'}"
        cell = data[boot][key]
        n = plan["targets"].count(rank) * plan["repeats"]
        for field in ("complete", "aligned", "proved", "strict", "n"):
            check(cell[field] == n, (boot, key, field))
        calls = len(windows)
        if rank:
            calls = (
                next(i for i, end in enumerate(accumulate(windows), 1) if end >= rank)
                + 1
            )
        check(cell["requests"] == {"ok": n * calls}, (boot, key))
        m = cell["metrics"]
        check(m["calls"]["low"] == m["calls"]["high"] == calls, (boot, key))
        rows[profile] = {
            k: m[k]["p50"]
            for k in ("calls", "tokens", "uncached", "prefill", "elapsed")
        }
    return rows


def main():
    plan = load("plan.json")
    data = load("measured.json")["by_cell"]
    check(len(set(plan["dev"])) == len(plan["targets"]) == 6, "seeds")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(
        [
            "boot",
            "apc",
            "rank",
            "base_seeds",
            "sessions_per_profile",
            "metric_p50",
            "early",
            "uniform",
            "late",
            "early_minus_late",
            "pct_vs_late",
        ]
    )
    for boot in plan["boots"]:
        name = boot["cell"]
        if boot["rust"] or boot["k"]:
            continue
        for rank in dict.fromkeys(plan["targets"]):
            rows = observations(plan, data, name, rank)
            n = plan["targets"].count(rank)
            for metric, early in rows["early"].items():
                late = rows["late"][metric]
                writer.writerow(
                    [
                        name,
                        int(boot["apc"]),
                        rank or "absent",
                        n,
                        n * plan["repeats"],
                        metric,
                        early,
                        rows["uniform"][metric],
                        late,
                        round(early - late, 4),
                        round(100 * (early / late - 1), 2),
                    ]
                )


if __name__ == "__main__":
    main()
