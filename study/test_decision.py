"""Test information isolation with scripted decisions, never a language model."""

from dataclasses import replace
from collections import Counter
import unittest
import json
from fixtures import family, oracle
from graphdb import embedded
from decision import evaluate, Attempt, revision, score, paired, schedule

VALID = '{"where":"linked","recipient":null,"plan":"fused"}'


class Tests(unittest.TestCase):
    def test_invalid(self):
        g = family("linked", 9, 5)[0]
        for raw in (
            "CALL dbms",
            "null",
            '{"plan":"anything"}',
            VALID.replace("null", "true"),
            VALID.replace("null", '"123"'),
            VALID.replace("fused", "FULL"),
            VALID.replace("null", 'null,"recipient":null'),
            VALID.replace("null", 'null,"world":"base"'),
            VALID.replace("fused", "x MATCH"),
            None,
        ):
            self.assertFalse(all(evaluate(None, g, raw).valid))

    def test_whitelist(self):
        a = Attempt(
            VALID,
            (True,) * 4,
            proof=("secret",),
            observation=({"eid": 99},),
            scope=True,
        )
        b = replace(a, observation=(), proof=("absent",), scope=False)
        self.assertEqual(revision("q", a, False), revision("q", b, False))
        for show in (False, True):
            self.assertNotIn("secret", str(revision("q", a, show)))
        self.assertIn("99", str(revision("q", a, True)))
        self.assertNotIn("99", str(revision("q", a, False)))
        self.assertFalse(score(b, ("absent",))["correct"])

    def test_schedule(self):
        units = schedule()
        self.assertEqual(len(units), 216)
        self.assertEqual(Counter(u[-1] for u in units), {"BC": 108, "CB": 108})
        self.assertEqual(len({(i, j, r) for i, j, r, *_ in units}), 216)

    def test_embedded_plans(self):
        with embedded() as db:
            for _, _, _, g, _, _ in schedule():
                db.load(g)
                raw = (
                    VALID
                    if g.mode == "linked"
                    else json.dumps(
                        dict(where="id", recipient=g.recipient, plan="select")
                    )
                )
                for plan in ("fused", "keyset", "select"):
                    item = json.loads(raw)
                    item["plan"] = plan
                    result = evaluate(db, g, json.dumps(item))
                    self.assertTrue(score(result, oracle(g))["correct"])
                out = paired(
                    db,
                    g,
                    123,
                    "CB",
                    lambda messages, seed: raw if len(messages) == 1 else "KEEP",
                )
                self.assertTrue(all(v["correct"] for v in out["paths"].values()))
                self.assertEqual(out["extra"], 1)
                if g.mode == "linked":
                    fake = evaluate(
                        db, g, raw.replace('"linked"', '"id"').replace("null", "100")
                    )
                    self.assertFalse(score(fake, ("absent",))["correct"])
            g = family("linked", 9, 5)[0]
            db.load(g)

            def ask(messages, seed):
                if len(messages) == 1:
                    return '{"where":"id","recipient":999,"plan":"keyset"}'
                if "source_sample" in messages[-1]["content"]:
                    return VALID
                return "KEEP"

            x = paired(db, g, 10, "BC", ask)
            self.assertEqual(
                [x["paths"][a]["correct"] for a in "ABCD"], [False, False, True, True]
            )
            self.assertEqual(x["exposure"], "hidden")
            self.assertEqual(x["extra"], 2)


if __name__ == "__main__":
    unittest.main()
