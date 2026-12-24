"""Documentation artefacts: lineage graph, catalog, KPI charts."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402

from . import kpis  # noqa: E402
from .engine import Warehouse  # noqa: E402

INK = "#191919"
INK_2 = "#666666"
GRID = "#e6e6e6"
LAYER_COLORS = {"source": "#8a8a8a", "staging": "#257de0", "marts": "#f47230"}
SEQ_BLUES = ["#eaf2fc", "#c3dbf6", "#8fbcef", "#5a9be6", "#257de0", "#1a5aa6", "#103a6c"]


def lineage_edges(wh: Warehouse) -> tuple[dict[str, str], list[tuple[str, str]]]:
    """Return {node: layer} and parent->child edges, raw sources included."""
    nodes: dict[str, str] = {}
    edges: list[tuple[str, str]] = []
    for m in wh.models.values():
        nodes[m.name] = m.schema
        for sch, tbl in m.sources:
            src = f"{sch}.{tbl}"
            nodes[src] = "source"
            edges.append((src, m.name))
        for r in m.refs:
            edges.append((r, m.name))
    return nodes, sorted(set(edges))


def _depths(nodes: dict[str, str], edges: list[tuple[str, str]]) -> dict[str, int]:
    parents: dict[str, list[str]] = {n: [] for n in nodes}
    for a, b in edges:
        parents[b].append(a)
    memo: dict[str, int] = {}

    def depth(n: str) -> int:
        if n not in memo:
            memo[n] = 0 if not parents[n] else 1 + max(depth(p) for p in parents[n])
        return memo[n]

    return {n: depth(n) for n in nodes}


def draw_lineage(wh: Warehouse, out: Path) -> Path:
    nodes, edges = lineage_edges(wh)
    depth = _depths(nodes, edges)
    cols: dict[int, list[str]] = {}
    for n in sorted(nodes, key=lambda x: (depth[x], x)):
        cols.setdefault(depth[n], []).append(n)
    max_rows = max(len(v) for v in cols.values())
    pos = {}
    for d, names in cols.items():
        offset = (max_rows - len(names)) / 2
        for i, n in enumerate(names):
            pos[n] = (d * 3.2, -(i + offset) * 1.0)
    fig, ax = plt.subplots(figsize=(3.2 * len(cols) + 1.5, max_rows * 0.8 + 1.6), dpi=150)
    w, h = 2.5, 0.56
    for a, b in edges:
        (x1, y1), (x2, y2) = pos[a], pos[b]
        ax.annotate("", xy=(x2 - w / 2, y2), xytext=(x1 + w / 2, y1),
                    arrowprops=dict(arrowstyle="-|>", color="#9c9c9c", lw=1.0,
                                    connectionstyle="arc3,rad=0.0", shrinkA=0, shrinkB=2))
    for n, (x, y) in pos.items():
        layer = nodes[n]
        m = wh.models.get(n)
        label = n if m is None else f"{n}\n[{m.materialized}]"
        ax.add_patch(FancyBboxPatch((x - w / 2, y - h / 2), w, h, boxstyle="round,pad=0.02,rounding_size=0.08",
                                    fc="white", ec=LAYER_COLORS[layer], lw=2, zorder=3))
        ax.text(x, y, label, ha="center", va="center", fontsize=7.5, color=INK, zorder=4)
    for layer, c in LAYER_COLORS.items():
        ax.plot([], [], "s", color=c, label={"source": "raw source", "staging": "staging (views)",
                                             "marts": "marts (star schema)"}[layer])
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.01), ncol=3, frameon=False, fontsize=8)
    ax.set_title("Model lineage: raw -> staging -> marts (topologically ordered DAG)",
                 fontsize=10, color=INK, loc="left", pad=8)
    xs = [p[0] for p in pos.values()]
    ys = [p[1] for p in pos.values()]
    ax.set_xlim(min(xs) - 1.5, max(xs) + 1.5)
    ax.set_ylim(min(ys) - 0.8, max(ys) + 0.8)
    ax.axis("off")
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return out


def _style(ax):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color("#bdbdbd")
    ax.tick_params(colors=INK_2, labelsize=8)
    ax.grid(axis="y", color=GRID, lw=0.8)
    ax.set_axisbelow(True)


def draw_kpi_chart(wh: Warehouse, out: Path) -> Path:
    rows = kpis.monthly(wh)
    months = [r["year_month"] for r in rows]
    rev = [r["revenue"] / 1000 for r in rows]
    rr = [r["return_rate_pct"] for r in rows]
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(9, 6), dpi=150, sharex=True,
                                 gridspec_kw={"height_ratios": [3, 2], "hspace": 0.25})
    bars = a1.bar(months, rev, color="#257de0", width=0.7)
    a1.set_ylabel("Net revenue (k$)", color=INK_2, fontsize=9)
    a1.set_title("Monthly net revenue (cancelled orders excluded)", loc="left", fontsize=10, color=INK)
    for b, v in zip(bars, rev):
        if b is bars[0] or b is bars[-1] or v == max(rev):
            a1.text(b.get_x() + b.get_width() / 2, v, f"{v:,.0f}k", ha="center", va="bottom",
                    fontsize=7.5, color=INK)
    _style(a1)
    a2.plot(months, rr, color="#f47230", lw=2, marker="o", ms=5)
    a2.set_ylabel("Returned value (%)", color=INK_2, fontsize=9)
    a2.set_title("Return rate by order month (refunds / net revenue)", loc="left", fontsize=10, color=INK)
    a2.set_ylim(0, max(rr) * 1.3)
    _style(a2)
    plt.setp(a2.get_xticklabels(), rotation=45, ha="right")
    fig.text(0.01, 0.005, "Synthetic data, fictional retailer. Months Oct-Nov 2026 arrived in incremental batch 2.",
             fontsize=7, color=INK_2)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return out


def draw_cohort_chart(wh: Warehouse, out: Path, max_offset: int = 6) -> Path:
    rows = [r for r in kpis.cohorts(wh) if r["month_offset"] <= max_offset]
    cohorts_ = sorted({r["cohort"] for r in rows})
    grid = [[None] * (max_offset + 1) for _ in cohorts_]
    for r in rows:
        grid[cohorts_.index(r["cohort"])][r["month_offset"]] = r["retention_pct"]
    fig, ax = plt.subplots(figsize=(8, 0.42 * len(cohorts_) + 1.4), dpi=150)
    vals = [v for row in grid for v in row[1:] if v is not None]
    vmin, vmax = min(vals), max(vals)
    for i, row in enumerate(grid):
        for j, v in enumerate(row):
            if v is None:
                continue
            if j == 0:
                color, txt = "#f2f2f2", INK
            else:
                k = min(int((v - vmin) / max(vmax - vmin, 1e-9) * (len(SEQ_BLUES) - 1)), len(SEQ_BLUES) - 1)
                color = SEQ_BLUES[k]
                txt = "white" if k >= 4 else INK
            ax.add_patch(plt.Rectangle((j, i), 0.96, 0.92, color=color))
            ax.text(j + 0.48, i + 0.46, f"{v:.0f}%", ha="center", va="center", fontsize=7, color=txt)
    ax.set_xlim(0, max_offset + 1)
    ax.set_ylim(len(cohorts_), 0)
    ax.set_xticks([j + 0.48 for j in range(max_offset + 1)], [f"M+{j}" for j in range(max_offset + 1)])
    ax.set_yticks([i + 0.46 for i in range(len(cohorts_))], cohorts_)
    ax.tick_params(length=0, labelsize=8, colors=INK_2)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.set_title("Customer cohort retention (share of first-order cohort ordering again)",
                 loc="left", fontsize=10, color=INK)
    fig.text(0.01, -0.01, f"Shading: light = {vmin:.0f}%, dark = {vmax:.0f}% (M+1 onwards). Synthetic data.",
             fontsize=7, color=INK_2)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return out


def write_catalog(wh: Warehouse, out: Path) -> Path:
    from .datatests import compile_tests

    tests_by_model: dict[str, int] = {}
    for t in compile_tests(wh):
        tests_by_model[t.model] = tests_by_model.get(t.model, 0) + 1
    lines = ["# Model catalog", "", "Generated by `python -m warehouse docs`.", ""]
    from .project import topo_sort
    order = topo_sort({n: m.refs for n, m in wh.models.items()})
    lines += ["| model | layer | materialized | unique_key | depends on | rows | data tests |",
              "|---|---|---|---|---|---|---|"]
    for n in order:
        m = wh.models[n]
        deps = ", ".join(m.refs + [f"{a}.{b}" for a, b in m.sources])
        rows = wh.count(m.relation) if wh.exists(m.schema, m.name) else "-"
        lines.append(f"| {n} | {m.schema} | {m.materialized} | {m.unique_key or ''} | {deps} | {rows} | "
                     f"{tests_by_model.get(n, 0)} |")
    lines.append("")
    for n in order:
        m = wh.models[n]
        if not wh.exists(m.schema, m.name):
            continue
        lines += [f"## {m.relation}", "", "| column | type |", "|---|---|"]
        for col in wh.con.execute(f"DESCRIBE {m.relation}").fetchall():
            lines.append(f"| {col[0]} | {col[1]} |")
        lines.append("")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    return out
