"""A sequential two-turn agent. By default use only scripted development examples."""

from collections import Counter
from hashlib import sha256
from pathlib import Path
from secrets import token_hex
import argparse
import json
import re
import time
import httpx
from fixtures import oracle
from graphdb import embedded
from strategy import execute
from workload import PLANS, cases, schedule

PLAN = """Select the query predicate and one available plan. Only return JSON using exactly these three fields: {"where":"id" or "linked","recipient":integer or null,"plan":"point" or "batch" or "fused"}.
id requires the specific recipient number in the question. linked requires null and checks that account 2 paid the same recipient at time v where t < v <= t+86400000 for source payment time t. 'point' checks candidates individually, 'batch' checks one page at a time, and 'fused' executes the condition and inspection in Cypher. All three strategies return the first qualifying payment and its settlement evidence. Use the correct predicate and select one plan."""
HINT = """ Minimize database invocations. Each page contains up to eight payments. Each linked check costs one separate query per candidate with point, one per page with batch, or no additional queries with fused. Fused needs one database invocation in total. Page reads and a final detail lookup also cost one invocation each."""
VERDICT = """Use the recorded observations. If the complete search found no qualifying source payment, answer absent with null event. Otherwise compare registered with destination and cite the source event ID. Return JSON only, exactly {"answer":"match" or "different" or "absent","event":integer or null}."""
MODEL = "deepseek-v4.1-flash"


def parse(raw, fields):
    def unique(items):
        data = dict(items)
        if len(data) != len(items):
            raise ValueError("duplicate")
        return data

    if not isinstance(raw, str) or len(raw) > 2048:
        raise ValueError("bad response")
    data = json.loads(raw, object_pairs_hook=unique)
    if type(data) is not dict or set(data) != set(fields):
        raise ValueError("fields")
    return data


def choice(raw):
    data = parse(raw, ("where", "recipient", "plan"))
    mode, who, plan = (data[k] for k in ("where", "recipient", "plan"))
    if (
        not (
            (mode == "id" and type(who) is int and 0 < who < 1000000)
            or (mode == "linked" and who is None)
        )
        or plan not in PLANS
    ):
        raise ValueError("invalid plan")
    return mode, who, plan


def observation(q, proof):
    if proof[0] == "hold":
        raise ValueError("incomplete scope")
    fields = ("source", "recipient", "witness", "registered", "onward", "destination")
    facts = dict(zip(fields, proof[1:], strict=True)) if len(proof) > 1 else {}
    return (
        q
        + "\n"
        + VERDICT
        + "\nOBS="
        + json.dumps(dict(complete=True, **facts), sort_keys=True)
    )


def answer(raw, truth):
    obj = parse(raw, ("answer", "event"))
    event = obj["event"]
    if not (
        (obj["answer"] == "absent" and event is None)
        or (obj["answer"] in ("match", "different") and type(event) is int)
    ):
        raise ValueError("invalid verdict")
    return obj["answer"] == truth[0] and event == (truth[1] if len(truth) > 1 else None)


def short(text):
    return sha256(text.encode()).hexdigest()


def pulse(client):
    result = client.get("/metrics", timeout=5)
    result.raise_for_status()
    data = Counter()
    for line in result.text.splitlines():
        name, _, tags = line.partition("{")
        name = name.removeprefix("vllm:")
        if name not in (
            "request_success_total",
            "num_preemptions_total",
            "request_queue_time_seconds_sum",
            "request_prefill_time_seconds_sum",
            "request_decode_time_seconds_sum",
            "time_to_first_token_seconds_sum",
        ):
            continue
        match = re.search(r'(?:^|,)engine="(\d+)"', tags)
        if match:
            data[int(match[1]), name] += float(tags.rsplit("}", 1)[1].split()[0])
    if any((r, "request_success_total") not in data for r in range(3)):
        raise RuntimeError("missing engine counters")
    return data


def counter_total(c):
    return int(sum(c[i, "request_success_total"] for i in range(3)))


