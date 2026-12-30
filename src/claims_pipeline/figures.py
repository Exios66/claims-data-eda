"""Draw the report figures from the profile. One hue carries data; grey carries context."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

TEAL, PALE, GREY, INK, MUTED = "#0e6f7a", "#9cc5c9", "#c9d3d2", "#10252a", "#425154"
TITLES = {"inpatient": "Inpatient", "outpatient": "Outpatient", "carrier": "Physician (carrier)", "pde": "Drug fills"}

plt.rcParams.update({
    "figure.dpi": 200, "savefig.dpi": 200, "font.family": "DejaVu Sans", "font.size": 9,
    "text.color": INK, "axes.labelcolor": MUTED, "axes.edgecolor": GREY, "axes.titlesize": 10,
    "axes.titleweight": "bold", "axes.titlelocation": "left", "axes.spines.top": False, "axes.spines.right": False,
    "xtick.color": MUTED, "ytick.color": MUTED, "xtick.major.size": 0, "ytick.major.size": 0,
    "axes.grid.axis": "y", "grid.color": "#e6eceb", "grid.linewidth": 0.8, "axes.axisbelow": True,
})


def _compact(value: float) -> str:
    for size, suffix in ((1e6, "M"), (1e3, "K")):
        if abs(value) >= size:
            return f"{value / size:.1f}".removesuffix(".0") + suffix
    return f"{value:,.0f}"


def _barh(ax, labels, values, texts, color=TEAL) -> None:
    ax.barh(range(len(labels)), values, color=color, height=0.68)
    ax.set_yticks(range(len(labels)), labels, color=INK)
    ax.invert_yaxis()
    ax.set_xticks([])
    ax.spines[["bottom", "left"]].set_visible(False)
    ax.set_xlim(0, max(values) * 1.22)
    for i, (value, text) in enumerate(zip(values, texts, strict=True)):
        ax.text(value + max(values) * 0.015, i, text, va="center", fontsize=8.5, color=MUTED)


def monthly_volume(p: dict):
    fig, axes = plt.subplots(2, 2, figsize=(6.6, 4.6), sharex=True)
    months = [f"{y}-{m:02d}" for y in (2008, 2009, 2010) for m in range(1, 13)]
    for ax, kind in zip(axes.flat, TITLES, strict=True):
        found = {r["month"]: r["events"] for r in p["monthly"] if r["claim_type"] == kind}
        values = [found.get(m, 0) for m in months]
        ax.fill_between(range(36), values, color=TEAL, alpha=0.12, linewidth=0)
        ax.plot(range(36), values, color=TEAL, linewidth=2)
        ax.set_title(TITLES[kind])
        ax.set_ylim(0)
        ax.set_xlim(0, 35)
        ax.set_xticks([0, 12, 24], ["2008", "2009", "2010"], ha="left")
        ax.yaxis.set_major_formatter(lambda v, _: _compact(v))
        ax.yaxis.set_major_locator(plt.MaxNLocator(4))
        ax.grid(True)
    return fig


def demographics(p: dict):
    fig, axes = plt.subplots(1, 2, figsize=(6.6, 3.6))
    total = p["beneficiaries"]
    for ax, key, title in zip(axes, ("age_bands", "top_states"), ("Age in 2008", "Ten largest states"), strict=True):
        rows = p[key]
        values = [r["people"] for r in rows]
        _barh(ax, [r["label"] for r in rows], values, [f"{100 * v / total:.1f}%" for v in values])
        ax.set_title(title)
    return fig


def chronic_conditions(p: dict):
    rows = sorted(p["conditions"], key=lambda r: r["pct"]["2009"])
    fig, ax = plt.subplots(figsize=(6.6, 4.6))
    for i, row in enumerate(rows):
        values = [row["pct"][y] for y in ("2008", "2009", "2010")]
        ax.plot([min(values), max(values)], [i, i], color=GREY, linewidth=2, zorder=1)
        for value, face, edge in zip(values, (PALE, TEAL, "white"), (PALE, TEAL, TEAL), strict=True):
            ax.scatter(value, i, s=52, facecolor=face, edgecolor=edge, linewidth=1.6, zorder=2,
                       label={PALE: "2008", TEAL: "2009", "white": "2010"}[face] if i == 0 else None)
    ax.set_yticks(range(len(rows)), [r["label"] for r in rows], color=INK)
    ax.set_xlim(0)
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    ax.set_xlabel("Share of beneficiaries with a summary that year")
    ax.grid(True, axis="x")
    ax.spines["left"].set_visible(False)
    ax.legend(loc="lower right", frameon=False, ncols=3)
    return fig


def adjudication(p: dict):
    rows = [r for r in p["adjudication"]["by_code"] if r["code"] != "A"]
    main = [r for r in rows if r["category"] != "secondary_payer"][:7]
    payer = sum(r["lines"] for r in rows if r["category"] == "secondary_payer")
    items = [(f"{r['label']} ({r['code']})", r["lines"], r["category"] == "denied") for r in main]
    items = sorted([*items, ("Medicare secondary payer (all)", payer, False)], key=lambda r: -r[1])
    total = p["adjudication"]["lines"]
    fig, ax = plt.subplots(figsize=(6.6, 3.7))
    _barh(ax, [i[0] for i in items], [i[1] for i in items],
          [f"{_compact(i[1])}  ({100 * i[1] / total:.2f}%)" for i in items], [TEAL if i[2] else GREY for i in items])
    handles = [plt.Rectangle((0, 0), 1, 1, color=TEAL), plt.Rectangle((0, 0), 1, 1, color=GREY)]
    ax.legend(handles, ["Denial code", "Other code"], loc="lower right", frameon=False)
    return fig


def concentration(p: dict):
    fig, axes = plt.subplots(1, 2, figsize=(6.6, 3.6), sharey=True)
    panels = (("providers", "Physician service lines", "providers"),
              ("utilization", "All claim events", "beneficiaries"))
    for ax, (key, title, who) in zip(axes, panels, strict=True):
        curve = p[key]["curve"]
        ax.plot([0, 100], [0, 100], color=GREY, linewidth=1.5)
        ax.plot(range(101), curve, color=TEAL, linewidth=2)
        ax.scatter([20], [curve[20]], color=TEAL, s=40, zorder=3)
        ax.annotate(f"Busiest 20% account\nfor {curve[20]:.0f}%", (96, 8), ha="right", color=INK)
        ax.set(title=title, xlim=(0, 100), ylim=(0, 102), xlabel=f"{who.capitalize()}, busiest first")
        ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
        ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
        ax.grid(True)
    return fig


def top_diagnoses(p: dict):
    rows = p["top_diagnoses"][:12]
    fig, ax = plt.subplots(figsize=(6.6, 4.2))
    _barh(ax, [f"{r['label']}  {r['code']}".strip() for r in rows], [r["claims"] for r in rows],
          [_compact(r["claims"]) for r in rows])
    return fig


FIGURES = {
    "monthly-volume": monthly_volume,
    "adjudication": adjudication,
    "chronic-conditions": chronic_conditions,
    "concentration": concentration,
    "demographics": demographics,
    "top-diagnoses": top_diagnoses,
}


def draw_all(profile: dict, folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, draw in FIGURES.items():
        fig = draw(profile)
        fig.tight_layout()
        path = folder / f"{name}.png"
        # No Software tag, so the same profile gives the same file.
        fig.savefig(path, facecolor="white", metadata={"Software": None})
        plt.close(fig)
        paths.append(path)
    return paths
