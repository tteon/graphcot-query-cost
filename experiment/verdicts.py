"""Post hoc check against a finite set of JSON encodings, on the measurement host."""

import argparse
from collections import Counter
from functools import lru_cache
from hashlib import sha256
from itertools import product
import json
from pathlib import Path

from fixtures import oracle
from workload import cases


@lru_cache(maxsize=96)
def candidates(truth):
    options = {"absent": None}
    if len(truth) > 1:
        options.update(
            dict(
                zip(
                    (
                        "source",
                        "recipient",
                        "witness",
                        "registered",
                        "onward",
                        "destination",
                    ),
                    truth[1:],
                    strict=True,
                )
            )
        )
    if "registered" in options and options["registered"] == options["destination"]:
        del options["registered"]
        options["registered_and_destination"] = options.pop("destination")
    result = {}
    for field, event in options.items():
        answers = ["absent"] if event is None else ["match", "different"]
        for verdict in answers:
            obj = dict(answer=verdict, event=event)
            for order, comma, colon in product(
                (obj, dict(reversed(list(obj.items())))), (",", ", "), (":", ": ")
            ):
                txt = json.dumps(order, separators=(comma, colon))
                key = sha256(txt.encode()).hexdigest()
                value = verdict, field
                if key in result and result[key] != value:
                    raise ValueError("ambiguous field")
                result[key] = value
    return result


def summarize(rows):
    truth = {c.num: oracle(c.graph) for c in cases("test") if c.graph.mode == "linked"}
    counts = Counter()
    causes = Counter()
    by_outcome = Counter()
    for row in rows:
        label = truth[row["index"]]
        by_outcome[label[0] + "/" + row["status"]] += 1
        if not row["proof"] or row["status"] not in ("wrong", "ok"):
            counts["unscored_or_invalid_proof"] += 1
            continue
        if row["correct"]:
            counts["fully_correct"] += 1
            continue
        option = candidates(label).get(row["turns"][1]["response"])
        if option is None:
            counts["unclassified_wrong"] += 1
            continue
        verdict, field = option
        mismatch = verdict != label[0]
        miscited = field != ("absent" if label[0] == "absent" else "source")
        if not mismatch and not miscited:
            raise ValueError("contradicts verdict checker")
        counts[
            "both" if mismatch and miscited else ("verdict" if mismatch else "citation")
        ] += 1
        causes[f"{label[0]}/{verdict}/{field}"] += 1
    return dict(
        totals=dict(counts),
        recognized_errors=dict(causes),
        outcome_status=dict(by_outcome),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    folder = parser.parse_args().path
    records = (folder / "observations.jsonl").read_text().splitlines()
    print(
        json.dumps(
            summarize([json.loads(s) for s in records]), indent=2, sort_keys=True
        )
    )
