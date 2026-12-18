"""Draw the paper panels directly from the archived aggregate and test receipt."""

import csv
import json
from itertools import accumulate
from pathlib import Path

import matplotlib as mpl

mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

HERE = Path(__file__).resolve().parent
OUT = HERE / "figures"
OUT.mkdir(exist_ok=True)
ROOT = HERE.parent
blue = "#155894"
teal = "#008376"
orange = "#b24e10"
ink = "#192e42"
gray = "#677889"
mpl.rcParams.update(
    {
        "font.size": 8.3,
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
with open(ROOT / "archive/contrasts.csv") as f:
    data = {(r["boot"], r["rank"], r["metric_p50"]): r for r in csv.DictReader(f)}


def save(fig, name):
    fig.savefig(
        OUT / (name + ".pdf"),
        bbox_inches="tight",
        pad_inches=0.04,
        metadata={"CreationDate": None},
    )
    fig.savefig(OUT / (name + ".png"), bbox_inches="tight", pad_inches=0.04, dpi=240)
    plt.close(fig)


def windows():
    windows = json.loads((ROOT / "archive/plan.json").read_text())["windows"]
    fig, ax = plt.subplots(figsize=(7, 1.98))
    ax.set_xlim(-3.1, 20.3)
    ax.set_ylim(-0.29, 3.98)
    ax.axis("off")
    ax.text(
        -3.1, 3.6, "Where does payment 85 first appear?", weight="bold", fontsize=10
    )
    for i in range(16):
        ax.text(i + 0.5, 3.03, str(i + 1), ha="center", color=gray)
    ax.text(-3.1, 3.03, "Window", color=gray)
    ax.text(18, 3.03, "Model calls", ha="center", color=gray)
    for j, (name, label) in enumerate(
        [("early", "Early"), ("uniform", "Uniform"), ("late", "Late")]
    ):
        y = 2.14 - j * 0.84
        row = windows[name]
        k = next(i for i, n in enumerate(accumulate(row)) if n >= 85)
        ax.text(-3.1, y + 0.27, label, va="center", weight="bold")
        for i, n in enumerate(row):
            ax.add_patch(
                Rectangle(
                    (i + 0.04, y),
                    0.92,
                    0.55,
                    fc=orange if i == k else blue if i < k else "#e8edf1",
                    lw=0,
                )
            )
            ax.text(
                i + 0.5,
                y + 0.27,
                str(n),
                ha="center",
                va="center",
                color="white" if i <= k else gray,
                fontsize=7.4,
            )
        ax.text(
            18,
            y + 0.27,
            f"{k + 1} + 1 = {k + 2}",
            ha="center",
            va="center",
            weight="bold",
        )
    for x, txt, col in [
        (-3.1, "Earlier pages", blue),
        (2.4, "Page with target", orange),
        (8.4, "Unread pages", "#d8e0e8"),
    ]:
        ax.add_patch(Rectangle((x, -0.24), 0.35, 0.22, fc=col))
        ax.text(x + 0.5, -0.13, txt, va="center", fontsize=8)
    ax.text(
        20,
        -0.13,
        "Cells count payments",
        ha="right",
        va="center",
        color=gray,
        fontsize=8,
    )
    save(fig, "windows")


def latency():
    fig, ax = plt.subplots(figsize=(3.19, 1.88))
    for i, pos in enumerate(["85", "249", "absent"]):
        for j, (boot, col) in enumerate([("N", orange), ("A", blue)]):
            y = 2 - i + 0.12 - 0.24 * j
            vals = [
                float(data[boot + str(r), pos, "elapsed"]["pct_vs_late"])
                for r in [1, 2]
            ]
            ax.plot(vals, [y, y], color=col, lw=1.4)
            for r, val in enumerate(vals):
                ax.scatter(
                    [val],
                    [y],
                    marker=["o", "s"][r],
                    facecolors=[col, "white"][r],
                    edgecolors=col,
                    s=21,
                    zorder=4,
                )
    ax.axvline(0, color=gray, lw=0.7)
    ax.set(
        xticks=[-50, -40, -30, -20, -10, 0, 10],
        yticks=[2, 1, 0],
        yticklabels=["85", "249", "Absent"],
        xlim=(-53, 11),
        ylim=(-0.43, 2.48),
    )
    ax.tick_params(axis="y", length=0)
    ax.grid(axis="x", color="#e3e8ec", lw=0.6)
    ax.set_xlabel("Change in session median (%)")
    ax.text(0, 1.08, "APC off", color=orange, transform=ax.transAxes, weight="bold")
    ax.text(0.31, 1.08, "APC on", color=blue, transform=ax.transAxes, weight="bold")
    ax.text(
        1, 1.08, "● Run 1   □ Run 2", ha="right", transform=ax.transAxes, fontsize=7.1
    )
    save(fig, "latency")


def tokens():
    fig, ax = plt.subplots(figsize=(3.1, 1.72))
    for i, pos in enumerate(["85", "249", "absent"]):
        for j, (m, col) in enumerate([("tokens", blue), ("uncached", teal)]):
            d = data["A1", pos, m]
            delta = int(float(d["early_minus_late"]))
            assert data["A2", pos, m]["early_minus_late"] == d["early_minus_late"]
            y = 2 - i + 0.16 - 0.32 * j
            ax.barh(y, delta, 0.22, fc=col)
            ax.text(
                delta + (270 if delta > 0 else -270),
                y,
                f"{delta:+,}",
                color=col,
                ha="left" if delta > 0 else "right",
                va="center",
                fontsize=7.6,
            )
    ax.axvline(0, color=ink, lw=0.6)
    ax.set(
        yticks=[2, 1, 0],
        yticklabels=["85", "249", "Absent"],
        xlim=(-10900, 12000),
        xticks=[],
    )
    ax.tick_params(axis="y", length=0)
    ax.spines["bottom"].set_visible(False)
    ax.text(0, 1.05, "Submitted", color=blue, transform=ax.transAxes, weight="bold")
    ax.text(0.52, 1.05, "Uncached", color=teal, transform=ax.transAxes, weight="bold")
    ax.set_xlabel("Early minus late (tokens per session)")
    save(fig, "tokens")


def rows():
    d = json.loads((ROOT / "receipts/cypher.json").read_text())["wide_candidate_rows"]
    fig, ax = plt.subplots(figsize=(3.12, 1.53))
    ax.set(
        xlim=(0, 1340),
        ylim=(-0.45, 3.5),
        yticks=[3, 2, 1, 0],
        yticklabels=["Full list", "Keyset", "Filter", "Fused"],
        xticks=[0, 512, 1024],
    )
    for y, k in enumerate(["full", "keyset", "select", "fused"]):
        n = d[k]
        ax.plot([0, n], [3 - y] * 2, lw=3, color=blue if y < 2 else teal)
        ax.scatter(
            n, 3 - y, s=24, color=blue if y < 2 else teal, clip_on=False, zorder=3
        )
        ax.text(n + 58, 3 - y, f"{n:,}", va="center")
    ax.grid(axis="x", color="#e3e8ec")
    ax.tick_params(axis="y", length=0)
    ax.set_xlabel("Candidate rows after lookahead removal")
    save(fig, "rows")


if __name__ == "__main__":
    windows()
    latency()
    tokens()
    rows()