def metrics(client, start, rank, calls):
    for _ in range(12):
        end = pulse(client)
        if counter_total(end) - counter_total(start) == calls:
            break
        time.sleep(0.15)
    diff = int(
        end[rank, "request_success_total"] - start[rank, "request_success_total"]
    )
    if diff != calls or counter_total(end) - counter_total(start) != calls:
        raise RuntimeError("terminal or rank mismatch")
    return end, {
        key: round(v - start[i, key], 8) for (i, key), v in end.items() if i == rank
    }


class API:
    def __init__(self, client):
        self.client = client
        self.calls = 0

    def call(self, row, rank, salt, seed, prompt, stop):
        now = time.monotonic()
        if now >= stop:
            raise TimeoutError
        if self.calls >= 2352:
            raise RuntimeError("request limit")
        self.calls += 1
        row["requested"] += 1
        response = self.client.post(
            "/v1/chat/completions",
            json=dict(
                model=MODEL,
                messages=[dict(role="user", content=prompt)],
                seed=seed,
                max_tokens=96,
                temperature=0,
                cache_salt=salt,
                chat_template_kwargs=dict(enable_thinking=False),
            ),
            headers={"X-data-parallel-rank": str(rank)},
            timeout=max(0.1, stop - now),
        )
        response.raise_for_status()
        data = response.json()
        msg = data["choices"][0]
        text = msg["message"].get("content") or ""
        usage = data["usage"]
        row["turns"].append(
            dict(
                inp=usage["prompt_tokens"],
                out=usage["completion_tokens"],
                cached=(usage.get("prompt_tokens_details") or {}).get("cached_tokens"),
                limit=msg["finish_reason"] == "length",
                http_ms=round(1000 * (time.monotonic() - now), 5),
                question=short(prompt),
                response=short(text),
            )
        )
        if time.monotonic() >= stop:
            raise TimeoutError
        return text


def session(api, db, c, rep, arm, rank, slot, block, truth):
    row = dict(
        **c.meta(),
        rep=rep,
        arm=arm,
        rank=rank,
        slot=slot,
        block=block,
        requested=0,
        turns=[],
        proof=False,
        correct=False,
    )
    question = c.question()
    seed = 600 + 10 * c.num + rep
    salt = token_hex(24)
    start = time.monotonic()
    stop = start + 20
    try:
        initial = PLAN + (HINT if arm == "D" else "") + "\n" + question
        mode, who, proposed = choice(api.call(row, rank, salt, seed, initial, stop))
        plan = {"B": "batch", "C": "fused"}.get(arm, proposed)
        row.update(proposed=proposed, plan=plan)
        proof, stats = execute(db, c.graph, plan, (mode, who))
        row.update(stats)
        row["proof"] = (
            proof == truth
            and mode == c.graph.mode
            and (mode == "linked" or who == c.graph.recipient)
        )
        final = api.call(
            row, rank, salt, seed + 10000, observation(question, proof), stop
        )
        row["correct"] = answer(final, truth) and row["proof"]
        row["status"] = "ok" if row["correct"] else "wrong"
    except (ValueError, RecursionError):
        row["status"] = "malformed"
    except (TimeoutError, httpx.TimeoutException):
        row["status"] = "timeout"
    except (KeyError, IndexError, TypeError, httpx.HTTPError):
        row["status"] = "transport"
    row["ms"] = round(1000 * (time.monotonic() - start), 5)
    if row["ms"] >= 20000:
        row.update(status="timeout", correct=False)
    return row


def mock(request):
    prompt = json.loads(request.content)["messages"][0]["content"]
    text = "ready"
    if "OBS=" in prompt:
        facts = json.loads(prompt.split("OBS=")[1])
        result = (
            "absent"
            if not facts.get("source")
            else (
                "match" if facts["registered"] == facts["destination"] else "different"
            )
        )
        text = json.dumps(dict(answer=result, event=facts.get("source")))
    elif prompt.startswith(PLAN):
        text = json.dumps(
            dict(
                where="linked",
                recipient=None,
                plan="fused" if HINT in prompt else "point",
            )
        )
    return httpx.Response(
        200,
        json=dict(
            choices=[dict(message=dict(content=text), finish_reason="stop")],
            usage=dict(prompt_tokens=32, completion_tokens=12),
        ),
    )


