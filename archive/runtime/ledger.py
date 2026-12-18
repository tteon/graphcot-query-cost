"""Deterministic synthetic graph, data guards and real one-hop/verification Cypher."""

from collections import Counter
import asyncio
import json
from pathlib import Path
from random import Random
from time import perf_counter
import sys
from neo4j import AsyncGraphDatabase, READ_ACCESS, WRITE_ACCESS
from plan import SEEDS, TARGETS, COUNTS, PROFILES

T = 1700000000000
WINDOW = 32
TEMPLATES = {
    "page": """MATCH (:Account {graph:$g,id:1})-[p:PAY]->(b:Account)
WHERE p.ts >= $lo AND p.ts < $hi RETURN p.id AS event,b.id AS recipient
ORDER BY p.ts,event LIMIT 33""",
    "settlement": """MATCH (:Account {graph:$g,id:1})-[p:PAY]->(b)-[:SETTLES_TO]->(d:Account)
WHERE p.id=$event RETURN d.id AS settlement""",
    "onward": """MATCH (:Account {graph:$g,id:1})-[p:PAY]->(b)-[q:PAY]->(d:Account)
WHERE p.id=$event AND q.ts>p.ts RETURN q.id AS id,d.id AS destination
ORDER BY q.ts,id LIMIT 1""",
}


def check(test, reason):
    if not test:
        raise ValueError(reason)


def graph_name(seed, profile):
    check(seed in SEEDS and profile in PROFILES, "dev scope")
    return f"{seed}-{profile}"


def params(g, page):
    check(0 <= page < 16, "window")
    return dict(g=g, lo=T + page * WINDOW, hi=T + (page + 1) * WINDOW)


def case(seed, profile):
    rng = Random(seed)
    idx = SEEDS.index(seed)
    pos = TARGETS[idx]
    dest = rng.sample(range(1000, 9000), 256)
    ids = rng.sample(range(10000, 99999), 256)
    if pos:
        dest[pos - 1] = 9999
    # Each receiver has two registered relationships, including decoy receivers.
    accounts = rng.sample(range(11000, 19000), 256)
    times = [
        T + WINDOW * i + j for i, n in enumerate(COUNTS[profile]) for j in range(n)
    ]
    out = [(1, b, t, ev, "PAY") for b, t, ev in zip(dest, times, ids, strict=True)]
    extra = []
    for k, b in enumerate(dest):
        matched = bool(rng.getrandbits(1)) if b != 9999 else idx % 2 == 0
        dst = accounts[k] if matched else accounts[(k + 1) % 256]
        extra.extend(
            [
                (b, accounts[k], T - 1, 200000 + k, "SETTLES_TO"),
                (b, dst, T + 1000 + k, 300000 + k, "PAY"),
            ]
        )
    return out + extra


def cases():
    for seed in SEEDS:
        for profile in PROFILES:
            yield graph_name(seed, profile), case(seed, profile)


def oracle(edges, op, p):
    if op == "page":
        return [
            [i, b]
            for a, b, t, i, r in sorted(edges, key=lambda e: (e[2], e[3]))
            if a == 1 and r == "PAY" and p["lo"] <= t < p["hi"]
        ]
    event = next((e for e in edges if e[0] == 1 and e[3] == p["event"]), None)
    if not event:
        return []
    if op == "settlement":
        return [[b] for a, b, t, i, r in edges if a == event[1] and r == "SETTLES_TO"]
    check(op == "onward", "unexpected")
    return [
        [i, b]
        for a, b, t, i, r in sorted(edges, key=lambda e: (e[2], e[3]))
        if a == event[1] and r == "PAY" and t > event[2]
    ][:1]


def probes(g, edges):
    for i in range(16):
        yield "page", params(g, i)
    for e in [edges[j][3] for j in (0, 84, 248, 255)] + [-7]:
        for name in ("settlement", "onward"):
            yield name, dict(g=g, event=e)


