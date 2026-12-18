"""Render the plan boundary and the distribution across two separate hosts."""

from pathlib import Path
import json
from statistics import median

import matplotlib as mpl

mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import StrMethodFormatter

here = Path(__file__).resolve().parent
data = here.parent / "results"
db = json.loads((data / "db-graphs.json").read_text())
linked = [b for b in db if b["kind"] == "linked"]
service = json.loads((data / "strata.json").read_text())
ink, blue, orange, teal = "#192e42", "#155894", "#b24e10", "#008376"
mpl.rcParams.update(
    {
        "font.size": 8.2,
        "text.color": ink,
        "axes.labelcolor": ink,
        "xtick.color": ink,
        "ytick.color": ink,
        "axes.edgecolor": "#b4c0ca",
        "axes.spines.right": False,
        "axes.spines.top": False,
        "axes.spines.left": False,
        "axes.axisbelow": True,
        "pdf.fonttype": 42,
        "font.family": "DejaVu Sans",
        "axes.titlesize": 9,
        "axes.titleweight": "bold",
    }
)
fig, (left, right) = plt.subplots(1, 2, figsize=(7.05, 2.34))
fig.subplots_adjust(wspace=0.38)
for ax in left, right:
    ax.grid(axis="y", color="#dce4eb", lw=0.65)
    ax.tick_params(axis="both", length=0, pad=3.8)
left.set_title("(a)  Early matches let the client stop", loc="left", pad=9)
left.set_yscale("log")
left.set_ylim(0.59, 39)
left.set_yticks([1, 2, 5, 10, 20])
left.yaxis.set_major_formatter(StrMethodFormatter("{x:g}"))
left.minorticks_off()
left.set_ylabel("DB time  (ms, log scale)")
left.set_xticks(range(4), ["2", "64", "128", "Absent"])
left.set_xlabel("Rank of first qualifying payment")
for plan, name, color, marker, offset in [
    ("point", "Point", ink, "^", -0.07),
    ("batch", "Batch", orange, "s", 0),
    ("fused", "Fused", teal, "o", 0.07),
]:
    for j, pos in enumerate(("early", "middle", "last", "absent")):
        cell = [
            b[plan]["ms"]
            for b in linked
            if b["n"] == 128 and b["fan"] == 6 and b["pos"] == pos
        ]
        left.scatter(
            [j + offset] * len(cell),
            cell,
            s=8,
            marker=marker,
            color=color,
            alpha=0.27,
            lw=0,
        )
        left.plot(
            j + offset,
            median(cell),
            lw=0,
            ms=4.2,
            marker=marker,
            color=color,
            label=name if not j else None,
        )
left.set_xlim(-0.38, 3.38)
left.legend(
    loc="upper left",
    frameon=False,
    borderaxespad=0.1,
    handlelength=1.1,
    handletextpad=0.3,
    fontsize=7.7,
)
right.set_title("(b)  Savings across 96 temporal graphs", loc="left", pad=9)
right.axvline(0, ls=":", color=ink, lw=0.9)
for vals, name, color, style in [
    (
        [100 * (1 - b["fused"]["ms"] / b["batch"]["ms"]) for b in linked],
        "DB only",
        teal,
        "-",
    ),
    (service["bc_completed_graph_savings_pct"], "Full session", blue, "--"),
]:
    xs = sorted(vals)
    right.step(
        xs,
        [100 * (j + 1) / len(xs) for j in range(len(xs))],
        where="post",
        lw=1.65,
        color=color,
        ls=style,
        label=name,
    )
    right.plot([median(xs)], [50], marker="o", ms=4, color=color)
right.set_ylabel("Cumulative share  (%)")
right.set_yticks([0, 25, 50, 75, 100])
right.set_ylim(-2, 104)
right.set_xticks([-20, 0, 20, 40, 60, 80, 100])
right.set_xlabel("Time saved by fusion over batching  (%)")
right.legend(loc="lower center", bbox_to_anchor=(0.56, 0.50), frameon=False, fontsize=8)
out = here / "figures"
out.mkdir(exist_ok=True)
fig.savefig(
    out / "physical.pdf",
    bbox_inches="tight",
    pad_inches=0.05,
    metadata={"CreationDate": None},
)
fig.savefig(out / "physical.png", bbox_inches="tight", pad_inches=0.05, dpi=280)
