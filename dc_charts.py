#!/usr/bin/env python3
"""Charts for a datacenter_alert_report_*.xlsx written by pagerduty_dc_report.py.

Standalone and offline: reads the workbook (read-only) and writes PNG charts plus a small index.html
into a new subfolder of the project root. It makes no network calls.

Charts:
  1. top_alerts_per_dc   most frequent alerts in each datacenter (sheet "Top Alerts per DC")
  2. mtta_by_dc          median and p90 time to acknowledge per datacenter (sheet "DC Response Metrics")
  3. mttr_by_dc          median and p90 time to resolve per datacenter, 24h auto-resolves excluded
  4. fix_first           alerts to fix first across all datacenters (sheet "Fix First (Priority)")
  5. fix_first_per_dc    alerts to fix first within each datacenter (computed from "Raw Cleansed Data")

Usage:
  python dc_charts.py datacenter_alert_report_202609_to_202611.xlsx
  python dc_charts.py report.xlsx --out dc_charts_output --top-n 5 --max-dcs 12 --fix-n 15
"""
import argparse
import html
import logging
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

log = logging.getLogger("dc_charts")

SHEET_TOP, SHEET_DC, SHEET_FIX = "Top Alerts per DC", "DC Response Metrics", "Fix First (Priority)"
SHEET_RAW = "Raw Cleansed Data"
REQUIRED = {
    SHEET_TOP: ["datacenter", "alert_name", "incidents", "rank_in_dc"],
    SHEET_DC: ["datacenter", "incidents", "median_mtta_min", "p90_mtta_min", "median_mttr_min", "p90_mttr_min"],
    SHEET_FIX: ["alert_name", "incidents", "priority_score"],
}
DEFAULT_OUT = "dc_charts_output"
COLORS = {"bar": "#3b6ea5", "p90": "#d9822b", "mtta": "#3b6ea5", "mttr": "#2e8b57", "auto": "#b0b0b0"}


def load_sheet(path: Path, sheet: str) -> pd.DataFrame:
    """Read one sheet and check its required columns; errors name structure only, never cell values."""
    try:
        frame = pd.read_excel(path, sheet_name=sheet)
    except ValueError:
        raise SystemExit(f"Sheet '{sheet}' not found in the workbook.")
    missing = [c for c in REQUIRED[sheet] if c not in frame.columns]
    if missing:
        raise SystemExit(f"Sheet '{sheet}' is missing columns: {missing}")
    return frame


