"""Check archive and DEV receipts offline. No network or model invocation."""

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def check(condition, msg):
    if not condition:
        raise ValueError(msg)


def read(name):
    return json.loads((ROOT / name).read_text())


def reproduce(output, *argv):
    found = subprocess.check_output([sys.executable, "-B", *argv], cwd=ROOT)
    check((ROOT / output).read_bytes() == found, output)


def main():
    for line in (ROOT / "receipts/study.sha256").read_text().splitlines():
        digest, name = line.split()
        check(sha256((ROOT / "study" / name).read_bytes()).hexdigest() == digest, name)
    reproduce("archive/plan.json", "archive/runtime/plan.py")
    reproduce("archive/contrasts.csv", "archive/recount.py")
    reproduce("archive/components.csv", "archive/components.py")
    reproduce(
        "receipts/query-counts.json", "study/account.py", "receipts/plan-histogram.json"
    )
    control = json.loads(
        subprocess.check_output(
            [sys.executable, "-B", "archive/runtime/check_contract.py"], cwd=ROOT
        )
    )
    check(
        control["checks"]
        == dict(
            identical_final_payload_groups=6, negative_controls=72, scripted_success=18
        ),
        "archive contract",
    )
    archive = read("archive/measured.json")
    check(
        len(archive["receipts"]) == 10
        and all(
            x == dict(blocks=37, finished=True, offers=108, reconciled=37)
            for x in archive["receipts"].values()
        ),
        "archive incomplete",
    )
    data = read("receipts/development.json")
    req = data["requests"]
    hist = read("receipts/plan-histogram.json")
    results = data["results"]
    check(
        not data["scripted"]
        and req["ok"] == req["sent"] == 942
        and req["setup"] == 16
        and req["measured"] == req["terminals"] == 926
        and not req["limits"]
        and not req.get("errors", 0),
        "requests",
    )
    draws = results["groups"]["overall"]
    check(
        draws["clusters"] == 24 and draws["n"] == 216 and results["triples"] == 72,
        "draw counts",
    )
    check(
        3 * 216 + sum(int(n) * v for n, v in hist["extra_requests_histogram"].items())
        == 926,
        "nested reviews",
    )
    check(draws["changed_plan_BC"] == 2, "plan changes")
    check(
        all(x["proved_triples"] == 72 for x in results["counterfactual"].values()),
        "edit outcomes",
    )
    check(results["counterfactual"]["A"]["same_plan"] == 69, "plan stability")
    for group, n in [
        ("visible", 108),
        ("hidden", 72),
        ("absent", 36),
        ("overall", 216),
        ("id", 108),
        ("linked", 108),
        ("BC", 108),
        ("CB", 108),
    ]:
        x = results["groups"][group]
        check(
            x["n"] == n and x["correct"] == dict.fromkeys("ABCD", n), "scores " + group
        )
        check(not any(x["malformed"].values()) and not any(x["errors"].values()), group)
        check(
            all(
                c == dict(gain=0, loss=0, cluster_mean_pp=0)
                for c in x["contrasts"].values()
            ),
            "gains/losses",
        )
    plans = Counter()
    for b in hist["initial"]:
        plans[b["plan"]] += b["count"]
    check(plans == draws["plans"]["A"] == {"keyset": 212, "fused": 4}, "plan counts")
    costs = read("receipts/query-counts.json")["overall"]
    check(
        [
            costs[k]
            for k in ("initial_plan_calls", "diagnostic", "all_fused", "all_select")
        ]
        == [1499, 648, 216, 396],
        "calls",
    )
    print(
        "PASS. Aggregate checks for the archived subset and the paired development study."
    )


if __name__ == "__main__":
    main()