def run(out, live, budget):
    begin = time.monotonic()
    end = begin + budget
    cohort = [c for c in cases("test" if live else "dev") if c.graph.mode == "linked"]
    expected = {c.num: oracle(c.graph) for c in cohort}
    with (
        embedded() as db,
        httpx.Client(
            base_url="http://127.0.0.1:8010",
            trust_env=False,
            transport=None if live else httpx.MockTransport(mock),
        ) as client,
    ):
        for c in cohort:
            db.load(c.graph)
        for c in cohort:
            for plan in PLANS:
                if execute(db, c.graph, plan)[0] != expected[c.num]:
                    raise ValueError("unqualified plan")
        api = API(client)
        for i in range(48):
            prompt = (
                "Return ready."
                if i < 6
                else PLAN + "\n" + cases("dev")[i % 6].question()
            )
            if not api.call(
                {"requested": 0, "turns": []},
                i % 3,
                token_hex(24),
                i,
                prompt,
                time.monotonic() + 20,
            ):
                raise RuntimeError("warmup")
        if live:
            before = pulse(client)
            if counter_total(before) != 48:
                raise RuntimeError("unexpected traffic")
        results = Counter()
        durations = []
        t = time.monotonic()
        with (out / "observations.jsonl").open("x") as dest:
            for rep in range(3):
                tic = time.monotonic()
                if durations and end - tic < 1.2 * durations[-1]:
                    break
                incomplete = False
                for block, (c, rank, order) in enumerate(schedule(cohort, rep)):
                    for slot, arm in enumerate(order):
                        if time.monotonic() + 35 > end:
                            incomplete = True
                            break
                        row = session(
                            api, db, c, rep, arm, rank, slot, block, expected[c.num]
                        )
                        results[row["status"]] += 1
                        row["elapsed_s"] = round(time.monotonic() - begin, 4)
                        if live and row["status"] not in ("timeout", "transport"):
                            before, row["engine"] = metrics(
                                client, before, rank, row["requested"]
                            )
                        elif live:
                            before = pulse(client)
                        print(json.dumps(row, sort_keys=True), file=dest, flush=True)
                        n = results.total()
                        if (results["transport"] + results["timeout"]) > 0.05 * n or (
                            n == 24 and results["malformed"] > 7
                        ):
                            raise RuntimeError("stop threshold")
                        if n % 24 == 0:
                            print(
                                "sessions",
                                n,
                                "calls",
                                api.calls,
                                "status",
                                dict(results),
                                flush=True,
                            )
                    if incomplete:
                        break
                if incomplete:
                    break
                durations.append(time.monotonic() - tic)
        elapsed = time.monotonic() - t
        total = counter_total(pulse(client)) if live else None
        report = dict(
            live=live,
            cohort=len(cohort),
            setup=48,
            sent=api.calls,
            engine_terminals=total,
            finished_reps=len(durations),
            sessions=results.total(),
            status=dict(results),
            active_s=elapsed,
            repeat_s=durations,
        )
        (out / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
        if live and (total != api.calls or len(durations) != 3):
            raise RuntimeError("incomplete execution")


if __name__ == "__main__":
    arg = argparse.ArgumentParser()
    arg.add_argument("out", type=Path)
    arg.add_argument("--live", action="store_true")
    arg.add_argument("--budget-seconds", type=int, default=600)
    opt = arg.parse_args()
    if not 120 <= opt.budget_seconds <= 3900:
        raise ValueError("budget")
    opt.out.mkdir(exist_ok=False)
    run(opt.out, opt.live, opt.budget_seconds)
