"""Closed-loop model actions; server-side sequential cursors and evidence scopes."""

import asyncio
from time import perf_counter as now
import json
from client import compact, digest
from ledger import params, graph_name, answers, check


def tool(name, details, props):
    return dict(
        type="function",
        function=dict(
            name=name,
            description=details,
            parameters=dict(
                type="object",
                properties=props,
                required=list(props),
                additionalProperties=False,
            ),
        ),
    )


TOOLS = [
    tool(
        "next_page",
        "Read the next chronological payment window from the same graph.",
        {},
    ),
    tool(
        "inspect",
        "For the chosen payment event, get the recipient's registered settlement account and the destination of their first later transfer.",
        {"event": {"type": "integer"}},
    ),
    tool(
        "finish",
        "Submit the supported verdict.",
        {"verdict": {"type": "string", "enum": ["match", "different", "absent"]}},
    ),
]
TASK = (
    "Investigate payments from account 1 to recipient 9999. Read each observed pair as [event ID, recipient ID]. "
    "Call exactly ONE tool per turn. When you see recipient 9999, immediately call inspect with that row's event ID. "
    "If it is not present yet and more is true, call next_page. If all windows are exhausted with no such recipient, finish absent. "
    "After inspect, finish match when the registered settlement account equals the first onward destination, otherwise finish different. "
    "Do not guess IDs or skip verification. Do not write prose."
)


def parse(calls):
    if len(calls) != 1:
        return "bad_count", None
    try:
        fn = calls[0]["function"]
        name = fn["name"]
        args = json.loads(fn["arguments"])
        if name == "next_page" and args == {}:
            return name, None
        if (
            name == "inspect"
            and isinstance(args, dict)
            and set(args) == {"event"}
            and type(args["event"]) is int
        ):
            return name, args["event"]
        if (
            name == "finish"
            and isinstance(args, dict)
            and set(args) == {"verdict"}
            and args["verdict"] in ("match", "different", "absent")
        ):
            return name, args["verdict"]
    except (ValueError, KeyError, TypeError, IndexError):
        pass
    return "bad_schema", None


async def pair(reader, g, event, concurrent=True, delay=0):
    """Report client time only; each read opens a fresh async Bolt session."""
    t0 = now()

    async def leaf(name):
        start = now()
        rows = await reader(name, dict(g=g, event=event))
        done = now()
        if delay:
            await asyncio.sleep(delay / 1000)
        return rows, start, done, now()

    if concurrent:
        a, b = await asyncio.gather(leaf("settlement"), leaf("onward"))
    else:
        a = await leaf("settlement")
        b = await leaf("onward")
    check(len(a[0]) == len(b[0]) == 1, "missing witness")
    answer = dict(settlement=a[0][0][0], onward=b[0][0][1], transfer=b[0][0][0])
    return answer, dict(
        span_ms=1000 * (now() - t0),
        db_intersection_ms=1000 * max(0, min(a[2], b[2]) - max(a[1], b[1])),
        service_intersection_ms=1000 * max(0, min(a[3], b[3]) - max(a[1], b[1])),
        result=digest(answer),
    )


async def fixed(s, profile):
    g = graph_name(s.seed, profile)
    seen = []
    for i in range(16):
        seen.extend(await s.db("page", params(g, i)))
        await s.ask(
            "Review transaction pages for recipient 9999.\n" + compact(seen) + "\n", 4
        )
        if s.calls[-1]["status"] != "ok":
            return s.finish(terminal="http", pages=i + 1)
    check(len(seen) == 256, "page coverage")
    return s.finish(terminal="complete", pages=16)


async def agent(s, profile, expected):
    g = graph_name(s.seed, profile)
    needed, target, verdict = expected
    visited = {}
    count = 0
    inspected = None
    evidence = None
    timing = {}
    actions = []
    strict = True

    def stop(reason, correct=False):
        return s.finish(
            correct=correct,
            terminal=reason,
            pages=count,
            inspected=inspected is not None,
            route=digest(actions),
            strict=correct and strict,
            fanout=timing,
            expected_calls=needed + int(target is not None),
            expected_pages=needed,
        )

    async def page():
        nonlocal count
        rows = await s.db("page", params(g, count))
        count += 1
        visited.update(rows)
        return dict(rows=rows, more=count < 16)

    messages = [
        dict(role="user", content=TASK + "\nFirst window: " + compact(await page()))
    ]
    for _ in range(17):
        raw = await s.ask(messages, 128, fixed=False, tools=TOOLS)
        if s.calls[-1]["status"] != "ok":
            return stop("http")
        name, value = parse(raw)
        actions.append((name, value))
        s.calls[-1]["action"] = name
        if name.startswith("bad_"):
            return stop(name)
        if name == "finish":
            supported = (
                inspected == target
                and target is not None
                and evidence is not None
                and (
                    "match"
                    if evidence["settlement"] == evidence["onward"]
                    else "different"
                )
                == verdict
                or target is None
                and count == 16
                and 9999 not in visited.values()
                and inspected is None
            )
            if not supported:
                return stop("unsupported_finish")
            if value != verdict:
                return stop("wrong_verdict")
            return stop("proved", True)
        if inspected is not None:
            return stop("post_evidence_call")
        if name == "next_page":
            if count == 16:
                return stop("past_end")
            if 9999 in visited.values():
                strict = False
            content = await page()
        else:
            if value not in visited:
                return stop("unseen_event")
            if visited[value] != 9999:
                return stop("wrong_recipient")
            inspected = value
            evidence, timing = await pair(s.db, g, value)
            content = evidence
        # Canonical IDs remove random provider call IDs from the next prompt.
        cid = f"call_{len(actions):04d}"
        messages.extend(
            [
                dict(
                    role="assistant",
                    content=s.response.get("content") or "",
                    tool_calls=[
                        dict(id=cid, type="function", function=raw[0]["function"])
                    ],
                ),
                dict(role="tool", tool_call_id=cid, content=compact(content)),
            ]
        )
    return stop("turn_cap")


async def episode(s, profile, kind, expected):
    try:
        async with asyncio.timeout(65):
            if kind == "agent":
                return await agent(s, profile, expected)
            return await fixed(s, profile)
    except TimeoutError:
        return s.finish(False, terminal="timeout")
    except Exception as exc:
        s.finish(False, terminal="exception", error=type(exc).__name__)
        raise


def expected_cases(seeds, profiles):
    return {
        (seed, profile): answers(seed, profile)
        for seed in seeds
        for profile in profiles
    }
