"""Bounded plan generation and paired information controls. No model strings in Cypher."""

from dataclasses import dataclass, replace
import json
from random import Random
from fixtures import families, oracle
from graphdb import LIST, WITNESS
from paths import run

RULES = """Return just one JSON object with these exact fields: {"where":"id" or "linked","recipient":integer or null,"plan":"fused" or "select" or "keyset"}.
id requires a positive recipient specified by the question. linked uses null and requires a second payment by account 2 to the same recipient in (source_time,source_time+86400000].
All plans take the earliest qualifying payment by account 1 within the input interval. They compare the registered account to the recipient's first later destination. fused uses one conditional query, select filters before the follow-up query, keyset scans four payments at a time until proven. Choose the applicable predicate and any correct plan. Account numbers and event IDs are distinct. Never write a query or prose."""
PATHS = ("fused", "select", "keyset")


def unique(fields):
    d = dict(fields)
    if len(d) != len(fields):
        raise ValueError("duplicate")
    return d


@dataclass(frozen=True)
class Attempt:
    raw: str
    valid: tuple
    proof: tuple = ()
    observation: tuple = ()
    scope: bool = False
    plan: tuple = ()
    error: bool = False


def evaluate(db, g, raw, page=0):
    if raw is None:
        return Attempt("", (False,) * 4, error=True)
    if not isinstance(raw, str) or len(raw) > 2048:
        return Attempt("", (False,) * 4)
    try:
        obj = json.loads(raw, object_pairs_hook=unique)
    except (ValueError, RecursionError):
        return Attempt(raw, (False,) * 4)
    keys = isinstance(obj, dict) and set(obj) == {"where", "recipient", "plan"}
    if not keys or obj["where"] not in ("id", "linked") or obj["plan"] not in PATHS:
        return Attempt(raw, (True, False, False, False))
    rid = obj["recipient"]
    ok = (
        rid is None
        if obj["where"] == "linked"
        else type(rid) is int and 0 < rid <= 999999
    )
    if not ok:
        return Attempt(raw, (True, True, True, False))
    bound = replace(g, mode=obj["where"], recipient=rid or 0)
    # Keep namespace tied to the immutable graph, never to the chosen predicate.
    view = Binding(db, g, bound)
    proof, _ = run(view, bound, obj["plan"])
    # Identical, order-preserving trace prefix for every physical operator. It
    # contains raw event data only. A hidden gold result never changes the limit.
    rows = db.read(g, LIST, ms=g.lo, last=-1, take=4 * (page + 1))[4 * page :]
    obs = []
    for r in rows:
        if bound.mode == "linked":
            witness = db.read(g, WITNESS, who=r["rid"], ts=r["ts"])
            r = r | dict(tid=witness[0]["tid"] if witness else None)
        obs.append(r)
    # Scope is for the offline evaluator only.
    scope = bound.mode == g.mode and (g.mode == "linked" or rid == g.recipient)
    return Attempt(
        raw, (True,) * 4, proof, tuple(obs), scope, (bound.mode, rid, obj["plan"])
    )


class Binding:
    def __init__(self, db, original, chosen):
        self.db, self.original, self.chosen = db, original, chosen

    def read(self, g, query, **kw):
        if g is not self.chosen:
            raise ValueError("unknown binding")
        return self.db.read(
            self.original,
            query.replace("$rid", "$chosen"),
            chosen=self.chosen.recipient,
            **kw,
        )


def revision(question, attempt, show):
    # Construct the B payload from a literal allowlist, with no result-dependent fields.
    valid = dict(
        zip(("json", "schema", "readonly", "bounded"), attempt.valid, strict=True)
    )
    details = dict(validation=valid)
    if show and all(attempt.valid):
        details["source_sample"] = attempt.observation
    return [
        dict(role="user", content=RULES + "\n" + question),
        dict(role="assistant", content=attempt.raw or "Invalid response"),
        dict(
            role="user",
            content=json.dumps(details, sort_keys=True)
            + "\nReview the plan. Return a corrected JSON object or KEEP if unchanged. An ordered sample can be incomplete.",
        ),
    ]


def score(attempt, expected):
    return dict(
        correct=bool(
            attempt.scope and attempt.proof == expected and expected[0] != "hold"
        ),
        malformed=not all(attempt.valid),
        error=attempt.error,
        plan=attempt.plan,
        answer=attempt.proof[0] if attempt.proof else "invalid",
    )


def paired(db, g, seed, order, ask):
    q = g.question()
    a = evaluate(db, g, ask([dict(role="user", content=RULES + "\n" + q)], seed))
    attempts = {"A": a}

    def update(previous, show, step):
        output = ask(revision(q, previous, show), seed + step)
        keep = output is not None and output.strip() == "KEEP"
        return (previous if keep else evaluate(db, g, output, page=step)), keep

    for label in order:
        attempts[label], _ = update(a, label == "C", 1)
    d = attempts["C"]
    extra = 0
    for step in (2, 3):
        d, keep = update(d, True, step)
        extra += 1
        if keep:
            break
    attempts["D"] = d
    truth = oracle(g)
    if not all(a.valid):
        exposure = "no_observation"
    elif truth[0] == "absent":
        exposure = "absent"
    elif any(row["eid"] == truth[1] for row in a.observation):
        exposure = "visible"
    else:
        exposure = "hidden"
    return dict(
        extra=extra,
        exposure=exposure,
        paths={k: score(v, truth) for k, v in attempts.items()},
    )


def schedule():
    units = []
    for i, group in enumerate(families()):
        for r in range(3):
            for j, g in enumerate(group):
                units.append(
                    (
                        i,
                        j,
                        r,
                        g,
                        90211 + 11 * r + 100 * i,
                        "BC" if (i + j + r) % 2 == 0 else "CB",
                    )
                )
    Random(901).shuffle(units)
    return units
