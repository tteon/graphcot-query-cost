"""Measure individual requests on loopback. All event-level data stay on B200."""

import asyncio
from collections import Counter
from contextlib import asynccontextmanager
from hashlib import sha256
import json
from pathlib import Path
from secrets import token_hex
from time import perf_counter as now

import httpx
import graphcot_observation_replay as obs
from ledger import read, check
from plan import config

obs.FIELDS.update(
    {
        "time_to_first_token_seconds_sum",
        "prefix_cache_queries_total",
        "prompt_tokens_cached_total",
        "prompt_tokens_recomputed_total",
        "kv_block_idle_before_evict_seconds_count",
    }
)


def key():
    return token_hex(24)


def compact(x):
    return json.dumps(x, separators=(",", ":"), sort_keys=True)


def digest(x):
    return sha256(compact(x).encode()).hexdigest()


async def snapshot(client):
    for _ in range(10):
        counts, cfg = await obs.snapshot(client)
        if counts and all(
            s.get("num_requests_running") == s.get("num_requests_waiting") == 0
            for s in counts.values()
        ):
            return counts, cfg
        await asyncio.sleep(0.15)
    return {}, {}


class Harness:
    def __init__(self, client, db, cell, out):
        self.client = client
        self.db = db
        self.cfg = config(cell)
        self.nr = self.cfg["ranks"]
        self.out = Path(out)
        self.blocks = 0
        self.sessions = []

    def new(self, arm, rep, seed, rank=None):
        s = Session(self, arm, rep, seed, rank)
        self.sessions.append(s)
        return s

    @asynccontextmanager
    async def block(self, job, rep):
        self.sessions = []
        before, config_before = await snapshot(self.client)
        start = now()
        completed = False
        try:
            yield
            completed = True
        finally:
            elapsed = now() - start
            after, apc = await snapshot(self.client)
            delta = obs.delta(before, after)
            sessions = [s.receipt() for s in self.sessions]
            calls = [c for s in sessions for c in s["calls"]]
            ranks = {k: [c for c in calls if c["rank"] == k] for k in range(self.nr)}
            match = all(
                delta.get(k, {}).get(field)
                == (len(rr) if metric is None else sum(c.get(metric, 0) for c in rr))
                for k, rr in ranks.items()
                for field, metric in [
                    (obs.TERMINAL, None),
                    ("prompt_tokens_total", "inp"),
                    ("generation_tokens_total", "out"),
                ]
            )
            status = Counter(c["status"] for c in calls)
            block = dict(
                job=job,
                rep=rep,
                elapsed=elapsed,
                complete=completed,
                apc_match=apc
                == config_before
                == dict.fromkeys(range(self.nr), self.cfg["apc"]),
                rank_match=match,
                delta=delta,
                sessions=sessions,
            )
            with (self.out / "blocks.private.jsonl").open("a") as f:
                f.write(compact(block) + "\n")
            self.blocks += 1
            print(
                job,
                rep,
                round(elapsed, 2),
                len(sessions),
                dict(status),
                "engine",
                match,
                "apc",
                block["apc_match"],
                flush=True,
            )


class Session:
    def __init__(self, h, arm, rep, seed, rank):
        self.h = h
        self.arm = arm
        self.rep = rep
        self.seed = seed
        self.rank = (seed - 10000 + rep) % h.nr if rank is None else rank
        self.start = now()
        self.salt = key()
        self.reads = []
        self.calls = []
        self.done = None
        self.meta = {}
        self.prev = None

    def finish(self, correct=None, **meta):
        self.done = now()
        self.meta = dict(correct=correct, **meta)
        return self

    def receipt(self):
        return dict(
            arm=self.arm,
            rep=self.rep,
            seed=self.seed,
            reads=self.reads,
            calls=self.calls,
            done=self.done is not None,
            ms=1000 * ((self.done or now()) - self.start),
            **self.meta,
        )

    async def db(self, op, params):
        rows, ms = await read(self.h.db, op, params)
        self.reads.append(
            dict(
                op=op,
                ms=ms,
                n=len(rows),
                query=digest([op, params]),
                result=digest(rows),
                end_ms=(now() - self.start) * 1000,
            )
        )
        return rows

    async def ask(
        self,
        text,
        tokens=1,
        *,
        fixed=True,
        rank=None,
        salt=None,
        thinking=False,
        tools=None,
        role="decision",
        timeout=75,
    ):
        k = self.rank if rank is None else rank
        body = dict(
            model=self.h.cfg["model"],
            messages=text
            if isinstance(text, list)
            else [dict(role="user", content=text)],
            temperature=0,
            seed=42,
            max_tokens=tokens,
            cache_salt=salt or self.salt,
            return_token_ids=True,
            chat_template_kwargs=dict(enable_thinking=thinking),
        )
        if fixed:
            body.update(ignore_eos=True, min_tokens=tokens)
        if tools:
            body.update(tools=tools, tool_choice="auto")
        row = dict(
            rank=k,
            role=role,
            limit=tokens,
            fixed=fixed,
            status="attempt",
            body=digest([text, tools]),
        )
        self.calls.append(row)
        start = now()
        try:
            resp = await self.h.client.post(
                "/v1/chat/completions",
                json=body,
                headers={"X-data-parallel-rank": str(k)} if self.h.nr > 1 else {},
                timeout=timeout,
            )
            row["ms"] = 1000 * (now() - start)
            resp.raise_for_status()
            data = resp.json()
            choice = data["choices"][0]
            ids = data.get("prompt_token_ids") or []
            output = choice.get("token_ids") or []
            usage = data["usage"]
            cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
            row.update(
                inp=usage["prompt_tokens"],
                out=usage["completion_tokens"],
                cached=cached,
                finish=choice["finish_reason"],
                ih=digest(ids) if ids else None,
                oh=digest(output) if output else None,
            )
            if ids and self.prev:
                row.update(
                    common=next(
                        (i for i, (a, b) in enumerate(zip(self.prev, ids)) if a != b),
                        min(len(ids), len(self.prev)),
                    )
                )
            self.prev = ids
            check(data["model"] == body["model"], "model")
            check(not ids or len(ids) == row["inp"], "input")
            check(not output or len(output) == row["out"], "output")
            check(not fixed or row["out"] == tokens, "truncated")
            row["status"] = "ok"
            m = choice["message"]
            self.response = m
            row["end_ms"] = (now() - self.start) * 1000
            row["reasoning"] = bool(m.get("reasoning") or m.get("reasoning_content"))
            return (
                m.get("tool_calls") or [] if tools else (m.get("content") or "").strip()
            )
        except httpx.HTTPStatusError as exc:
            row["status"] = str(exc.response.status_code)
        except (ValueError, IndexError, KeyError, TypeError, httpx.HTTPError) as exc:
            row["status"] = type(exc).__name__
        row.setdefault("ms", 1000 * (now() - start))
        return [] if tools else ""

    def prime_ok(self):
        return all(c["status"] == "ok" for c in self.calls) and bool(self.calls)
