"""Warm, serial, paired database trial. Profiling is a separate pass."""

from pathlib import Path
from itertools import permutations
from random import Random
import json
import argparse
from graphdb import embedded
from fixtures import oracle
from strategy import execute
from workload import PLANS, cases


def emit(fp, item):
    print(json.dumps(item, sort_keys=True), file=fp, flush=True)


def trial(split, out):
    cohort = cases(split)
    expected = {c.num: oracle(c.graph) for c in cohort}
    orders = list(permutations(PLANS))
    choices = {}
    rng = Random(72019)
    for i in range(0, len(cohort), 6):
        codes = list(range(6))
        rng.shuffle(codes)
        for j, num in enumerate(codes):
            choices[i + j] = orders[num]
    with embedded() as db:
        for c in cohort:
            db.load(c.graph)

        def run(c, plan, profile=False):
            answer, stats = execute(db, c.graph, plan, profile=profile)
            if answer != expected[c.num]:
                raise ValueError((c.num, plan, "proof mismatch"))
            return stats

        for c in cohort:
            for plan in choices[c.num]:
                run(c, plan)
        with (out / "times.jsonl").open("x") as fp:
            for rep in range(3):
                shuffled = cohort.copy()
                rng.shuffle(shuffled)
                for i, c in enumerate(shuffled):
                    seq = choices[c.num]
                    for slot, plan in enumerate(seq[rep:] + seq[:rep]):
                        stats = run(c, plan)
                        emit(
                            fp,
                            c.meta()
                            | dict(
                                plan=plan, repeat=rep, block=i, slot=slot, proof=True
                            )
                            | stats,
                        )
                print("completed timed repeat", rep + 1, flush=True)
        with (out / "profile.jsonl").open("x") as fp:
            for c in cohort:
                for plan in PLANS:
                    stats = run(c, plan, True)
                    emit(fp, c.meta() | dict(plan=plan, proof=True) | stats)
    (out / "done.json").write_text(
        json.dumps(
            dict(split=split, base_graphs=len(cohort), proof_checks=15 * len(cohort))
        )
        + "\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--split", choices=("dev", "test"), default="dev")
    opts = parser.parse_args()
    opts.output.mkdir(exist_ok=False)
    trial(opts.split, opts.output)