def short(text: object, width: int = 50) -> str:
    """Shorten a long name, keeping its tail so names that differ only at the end stay distinguishable."""
    text = " ".join(str(text).split())
    if len(text) <= width:
        return text
    tail = max(8, width // 4)
    return f"{text[:width - tail - 1]}…{text[-tail:]}"


def hbar(ax: plt.Axes, labels: list, values: pd.Series, color: str, label: str = None) -> list:
    """Horizontal bars at numeric positions, so labels placed by row position always line up with their bar
    (string categories would merge any two identical labels into one bar and shift everything above)."""
    positions = list(range(len(labels)))
    ax.barh(positions, values, color=color, label=label)
    ax.set_yticks(positions)
    ax.set_yticklabels(labels)
    return positions


def save(fig: plt.Figure, out: Path, name: str) -> Path:
    path = out / f"{name}.png"
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    log.info("Wrote %s", path.name)
    return path


def chart_top_alerts(top: pd.DataFrame, dcs: pd.DataFrame, out: Path, top_n: int, max_dcs: int) -> Path:
    """One small bar panel per datacenter, ordered by datacenter volume."""
    order = dcs.sort_values(["incidents", "datacenter"], ascending=[False, True])["datacenter"].tolist()[:max_dcs]
    order = [d for d in order if d in set(top["datacenter"])]
    cols = 3 if len(order) > 4 else max(1, len(order))
    rows = -(-len(order) // cols)
    fig, axes = plt.subplots(rows, cols, figsize=(6.2 * cols, 2.6 * rows + 0.8), squeeze=False)
    for ax, dc in zip(axes.ravel(), order):
        part = top[(top["datacenter"] == dc) & (top["rank_in_dc"] <= top_n)].sort_values("rank_in_dc")
        part = part.iloc[::-1]
        hbar(ax, [short(a) for a in part["alert_name"]], part["incidents"], COLORS["bar"])
        for y, value in enumerate(part["incidents"]):
            ax.text(value, y, f" {int(value):,}", va="center", fontsize=7)
        ax.set_title(f"{dc}  ({int(dcs.loc[dcs['datacenter'] == dc, 'incidents'].iloc[0]):,} incidents)", fontsize=9)
        ax.tick_params(labelsize=7)
        ax.margins(x=0.15)
    for ax in axes.ravel()[len(order):]:
        ax.axis("off")
    fig.suptitle(f"Top {top_n} alerts per datacenter (incident count)", fontsize=12)
    fig.tight_layout()
    return save(fig, out, "1_top_alerts_per_dc")


def chart_response(dcs: pd.DataFrame, out: Path, kind: str, max_dcs: int) -> Path:
    """Median bars with a p90 marker per datacenter. kind is 'mtta' or 'mttr'."""
    median_col, p90_col = f"median_{kind}_min", f"p90_{kind}_min"
    note = ""
    if kind == "mttr" and "median_mttr_excl_auto_min" in dcs.columns:
        median_col, p90_col, note = "median_mttr_excl_auto_min", "p90_mttr_excl_auto_min", " (24h auto-resolves excluded)"
    frame = dcs.sort_values(["incidents", "datacenter"], ascending=[False, True]).head(max_dcs)
    frame = frame.sort_values([median_col, "datacenter"], ascending=[True, True], na_position="first")
    fig, ax = plt.subplots(figsize=(9, 0.42 * len(frame) + 1.6))
    labels = [f"{d} (n={int(n):,})" for d, n in zip(frame["datacenter"], frame["incidents"])]
    positions = hbar(ax, labels, frame[median_col], COLORS[kind], label="median")
    if p90_col in frame.columns:
        ax.scatter(frame[p90_col], positions, marker="D", color=COLORS["p90"], zorder=3, s=28, label="p90")
    for y, value in enumerate(frame[median_col]):
        if pd.notna(value):
            ax.text(value, y, f" {value:,.0f}", va="center", fontsize=7)
    ax.set_xlabel("minutes")
    ax.set_title(f"{kind.upper()} by datacenter{note}\nbars = median, diamonds = p90; datacenters ordered by median", fontsize=10)
    ax.legend(fontsize=8, loc="lower right")
    ax.tick_params(labelsize=8)
    fig.tight_layout()
    return save(fig, out, f"{2 if kind == 'mtta' else 3}_{kind}_by_dc")


def chart_fix_first(fix: pd.DataFrame, out: Path, fix_n: int) -> Path:
    """Highest priority scores, with incident count and median MTTR annotated."""
    frame = fix.sort_values(["priority_score", "alert_name"], ascending=[False, True]).head(fix_n).iloc[::-1]
    mttr = "median_mttr_excl_auto_min" if "median_mttr_excl_auto_min" in frame.columns else "median_mttr_min"
    fig, ax = plt.subplots(figsize=(11, 0.45 * len(frame) + 1.8))
    hbar(ax, [short(a, 55) for a in frame["alert_name"]], frame["priority_score"], COLORS["bar"])
    for y, row in enumerate(frame.itertuples()):
        extra = f" {row.priority_score:,.0f}  |  {int(row.incidents):,} incidents"
        value = getattr(row, mttr, float("nan")) if mttr in frame.columns else float("nan")
        if pd.notna(value):
            extra += f", median MTTR {value:,.0f} min"
        ax.text(row.priority_score, y, extra, va="center", fontsize=7)
    ax.set_xlabel("priority score = real incidents × median MTTR (hours)")
    ax.set_title(f"Fix first: top {len(frame)} alerts by priority score\n"
                 "24h auto-resolves are excluded from the score; they reflect ignored alerts, not fix time", fontsize=10)
    ax.margins(x=0.45)
    ax.tick_params(labelsize=8)
    fig.tight_layout()
    return save(fig, out, "4_fix_first")


def load_dc_priority(path: Path, top: pd.DataFrame) -> tuple:
    """Per-datacenter priority = real (non-auto-resolved) incidents x median MTTR excl. auto-resolves / 60,
    the same formula pagerduty_dc_report uses globally. Uses every incident from "Raw Cleansed Data" when
    present; otherwise falls back to "Top Alerts per DC", which only holds each datacenter's top alerts."""
    cols = ["datacenter", "alert_name", "auto_resolved", "mttr_excl_auto"]
    try:
        raw = pd.read_excel(path, sheet_name=SHEET_RAW, usecols=lambda c: c in cols)
    except ValueError:
        raw = pd.DataFrame()
    if all(c in raw.columns for c in cols):
        g = raw.groupby(["datacenter", "alert_name"])
        out = g.agg(incidents=("alert_name", "size"), auto_resolved=("auto_resolved", "sum"),
                    median_mttr_excl_auto_min=("mttr_excl_auto", "median")).reset_index()
        source = "all incidents"
    else:
        need = ["median_mttr_excl_auto_min", "auto_resolved"]
        if any(c not in top.columns for c in need):
            raise SystemExit(f"No '{SHEET_RAW}' sheet, and '{SHEET_TOP}' lacks columns {need}; "
                             "cannot build the per-datacenter fix-first chart.")
        out = top[["datacenter", "alert_name", "incidents", "auto_resolved", "median_mttr_excl_auto_min"]].copy()
        source = "only each datacenter's top alerts"
        log.warning("'%s' sheet not found; per-datacenter fix-first uses %s", SHEET_RAW, source)
    real = out["incidents"] - out["auto_resolved"]
    out["priority_score"] = (real * out["median_mttr_excl_auto_min"].fillna(0) / 60).round(2)
    return out, source


def chart_fix_first_per_dc(prio: pd.DataFrame, source: str, dcs: pd.DataFrame, out: Path,
                           dc_n: int, max_dcs: int) -> Path:
    """One panel per datacenter: its alerts with the highest priority score."""
    order = dcs.sort_values(["incidents", "datacenter"], ascending=[False, True])["datacenter"].tolist()[:max_dcs]
    order = [d for d in order if d in set(prio["datacenter"])]
    cols = 3 if len(order) > 4 else max(1, len(order))
    rows = -(-len(order) // cols)
    fig, axes = plt.subplots(rows, cols, figsize=(6.6 * cols, 2.6 * rows + 1.0), squeeze=False)
    for ax, dc in zip(axes.ravel(), order):
        part = prio[prio["datacenter"] == dc].sort_values(["priority_score", "alert_name"], ascending=[False, True])
        part = part.head(dc_n).iloc[::-1]
        hbar(ax, [short(a, 40) for a in part["alert_name"]], part["priority_score"], COLORS["bar"])
        for y, row in enumerate(part.itertuples()):
            ax.text(row.priority_score, y, f" {row.priority_score:,.0f} ({int(row.incidents):,} inc.)",
                    va="center", fontsize=7)
        ax.set_title(dc, fontsize=9)
        ax.tick_params(labelsize=7)
        ax.margins(x=0.4)
    for ax in axes.ravel()[len(order):]:
        ax.axis("off")
    fig.suptitle(f"Fix first per datacenter: top {dc_n} alerts by priority score ({source})\n"
                 "priority = real incidents x median MTTR (hours); 24h auto-resolves excluded", fontsize=11)
    fig.tight_layout()
    return save(fig, out, "5_fix_first_per_dc")


def write_index(out: Path, source: Path, charts: list) -> Path:
    """Local HTML page that references the PNGs by relative path; no external resources."""
    body = "\n".join(f'<h2>{html.escape(t)}</h2><img src="{p.name}" style="max-width:100%">' for t, p in charts)
    page = (f"<!doctype html><meta charset='utf-8'><title>Datacenter alert charts</title>"
            f"<body style='font-family:sans-serif;margin:2em'><h1>Datacenter alert charts</h1>"
            f"<p>Source: {html.escape(source.name)}</p>{body}</body>")
    path = out / "index.html"
    path.write_text(page, encoding="utf-8")
    return path


def parse_args(argv: list) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("workbook", type=Path, help="datacenter_alert_report_*.xlsx")
    p.add_argument("--out", type=Path, default=None,
                   help=f"output folder (default: <project root>/{DEFAULT_OUT}/<workbook name>)")
    p.add_argument("--top-n", type=int, default=5, help="alerts shown per datacenter")
    p.add_argument("--max-dcs", type=int, default=12, help="most active datacenters to chart")
    p.add_argument("--fix-n", type=int, default=15, help="alerts shown in the all-datacenter fix-first chart")
    p.add_argument("--dc-fix-n", type=int, default=5, help="alerts shown per datacenter in the per-datacenter fix-first chart")
    return p.parse_args(argv)


def main(argv: list = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if not args.workbook.is_file():
        raise SystemExit("Workbook not found; check the path.")
    out = args.out or Path(__file__).resolve().parent / DEFAULT_OUT / args.workbook.stem
    out.mkdir(parents=True, exist_ok=True)

    top, dcs, fix = (load_sheet(args.workbook, s) for s in (SHEET_TOP, SHEET_DC, SHEET_FIX))
    prio, prio_source = load_dc_priority(args.workbook, top)
    charts = [
        ("Top alerts per datacenter", chart_top_alerts(top, dcs, out, args.top_n, args.max_dcs)),
        ("MTTA by datacenter", chart_response(dcs, out, "mtta", args.max_dcs)),
        ("MTTR by datacenter", chart_response(dcs, out, "mttr", args.max_dcs)),
        ("Fix first", chart_fix_first(fix, out, args.fix_n)),
        ("Fix first per datacenter",
         chart_fix_first_per_dc(prio, prio_source, dcs, out, args.dc_fix_n, args.max_dcs)),
    ]
    index = write_index(out, args.workbook, charts)
    log.info("Done: %d charts and %s in %s", len(charts), index.name, out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
