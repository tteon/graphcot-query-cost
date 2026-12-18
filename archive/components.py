"""Reconstruct the pooled descriptive means in Table 1."""

import csv
import json
from pathlib import Path
import sys


def main():
    cells = json.loads(Path(__file__).with_name("phases.json").read_text())["cells"]
    fields = (
        "output_tokens",
        "prefill_ms",
        "decode_ms",
        "db_wall_ms",
        "queue_ms",
        "e2e_ms",
    )
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(["apc", "rank", "profile", *fields])
    for key in ("N", "A"):
        for rank in (85, 249):
            for profile in ("late", "early"):
                row = cells[f"{key}/{rank}/{profile}"]
                for field in fields:
                    if row[field]["n"] != 12:
                        raise ValueError(field)
                    means = [
                        cells[f"{key}{n}/{rank}/{profile}"][field]["mean"]
                        for n in (1, 2)
                    ]
                    if abs(sum(means) / 2 - row[field]["mean"]) > 0.00011:
                        raise ValueError("Pooling mismatch")
                out.writerow(
                    [
                        int(key == "A"),
                        rank,
                        profile,
                        *[f"{row[k]['mean']:.1f}" for k in fields],
                    ]
                )


if __name__ == "__main__":
    main()
