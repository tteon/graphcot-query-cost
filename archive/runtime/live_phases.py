"""Additive client timings, wave throughput and endpoint controls for the study."""

from collections import defaultdict, Counter
from pathlib import Path
import json
from plan import CELLS, TARGETS, SEEDS
from summarize import stats, session


def main():
    buckets = defaultdict(lambda: defaultdict(list))
    endpoints = defaultdict(list)
    roles = defaultdict(Counter)
    proofs = Counter()
    for idx, cell in enumerate(CELLS):
        path = Path(f"boot-{idx:02}-{cell}/blocks.private.jsonl")
        if not path.is_file():
            continue
        for line in path.open():
            if not line.endswith("\n"):
                continue
            block = json.loads(line)
            job = block["job"]
            if job == "warmup":
                continue
            keys = [job, cell + "/" + job, cell[0] + "/" + job]
            for key in keys:
                buckets[key]["wave_s"].append(block["elapsed"])
                proofs[key] += sum(bool(s.get("correct")) for s in block["sessions"])
            for s in block["sessions"]:
                r = session(block, s)
                vals = r["v"]
                profile = s["arm"]
                calls = s["calls"]
                pos = str(TARGETS[SEEDS.index(s["seed"])] or "absent")
                pages = [v for v in s["reads"] if v["op"] == "page"]
                db_critical = sum(v["ms"] for v in pages) + vals.get("span_ms", 0)
                other = s["ms"] - vals["model_http"] - db_critical
                series = keys + [
                    f"{cell[0]}/{job}/{profile}",
                    f"{cell}/{job}/{profile}",
                ]
                if job == "agent":
                    series += [f"{cell[0]}/{pos}/{profile}", f"{cell}/{pos}/{profile}"]
                    for c in calls:
                        roles[cell][c.get("action", "missing")] += 1
                if job == "fixed" and r["complete"]:
                    for point, action in (("first", calls[0]), ("last", calls[-1])):
                        endpoints[(cell, s["seed"], s["rep"], point)].append(
                            (
                                action["rank"],
                                action["body"],
                                action.get("ih"),
                                action.get("out"),
                            )
                        )
                for key in series:
                    v = buckets[key]
                    if r["complete"] and calls:
                        v["first_ms"].append(calls[0]["ms"])
                        v["last_ms"].append(calls[-1]["ms"])
                    for name, value in (
                        ("db_wall_ms", db_critical),
                        ("other_ms", other),
                        ("e2e_ms", s["ms"]),
                        ("model_http_ms", vals["model_http"]),
                        ("output_tokens", vals["generated"]),
                        ("inputs", vals["tokens"]),
                        ("visible_rows", sum(q["n"] for q in pages)),
                    ):
                        v[name].append(value)
                    if "prefill" in vals and "decode" in vals and "queue" in vals:
                        for phase in ("prefill", "decode", "queue"):
                            v[phase + "_ms"].append(vals[phase])
                        v["unattributed_http_ms"].append(
                            vals["model_http"]
                            - sum(vals[n] for n in ("prefill", "decode", "queue"))
                        )
                    if len(calls) > 1 and all("common" in c for c in calls[1:]):
                        v["shared_adjacent_tokens"].append(
                            sum(c["common"] for c in calls[1:])
                        )
    controls = defaultdict(Counter)
    for (cell, _, _, point), ee in endpoints.items():
        controls[cell][point + "_total"] += 1
        controls[cell][point + "_same_body_rank_length"] += int(
            len(ee) == 3 and len({(v[0], v[1], v[3]) for v in ee}) == 1
        )
        controls[cell][point + "_same_ids"] += int(
            len(ee) == 3 and len(set(ee)) == 1 and bool(ee[0][2])
        )
    results = {}
    for key, v in buckets.items():
        record = {k: stats(values) for k, values in v.items()}
        if "wave_s" in v:
            seconds = sum(v["wave_s"])
            record.update(
                total_wave_s=round(seconds, 4),
                output_per_active_s=round(sum(v["output_tokens"]) / seconds, 4),
            )
            if key.endswith("agent"):
                record["proved_per_active_s"] = round(proofs[key] / seconds, 4)
        results[key] = record
    print(
        json.dumps(
            dict(cells=results, endpoint_controls=controls, agent_actions=roles),
            sort_keys=True,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