def answers(seed, profile):
    g = graph_name(seed, profile)
    edges = case(seed, profile)
    for j in range(16):
        for event, recipient in oracle(edges, "page", params(g, j)):
            if recipient == 9999:
                p = dict(g=g, event=event)
                a = oracle(edges, "settlement", p)
                b = oracle(edges, "onward", p)
                return j + 1, event, "match" if a[0][0] == b[0][1] else "different"
    return 16, None, "absent"


def driver():
    pid = int(Path("database/run/neo4j.pid").read_text())
    check(
        str(Path.cwd() / "database").encode()
        in Path(f"/proc/{pid}/cmdline").read_bytes(),
        "wrong server",
    )
    return AsyncGraphDatabase.driver(
        "bolt://127.0.0.1:17696",
        auth=("neo4j", Path("db.auth").read_text().strip()),
        max_connection_pool_size=80,
        connection_timeout=5,
        max_transaction_retry_time=0,
    )


async def query(db, text, p=None, write=False):
    async with db.session(
        database="neo4j", default_access_mode=WRITE_ACCESS if write else READ_ACCESS
    ) as s:
        res = await s.run(text, p or {})
        return await res.values()


async def read(db, op, p):
    start = perf_counter()
    rows = await query(db, TEMPLATES[op], p)
    return rows, 1000 * (perf_counter() - start)


async def init(db, data):
    check(await query(db, "MATCH (a) RETURN count(a)") == [[0]], "nonempty DB")
    await query(
        db,
        "CREATE CONSTRAINT account_unique FOR (n:Account) REQUIRE (n.graph,n.id) IS UNIQUE",
        write=True,
    )
    await query(db, "CALL db.awaitIndexes(60)", write=True)
    nodes = [
        dict(g=g, i=i)
        for g, edges in data
        for i in sorted({x for a, b, *_ in edges for x in (a, b)})
    ]
    await query(
        db,
        "UNWIND $rows AS row CREATE (:Account {graph:row.g, id:row.i})",
        dict(rows=nodes),
        True,
    )
    for rel in ("PAY", "SETTLES_TO"):
        rows = [
            dict(g=g, a=a, b=b, t=t, i=i)
            for g, edges in data
            for a, b, t, i, k in edges
            if k == rel
        ]
        result = await query(
            db,
            f"""UNWIND $rows AS row
            MATCH (a:Account {{graph:row.g,id:row.a}}),(b:Account {{graph:row.g,id:row.b}})
            CREATE (a)-[r:{rel} {{ts:row.t,id:row.i}}]->(b) RETURN count(r)""",
            dict(rows=rows),
            True,
        )
        check(result == [[len(rows)]], "unbound edges")


async def verify(db, data):
    edge_count = sum(len(edges) for _, edges in data)
    check(
        await query(db, "MATCH ()-[r]->() RETURN count(r)") == [[edge_count]],
        "edge count",
    )
    counts = Counter()
    plans = {}
    for g, edges in data:
        for op, p in probes(g, edges):
            rows, _ = await read(db, op, p)
            check(rows == oracle(edges, op, p), "template discrepancy " + op)
            counts[op] += 1
            if op not in plans:
                async with db.session(
                    database="neo4j", default_access_mode=READ_ACCESS
                ) as s:
                    summary = await (
                        await s.run("PROFILE " + TEMPLATES[op], p)
                    ).consume()

                    def visit(node):
                        yield node
                        for child in node.get("children", []):
                            yield from visit(child)

                    nodes = list(visit(summary.profile))
                    plans[op] = dict(
                        operators=[n["operatorType"] for n in nodes],
                        hits=sum(n["dbHits"] for n in nodes),
                    )
    return dict(
        templates=counts,
        graphs=len(data),
        nodes=(await query(db, "MATCH (a:Account) RETURN count(a)"))[0][0],
        edges=edge_count,
        plans=plans,
        seeds=len(SEEDS),
        reserved_rendered=0,
    )


async def main(action):
    data = list(cases())
    async with driver() as db:
        if action == "init":
            await init(db, data)
        print(json.dumps(await verify(db, data), sort_keys=True, indent=2))


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
