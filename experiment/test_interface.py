"""Guard the information boundary and final scorer without connecting to a model."""

import json
from pathlib import Path
import tempfile
import unittest
import httpx

from fixtures import oracle
from graphdb import embedded
from serving import answer, choice, observation, pulse, metrics, session, API, mock
from strategy import execute
from workload import cases, ORDERS
from score_agent import summarize


class Interface(unittest.TestCase):
    def test_json(self):
        valid = '{"where":"linked","recipient":null,"plan":"point"}'
        self.assertEqual(choice(valid), ("linked", None, "point"))
        for raw in (
            valid.replace("point", "delete"),
            valid.replace("null", "23"),
            valid.replace("null", 'null,"recipient":null'),
            "CALL dbms",
            "[]",
            valid.replace("linked", "id").replace("null", "true"),
        ):
            with self.assertRaises(ValueError):
                choice(raw)
        self.assertFalse(answer('{"answer":"match","event":1}', ("match", 9)))
        self.assertTrue(answer('{"answer":"absent","event":null}', ("absent",)))
        with self.assertRaises(ValueError):
            observation("q", ("hold",))

    def test_arms(self):
        self.assertEqual({len(set(o)) for o in ORDERS}, {4})
        for j in range(4):
            self.assertEqual({s[j] for s in ORDERS}, set("ABCD"))
        with (
            embedded() as db,
            httpx.Client(
                transport=httpx.MockTransport(mock), base_url="http://localhost"
            ) as client,
        ):
            c = cases("dev")[1]
            g = c.graph
            gold = oracle(g)
            db.load(g)
            api = API(client)
            rows = [
                session(api, db, c, 0, a, 1, i, 0, gold) for i, a in enumerate("ABCD")
            ]
            self.assertTrue(all(row["correct"] for row in rows))
            self.assertEqual(
                [row["plan"] for row in rows], ["point", "batch", "fused", "fused"]
            )
            self.assertEqual([row["calls"] for row in rows], [27, 6, 1, 1])
            self.assertEqual(len({x["turns"][0]["question"] for x in rows[:3]}), 1)
            self.assertEqual(len({x["turns"][1]["question"] for x in rows}), 1)
            self.assertNotIn("answer:", observation("q", gold))
            self.assertEqual(execute(db, g, "fused", ("id", 55555))[0], gold)

            def wrong(request):
                raw = mock(request).json()
                if "OBS=" not in json.loads(request.content)["messages"][0]["content"]:
                    raw["choices"][0]["message"]["content"] = (
                        '{"where":"id","recipient":55555,"plan":"fused"}'
                    )
                return httpx.Response(200, json=raw)

            with httpx.Client(
                transport=httpx.MockTransport(wrong), base_url="http://localhost"
            ) as aux:
                self.assertFalse(
                    session(API(aux), db, c, 0, "A", 1, 0, 0, gold)["correct"]
                )

    def test_counter(self):
        def handler(request):
            return httpx.Response(
                200,
                text="\n".join(
                    f'vllm:request_success_total{{engine="{i}",reason="stop"}} {i}'
                    for i in range(3)
                ),
            )

        with httpx.Client(
            transport=httpx.MockTransport(handler), base_url="http://localhost"
        ) as client:
            original = pulse(client)
            original[2, "request_success_total"] = 0.0
            self.assertEqual(
                metrics(client, original, 2, 2)[1]["request_success_total"], 2
            )
            with self.assertRaises(RuntimeError):
                metrics(client, original, 0, 2)

    def test_censoring(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            (p / "summary.json").write_text(
                json.dumps(
                    dict(
                        live=False,
                        cohort=4,
                        setup=48,
                        sent=48,
                        sessions=0,
                        status={},
                        finished_reps=0,
                        active_s=0,
                    )
                )
            )
            (p / "observations.jsonl").write_text("")
            self.assertEqual(summarize(p)["unoffered"], 48)
            (p / "observations.jsonl").write_text('{"status":"ok"}\n')
            with self.assertRaises(ValueError):
                summarize(p)


if __name__ == "__main__":
    unittest.main()
