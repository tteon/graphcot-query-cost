"""Rank-stratified, counterbalanced triplets with one independent session per DP."""

import asyncio
import json
from pathlib import Path
from random import Random
import sys
import httpx
from plan import SEEDS, PROFILES, ORDERS, CELLS
from ledger import driver, check, graph_name, params
from client import Harness, compact
from work import episode, expected_cases


def waves(rep, backwards):
    # Same shape on all ranks avoids mixed prefill/EP interference. The two
    # triplets include the early-hit, late-hit and absence strata on every wave.
    indices = [0, 1]
    Random(710 + rep).shuffle(indices)
    for ix in indices[::-1] if backwards else indices:
        group = range(ix, 6, 2)
        permutation = ((0, 3, 4), (1, 2, 5))[ix][rep]
        order = ORDERS[permutation]
        for profile in order[::-1] if backwards else order:
            yield [(SEEDS[i], profile, (j + rep) % 3) for j, i in enumerate(group)]


async def boot(db, client, cell, out):
    h = Harness(client, db, cell, out)
    expect = expected_cases(SEEDS, PROFILES)
    async with h.block("warmup", -1):
        for n in (1, 8, 64):
            for rank in range(3):
                s = h.new("excluded", -1, SEEDS[rank], rank)
                rows = await s.db("page", params(graph_name(s.seed, "uniform"), 0))
                await s.ask("Warm up. " + compact(rows), n)
                s.finish()
                check(s.prime_ok(), "warmup")
    for rep in range(3):
        kinds = ["fixed", "agent"]
        if (rep + (cell[-1] == "2")) % 2:
            kinds.reverse()
        for kind in kinds:
            healthy = 0
            for jobs in waves(rep, cell[-1] == "2"):
                async with h.block(kind, rep):
                    sessions = [
                        h.new(profile, rep, seed, rank) for seed, profile, rank in jobs
                    ]
                    await asyncio.gather(
                        *(
                            episode(s, s.arm, kind, expect[s.seed, s.arm])
                            for s in sessions
                        )
                    )
                    healthy += sum(s.prime_ok() for s in sessions)
            # Retain invalid answers and parser failures. Stop only for a broken service.
            check(healthy > 0, "all HTTP sessions failed")
    (out / "finish.json").write_text(json.dumps(dict(blocks=h.blocks)))


async def main():
    cell, folder = sys.argv[1:3]
    check(cell in CELLS, "invalid cell")
    async with (
        driver() as db,
        httpx.AsyncClient(
            base_url="http://127.0.0.1:8010", trust_env=False, timeout=75
        ) as client,
    ):
        await boot(db, client, cell, Path(folder))


if __name__ == "__main__":
    asyncio.run(main())
