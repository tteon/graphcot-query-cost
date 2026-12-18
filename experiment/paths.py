"""Static strategies. A closed algebra, no evaluation gold at dispatch."""

from graphdb import LIST, WITNESS, INSPECT, DETAIL, QUERIES, SELECT
from fixtures import DAY


def finish(row, tid):
    if row["qid"] is None or row["sid"] is None:
        return ("hold",)
    return (
        "match" if row["did"] == row["sid"] else "different",
        row["eid"],
        row["rid"],
        tid,
        row["sid"],
        row["qid"],
        row["did"],
    )


def run(db, g, path, *, size=4, cap=None):
    if (
        path not in ("full", "keyset", "select", "fused")
        or size < 1
        or (cap is not None and cap < 1)
    ):
        raise ValueError("Invalid plan")
    negative = ("absent",) if g.until >= g.hi else ("hold",)

    def detail(eid, tid):
        rows = db.read(g, INSPECT + " WITH e,r,null AS t " + DETAIL, eid=eid)
        return finish(rows[0], tid) if rows else ("hold",)

    if path in ("select", "fused"):
        final = path == "fused"
        rows = db.read(
            g,
            QUERIES[g.mode]
            + (DETAIL.replace(" AS did", " AS did,missing") if final else SELECT),
        )
        if not rows:
            return negative, 0
        row = rows[0]
        if row["missing"]:
            return ("hold",), 1
        return (finish(row, row["tid"]) if final else detail(row["eid"], row["tid"])), 1

    ms, last, read = g.lo, -1, 0
    while True:
        batch = len(g.edges) + 1 if path == "full" else size
        take = min(batch, cap - read) if cap else batch
        rows = db.read(g, LIST, ms=ms, last=last, take=take + 1)
        read += min(take, len(rows))
        for row in rows[:take]:
            ms, last = row["ts"], row["eid"]
            tid = None
            if g.mode == "id":
                if row["rid"] != g.recipient:
                    continue
            elif g.mode == "linked":
                match = db.read(g, WITNESS, who=row["rid"], ts=ms)
                if not match:
                    if g.until <= ms + DAY:
                        return ("hold",), read
                    continue
                tid = match[0]["tid"]
            else:
                raise ValueError("Unknown predicate")
            return detail(last, tid), read
        if len(rows) <= take:
            return negative, read
        if read == cap:
            return ("hold",), read
