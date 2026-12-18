"""Metrics subset of the archived replay reader."""

from collections import Counter, defaultdict
import math
import re

import httpx

TERMINAL = "request_success_total"
TIMERS = ("queue", "prefill", "decode")
FIELDS = {
    TERMINAL,
    "num_preemptions_total",
    "num_requests_running",
    "num_requests_waiting",
    "prompt_tokens_total",
    "generation_tokens_total",
    "prefix_cache_hits_total",
    "spec_decode_num_drafts_total",
    "spec_decode_num_draft_tokens_total",
    "spec_decode_num_accepted_tokens_total",
    "kv_cache_usage_perc",
    *(f"request_{t}_time_seconds_sum" for t in TIMERS),
}
RANKS = (0, 1, 2)
def read_metrics(body):
    values = defaultdict(Counter)
    apc = {}
    for line in body.splitlines():
        if not line.startswith("vllm:"):
            continue
        name = line.split("{", 1)[0][5:]
        if name not in FIELDS and name != "cache_config_info":
            continue
        match = re.search(r'[{,]engine="(\d+)"', line)
        if not match or int(match[1]) not in RANKS:
            continue
        rank = int(match[1])
        if name == "cache_config_info":
            enabled = re.search(
                r'[{,]enable_prefix_caching="(true|false|0|1)"', line, re.I
            )
            if enabled:
                apc[rank] = enabled[1].lower() in ("true", "1")
            continue
        number = float(line.rsplit("}", 1)[1].split()[0])
        if math.isfinite(number):
            values[rank][name] += number
    return dict(values), apc


async def snapshot(client):
    try:
        response = await client.get("/metrics", timeout=5)
        response.raise_for_status()
        return read_metrics(response.text)
    except (httpx.HTTPError, ValueError, IndexError):
        return {}, {}


def delta(before, after):
    return {
        r: {
            k: after[r][k] - before[r][k]
            for k in after[r].keys() & before[r].keys()
            if k.endswith(("_sum", "_total"))
        }
        for r in before.keys() & after.keys()
    }
