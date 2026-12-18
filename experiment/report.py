"""Rebuild the database summary and check cross-table identities without a JVM."""

from collections import Counter, defaultdict
import json
from random import Random
from pathlib import Path
from statistics import median

from score_db import group
from workload import cases

HERE = Path(__file__).resolve().parents[1] / "results"


def read(name):
    return json.loads((HERE / name).read_text())


def check_database():
    data = read("db-graphs.json")
    sub = defaultdict(list)
    for case, b in zip(cases("test"), data, strict=True):
        m = case.meta()
        assert b["idx"] == m.pop("index")
        assert all(b[k] == v for k, v in m.items())
        typ, pos, n = b["kind"], b["pos"], b["n"]
        rank = {"early": 2, "middle": n // 2, "last": n, "absent": n}[pos]
        pages = (rank + 7) // 8
        end = int(pos != "absent")
        assert b["point"]["calls"] == pages + end + (rank if typ == "linked" else 0)
        assert b["batch"]["calls"] == pages * (1 + int(typ == "linked")) + end
        assert b["fused"]["calls"] == 1
        for label in (
            typ,
            f"{typ}/{pos}",
            f"{typ}/fan{b['fan']}",
            f"{typ}/size{n}",
            f"{typ}/{n}/{pos}/{b['fan']}",
        ):
            sub[label].append(b)
    fresh = {k: group(v, k == "linked") for k, v in sub.items()}
    assert fresh == read("db-summary.json")
    print(
        "DB aggregate verified",
        len(data),
        "graphs",
        fresh["linked"]["median_saving_pct"]["0"],
        fresh["linked"]["ci95"],
    )


def check_service():
    info = read("serving.json")
    aux = read("strata.json")
    post = read("verdicts.json")
    m = info["manifest"]
    assert m["live"] and m["finished_reps"] == 3 and m["sessions"] == 1152
    assert (
        m["sent"]
        == m["engine_terminals"]
        == m["setup"] + sum(a["requests"] for a in info["by_arm"].values())
    )
    assert (
        sum(post["totals"].values())
        == sum(post["outcome_status"].values())
        == m["sessions"]
    )
    assert post["totals"]["fully_correct"] == m["status"]["ok"]
    assert sum(post["recognized_errors"].values()) + post["totals"].get(
        "unclassified_wrong", 0
    ) == m["status"].get("wrong", 0)
    assert sum(map(int, aux["graph_success_frequency"].values())) == 96
    assert (
        sum(int(k) * v for k, v in aux["graph_success_frequency"].items())
        == m["status"]["ok"]
    )
    total = Counter()
    for arm, row in info["by_arm"].items():
        cells = [c for c in aux["cells"] if c["arm"] == arm]
        assert len(cells) == 16 and sum(c["sessions"] for c in cells) == row["n"] == 288
        assert (
            sum(c["correct"] for c in cells)
            == row["correct"]
            == sum(r["correct"] for r in row["repeats"])
        )
        for field, name in (("status", "status"), ("plans", "choices")):
            assert sum((Counter(c[field]) for c in cells), Counter()) == row[name]
        total.update(row["status"])
        print(
            arm,
            row["correct"],
            "/",
            row["n"],
            "correct, session ms",
            row["completed_ms"],
            "queries",
            sum(c["queries"] for c in cells),
        )
    assert dict(total) == m["status"]
    bc = info["complete_blocks_only"]["BC"]["both_correct_timing"]
    assert round(median(aux["bc_graph_savings_pct"]), 4) == bc["median_saving_pct"]
    print(
        "Paired B to C median savings (%)",
        "both correct",
        bc["median_saving_pct"],
        "all completed",
        round(median(aux["bc_completed_graph_savings_pct"]), 4),
    )
    strata = [v for _, v in sorted(aux["paired_completed_strata"].items())]
    assert len(strata) == 16 and all(len(cell) == 6 for cell in strata)
    assert (
        sorted(v for cell in strata for v in cell)
        == aux["bc_completed_graph_savings_pct"]
    )
    rand = Random(8102)
    resamples = sorted(
        median(v for cell in strata for v in rand.choices(cell, k=6))
        for _ in range(10000)
    )
    print("Exploratory completed session interval, %", resamples[249], resamples[9749])
    print("Final-answer diagnostics", post["totals"])


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Do not use optimized Python with these checks")
    check_database()
    check_service()
