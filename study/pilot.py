"""One bounded development run. The default is a scripted transport test."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
from secrets import token_hex
import threading
import time
import httpx
from decision import paired, schedule
from graphdb import embedded
from analysis import summarize

MODEL = "deepseek-v4.1-flash"


def snapshot(client):
    import re

    response = client.get("/metrics")
    response.raise_for_status()
    values = Counter()
    for line in response.text.splitlines():
        if not line.removeprefix("vllm:").startswith("request_success_total{"):
            continue
        match = re.search(r'engine="(\d+)"', line)
        if match:
            values[int(match[1])] += int(float(line.rsplit("}", 1)[1].split()[0]))
    if set(values) != {0, 1, 2}:
        raise RuntimeError("rank metrics unavailable")
    return values


class Pilot:
    def __init__(self, client, deadline):
        self.client = client
        self.counts = Counter()
        self.lock = threading.Lock()
        self.deadline = deadline

    def ask(self, rank, messages, seed, salt, warm=False):
        with self.lock:
            if self.counts["sent"] >= 1096 or time.monotonic() >= self.deadline:
                raise RuntimeError("budget exhausted")
            self.counts.update({"sent": 1, "setup" if warm else "measured": 1})
        body = dict(
            model=MODEL,
            messages=messages,
            max_tokens=96,
            temperature=0.2,
            chat_template_kwargs={"enable_thinking": False},
            seed=seed,
            cache_salt=salt,
        )
        try:
            response = self.client.post(
                "/v1/chat/completions",
                json=body,
                headers={"X-data-parallel-rank": str(rank)},
            )
            response.raise_for_status()
            data = response.json()
            text = data["choices"][0]["message"]["content"] or ""
            usage = data["usage"]
            with self.lock:
                self.counts.update(
                    ok=1,
                    inputs=usage["prompt_tokens"],
                    outputs=usage["completion_tokens"],
                    limits=int(data["choices"][0]["finish_reason"] == "length"),
                )
            return text
        except (httpx.HTTPError, KeyError, ValueError, TypeError, IndexError):
            with self.lock:
                self.counts.update(errors=1)
            return None

    def one(self, db, unit):
        i, j, r, g, seed, order = unit
        salt = token_hex(24)
        rank = (i + j + r) % 3

        def request(messages, random_seed):
            return self.ask(rank, messages, random_seed, salt)

        result = paired(db, g, seed, order, request)
        return dict(
            cluster=i,
            world=j,
            rep=r,
            rank=rank,
            shape=g.mode,
            position=g.name.split("-")[1],
            order=order,
            **result,
        )

    def run(self, db, jobs, folder, mock):
        for _, _, _, g, *_ in jobs:
            db.load(g)
        for i in range(16):
            msg = [dict(role="user", content="Return the word ready and nothing else.")]
            if not self.ask(i % 3, msg, 2026 + i, token_hex(24), True):
                raise RuntimeError("setup probe")
        if not mock:
            for _ in range(12):
                before = snapshot(self.client)
                if sum(before.values()) == 16:
                    break
                time.sleep(1)
            if sum(before.values()) != 16:
                raise RuntimeError("setup terminal count")
        results = []
        with (
            ThreadPoolExecutor(max_workers=6) as pool,
            (folder / "units.jsonl").open("x") as dest,
        ):
            for k in range(0, len(jobs), 6):
                if time.monotonic() + 100 >= self.deadline:
                    raise RuntimeError("reserve")
                batch = list(pool.map(lambda unit: self.one(db, unit), jobs[k : k + 6]))
                for unit in batch:
                    print(json.dumps(unit), file=dest)
                dest.flush()
                results.extend(batch)
                print(
                    "paired",
                    len(results),
                    "requests",
                    self.counts["sent"],
                    "errors",
                    self.counts["errors"],
                    flush=True,
                )
                if self.counts["errors"] > self.counts["measured"] * 0.05:
                    raise RuntimeError("infra stop")
                if (
                    len(results) == 12
                    and sum(
                        p["malformed"] for u in results for p in u["paths"].values()
                    )
                    > 14.4
                ):
                    raise RuntimeError("format stop")
        if not mock:
            for _ in range(12):
                delta = sum(snapshot(self.client).values()) - sum(before.values())
                if delta == self.counts["measured"] - self.counts["errors"]:
                    break
                time.sleep(1)
            self.counts["terminals"] = delta
            if delta != self.counts["measured"] - self.counts["errors"]:
                raise RuntimeError("terminal mismatch")
        if self.counts["sent"] != 16 + 3 * len(results) + sum(
            r["extra"] for r in results
        ):
            raise AssertionError("call count")
        return dict(
            scripted=mock, requests=dict(self.counts), results=summarize(results)
        )


def demo(request):
    data = json.loads(request.content)
    msg = data["messages"]
    reply = (
        '{"where":"linked","recipient":null,"plan":"fused"}'
        if len(msg) == 1
        else "KEEP"
    )
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": reply}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 1},
        },
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--budget-seconds", type=int, default=900)
    args = parser.parse_args()
    if args.live and not 120 <= args.budget_seconds <= 3900:
        raise ValueError("time cap")
    args.output.mkdir(exist_ok=False)
    units = schedule()
    digest = hashlib.sha256(
        repr(
            [(i, j, r, g.key, seed, order) for i, j, r, g, seed, order in units]
        ).encode()
    ).hexdigest()
    deadline = time.monotonic() + args.budget_seconds
    with (
        embedded() as db,
        httpx.Client(
            base_url="http://127.0.0.1:8010",
            trust_env=False,
            timeout=32,
            transport=None if args.live else httpx.MockTransport(demo),
        ) as client,
    ):
        record = Pilot(client, deadline).run(db, units, args.output, not args.live)
    (args.output / "aggregate.json").write_text(
        json.dumps(record | dict(schedule_sha256=digest), indent=2, sort_keys=True)
        + "\n"
    )


if __name__ == "__main__":
    main()
