"""Pure control-flow fixtures. Never count scripted choices as model answers."""

import asyncio
import json
from collections import Counter
from itertools import accumulate
from ledger import graph_name, case, oracle, answers, params, check
from plan import COUNTS, SEEDS, PROFILES, TARGETS
from work import agent, fixed, parse


class Script:
    def __init__(self, seed, profile, fault=None):
        self.seed = seed
        self.edges = case(seed, profile)
        self.calls = []
        self.operations = []
        self.page_sizes = []
        self.fault = fault

    async def db(self, op, par):
        self.operations.append(op)
        return oracle(self.edges, op, par)

    async def ask(self, prompt, limit, **kwargs):
        self.calls.append({"status": "ok"})
        self.response = {}
        if isinstance(prompt, str):
            self.page_sizes.append(len(json.loads(prompt.splitlines()[1])))
            return ""
        msg = json.loads(prompt[-1]["content"].split("First window: ")[-1])
        if self.fault and len(self.calls) == 1:
            return self.fault
        if "settlement" in msg:
            match = msg["settlement"] == msg["onward"]
            return action("finish", verdict="match" if match else "different")
        for event, recipient in msg["rows"]:
            if recipient == 9999:
                return action("inspect", event=event)
        if msg["more"]:
            return action("next_page")
        return action("finish", verdict="absent")

    def finish(self, **kwargs):
        return kwargs


def action(name, **args):
    return [dict(function=dict(name=name, arguments=json.dumps(args)))]


async def main():
    got = Counter()
    for seed, pos in zip(SEEDS, TARGETS):
        finals = set()
        for profile in PROFILES:
            s = Script(seed, profile)
            g = graph_name(seed, profile)
            rows = [oracle(s.edges, "page", params(g, i)) for i in range(16)]
            check(tuple(map(len, rows)) == COUNTS[profile], "shape")
            finals.add(json.dumps(sum(rows, [])))
            check(
                [i for i, (_, r) in enumerate(sum(rows, []), 1) if r == 9999]
                == ([pos] if pos else []),
                "rank",
            )
            await fixed(s, profile)
            check(s.page_sizes == list(accumulate(COUNTS[profile])), "payload")
            exp = answers(seed, profile)
            goal = {"early": 4, "uniform": 6, "late": 10}[profile] if pos == 85 else 16
            check(exp[0] == goal, "stopping time")
            s = Script(seed, profile)
            result = await agent(s, profile, exp)
            check(result["strict"] and result["correct"], "validation")
            check(len(s.calls) == goal + int(pos is not None), "call count")
            check(len(s.operations) == goal + 2 * int(pos is not None), "read count")
            got["scripted_success"] += 1
            for fault in [
                action("finish", verdict="absent"),
                action("inspect", event=-3),
                action("inspect", event=rows[0][0][0]),
                action("next_page") * 2,
            ]:
                r = await agent(Script(seed, profile, fault), profile, exp)
                check(not r["correct"], "false completion")
                got["negative_controls"] += 1
        check(len(finals) == 1, "final payload varies")
    check(parse(action("inspect", event=True))[0] == "bad_schema", "bool")
    got["identical_final_payload_groups"] = len(SEEDS)
    return dict(
        checks=dict(got), cumulative={p: sum(accumulate(c)) for p, c in COUNTS.items()}
    )


if __name__ == "__main__":
    print(json.dumps(asyncio.run(main()), indent=2, sort_keys=True))
