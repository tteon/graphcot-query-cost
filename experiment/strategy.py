"""Each dispatch submits bound Cypher to the same embedded database."""

from dataclasses import replace
from time import perf_counter_ns

from fixtures import DAY
from graphdb import LIST, INSPECT, DETAIL
from paths import run, finish

# Correlate by row position even for repeated destinations and timestamps.
BATCH = """
UNWIND $candidates AS x
CALL (x) {
 OPTIONAL MATCH (:Account {g:$g,id:2})-[t:PAY]->(:Account {g:$g,id:x[1]})
 WHERE x[2]<t.ms AND t.ms<=x[2]+$day AND t.ms<$until
 RETURN t.id AS tid ORDER BY t.ms,t.id LIMIT 1
}
RETURN x[0] AS ordinal,tid ORDER BY ordinal
"""


class Reader:
    def __init__(self, db, graph):
        self.db = db
        self.graph = graph
        self.calls = 0
        self.records = 0

    def read(self, g, text, **kw):
        self.calls += 1
        rows = self.db.read(
            self.graph, text.replace("$rid", "$chosen"), chosen=g.recipient, **kw
        )
        self.records += len(rows)
        return rows


def batched(reader, g, size):
    start, last = g.lo, -1
    while True:
        records = reader.read(g, LIST, ms=start, last=last, take=size + 1)
        page = records[:size]
        if g.mode == "linked" and page:
            matches = reader.read(
                g,
                BATCH,
                candidates=[[i, r["rid"], r["ts"]] for i, r in enumerate(page)],
            )
            if [m["ordinal"] for m in matches] != list(range(len(page))):
                raise ValueError("lost a candidate")
        for i, row in enumerate(page):
            tid = None
            if g.mode == "linked":
                tid = matches[i]["tid"]
                if tid is None:
                    if g.until <= row["ts"] + DAY:
                        return ("hold",)
                    continue
            elif row["rid"] != g.recipient:
                continue
            detail = reader.read(
                g, INSPECT + " WITH e,r,null AS t " + DETAIL, eid=row["eid"]
            )
            return finish(detail[0], tid) if detail else ("hold",)
        if len(records) <= size:
            return ("absent",) if g.until >= g.hi else ("hold",)
        start, last = page[-1]["ts"], page[-1]["eid"]


def execute(db, g, plan, condition=None, *, profile=False, size=8):
    chosen = (
        replace(g, mode=condition[0], recipient=condition[1] or 0) if condition else g
    )
    reader = Reader(db, g)
    db.profiling = profile
    db.hits = 0
    db.operators.clear()
    begin = perf_counter_ns()
    try:
        if plan == "batch":
            proof = batched(reader, chosen, size)
        elif plan in ("point", "fused"):
            proof, _ = run(
                reader, chosen, "keyset" if plan == "point" else "fused", size=size
            )
        else:
            raise ValueError("physical plan")
        ms = (perf_counter_ns() - begin) / 1e6
    finally:
        db.profiling = False
    stats = dict(calls=reader.calls, records=reader.records)
    if profile:
        stats.update(hits=db.hits, operators=sorted(db.operators))
    else:
        stats["db_ms"] = round(ms, 6)
    return proof, stats
