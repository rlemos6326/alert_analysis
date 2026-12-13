"""Run the analysis stage by stage; shared by run, selftest and diagnose."""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
import yaml

from alert_analysis.anomalies import alert_anomalies, events, portfolio_anomalies
from alert_analysis.breakdown import frequent_high, high_share_vs_mtta, mix_summary, severity_table, top_severity, totals_by_period
from alert_analysis.charts_breakdown import draw_breakdown_charts
from alert_analysis.charts_frequency import draw_frequency_charts
from alert_analysis.charts_movement import draw_cross_period_charts
from alert_analysis.charts_trends import forecast_chart
from alert_analysis.clean import read_aliases
from alert_analysis.decompose import check_identities, count_decomposition, time_decomposition
from alert_analysis.ingest import IngestResult, ingest, input_folder
from alert_analysis.interventions import before_after, read_interventions
from alert_analysis.metrics import alert_table, kpis_by_period, latest_label, pareto_summary
from alert_analysis.ml_families import assign_families, family_rollup
from alert_analysis.ml_forecast import forecasts
from alert_analysis.ml_unusual import unusual_combinations
from alert_analysis.movement import compare_periods, series_labels, wins_and_regressions
from alert_analysis.panel import build_panel, sheet_rows
from alert_analysis.priority import priority_scores
from alert_analysis.quality import DataQuality
from alert_analysis.rankings import classify, rankings
from alert_analysis.recommend import portfolio_what_if, recommendations
from alert_analysis.report import write_reports
from alert_analysis.schema import BREAKDOWN, FREQUENCY
from alert_analysis.scoreboard import scoreboard_long, scoreboard_wide
from alert_analysis.trends import alert_trends, chronic_offenders, portfolio_trends, seasonality_note
from alert_analysis.coverage import DEFAULT_WARN_SHARE
from alert_analysis.validate import alias_suggestions, check_panel, check_period_totals, check_rows, check_sheets
from alert_analysis.viz import Charts

log = logging.getLogger(__name__)


@dataclass
class Context:
    """State passed between stages."""

    inputs: list[Path]
    out: Path
    config: dict
    dq: DataQuality = field(default_factory=DataQuality)
    stage: str = ""
    result: IngestResult | None = None
    freq_rows: pd.DataFrame | None = None
    brk_rows: pd.DataFrame | None = None
    panel: pd.DataFrame | None = None
    only: str | None = None
    tables: dict[str, pd.DataFrame] = field(default_factory=dict)
    charts: Charts = field(default_factory=Charts)
    latest: str = ""
    notes: dict[str, str] = field(default_factory=dict)


def stage_ingest(ctx: Context) -> None:
    """Find, read and pair the input workbooks."""
    ctx.result = ingest(ctx.inputs, ctx.config, ctx.dq)


def stage_panel(ctx: Context) -> None:
    """Apply aliases, combine duplicates and build the panel."""
    aliases = read_aliases(input_folder(ctx.inputs))
    ctx.freq_rows = sheet_rows(ctx.result, FREQUENCY, aliases, ctx.dq)
    ctx.brk_rows = sheet_rows(ctx.result, BREAKDOWN, aliases, ctx.dq)
    ctx.panel = build_panel(ctx.result, ctx.freq_rows, ctx.brk_rows)
    log.info("Panel: %d periods, %d alerts", ctx.panel["period_label"].nunique(), ctx.panel["alert_key"].nunique())


def stage_checks(ctx: Context) -> None:
    """Data-quality checks, alias suggestions and open questions."""
    check_sheets(ctx.result, ctx.dq)
    check_period_totals(ctx.panel, ctx.dq)
    check_rows(ctx.brk_rows, ctx.dq)
    check_panel(ctx.panel, ctx.freq_rows, ctx.brk_rows, ctx.dq, ctx.config.get("mtta_missing_warn_share", DEFAULT_WARN_SHARE))
    suggestions = alias_suggestions(ctx.panel, ctx.config["alias_suggestion_threshold"])
    ctx.dq.tables["alias_suggestions"] = suggestions
    if len(suggestions):
        ctx.dq.add("alias suggestions", f"{len(suggestions)} possible duplicate alert pairs; review alias_suggestions.csv",
                   level="info")
    for name, item in (ctx.config.get("open_questions") or {}).items():
        if item["answer"] == "default":
            ctx.dq.add("open questions", f"{name} unanswered; assumed: {item['assumption']}", level="info")


def _all_periods(ctx: Context) -> list[str]:
    """Every period label, in time order."""
    return ctx.panel.drop_duplicates("period_label").sort_values("period_start")["period_label"].tolist()


def _period_dir(ctx: Context, label: str) -> Path:
    """Folder for the single-period charts of one period."""
    folder = ctx.out / "charts" / "by_period" / label
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def stage_frequency(ctx: Context) -> None:
    """Sheet 1 metrics, rankings, classification and charts for the latest period."""
    if ctx.only == "breakdown":
        return
    cfg = ctx.config
    ctx.latest = latest_label(ctx.panel)
    alerts = alert_table(ctx.panel, ctx.latest, cfg["min_count_for_ranking"])
    ctx.tables["kpis_by_period"] = kpis_by_period(ctx.panel, cfg)
    ctx.tables["alerts"] = alerts
    ctx.tables["pareto_summary"] = pareto_summary(alerts, cfg["pareto_levels"])
    for name, table in rankings(alerts, cfg["top_n"], cfg["min_count_for_ranking"]).items():
        ctx.tables[f"rank_{name}"] = table
    ctx.tables["classification"], cuts = classify(alerts, cfg["quadrant_cut"])
    ctx.tables["classification_cuts"] = pd.DataFrame([cuts])
    kpis = ctx.tables["kpis_by_period"].set_index("period_label").loc[ctx.latest]
    charts = draw_frequency_charts(ctx.tables, cuts, kpis, ctx.latest, cfg["pareto_levels"], ctx.out / "charts")
    ctx.charts.drawn.update(charts.drawn)
    ctx.charts.skipped.update(charts.skipped)
    kpi_table = ctx.tables["kpis_by_period"].set_index("period_label")
    for label in _all_periods(ctx):
        past = alert_table(ctx.panel, label, cfg["min_count_for_ranking"])
        past_tables = {"alerts": past}
        for name, table in rankings(past, cfg["top_n"], cfg["min_count_for_ranking"]).items():
            past_tables[f"rank_{name}"] = table
        past_tables["classification"], past_cuts = classify(past, cfg["quadrant_cut"])
        draw_frequency_charts(past_tables, past_cuts, kpi_table.loc[label], label, cfg["pareto_levels"], _period_dir(ctx, label))
    log.info("Frequency analysis: latest period %s, %d alerts, %d charts", ctx.latest, len(alerts), len(charts.drawn))


def stage_breakdown(ctx: Context) -> None:
    """Sheet 2 HIGH/LOW analysis and charts for the latest period."""
    if ctx.only == "frequency":
        return
    cfg = ctx.config
    ctx.latest = latest_label(ctx.panel)
    severity = severity_table(ctx.panel, ctx.latest, cfg["min_count_for_ranking"], cfg["severity_mix_min_share"])
    ctx.tables["severity_totals_by_period"] = totals_by_period(ctx.panel)
    ctx.tables["severity"] = severity
    ctx.tables["severity_mix"] = mix_summary(severity)
    ctx.tables["rank_high"] = top_severity(severity, "high", cfg["top_n"])
    ctx.tables["rank_low"] = top_severity(severity, "low", cfg["top_n"])
    ctx.tables["frequent_high"] = frequent_high(severity, cfg["top_n"])
    ctx.tables["high_share_vs_mtta"] = pd.DataFrame([high_share_vs_mtta(severity)])
    charts = draw_breakdown_charts(severity, cfg["top_n"], ctx.latest, ctx.out / "charts")
    ctx.charts.drawn.update(charts.drawn)
    ctx.charts.skipped.update(charts.skipped)
    for label in _all_periods(ctx):
        past = severity_table(ctx.panel, label, cfg["min_count_for_ranking"], cfg["severity_mix_min_share"])
        draw_breakdown_charts(past, cfg["top_n"], label, _period_dir(ctx, label))
    log.info("Breakdown analysis: latest period %s, %d alerts, %d charts", ctx.latest, len(severity), len(charts.drawn))


def stage_cross_period(ctx: Context) -> None:
    """Scoreboard, movement, decomposition, trends and anomalies over the trend series."""
    cfg, panel = ctx.config, ctx.panel
    labels = series_labels(panel)
    if len(labels) < 2:
        ctx.notes["cross_period"] = f"Cross-period analysis needs at least 2 periods; found {len(labels)}."
        ctx.charts.skipped.update(draw_cross_period_charts(ctx.tables, panel, cfg, ctx.out / "charts").skipped)
        return
    wide = scoreboard_wide(panel, cfg)
    ctx.tables["scoreboard"] = wide
    ctx.tables["scoreboard_changes"] = scoreboard_long(wide, cfg["kpi_flat_tolerance"])
    previous, latest = labels[-2], labels[-1]
    movement = compare_periods(panel, previous, latest, cfg)
    ctx.tables["movement_vs_previous"] = movement
    ctx.tables["movement_vs_baseline"] = compare_periods(panel, labels[0], latest, cfg)
    ctx.tables["wins"], ctx.tables["regressions"] = wins_and_regressions(movement)
    ctx.tables["count_decomposition"] = count_decomposition(panel, previous, latest)
    ctx.tables["time_decomposition"], ctx.tables["time_contributions"] = time_decomposition(panel, previous, latest)
    gap = check_identities(ctx.tables["count_decomposition"], ctx.tables["time_decomposition"])
    log.info("Decomposition identities hold to %.1e", gap)
    ctx.tables["alert_trends"] = alert_trends(panel, cfg)
    ctx.tables["portfolio_trends"] = portfolio_trends(wide, cfg)
    ctx.tables["chronic_offenders"] = chronic_offenders(panel, cfg)
    ctx.tables["anomalies"], summary = alert_anomalies(panel, cfg)
    ctx.tables["portfolio_anomalies"] = portfolio_anomalies(wide, cfg)
    ctx.tables["events"] = events(movement)
    plan = read_interventions(input_folder(ctx.inputs), read_aliases(input_folder(ctx.inputs)), panel, ctx.dq)
    ctx.tables["interventions"] = before_after(panel, plan)
    ctx.notes["seasonality"] = seasonality_note(panel)
    ctx.notes["anomaly_summary"] = (f"{summary['evaluated_points']} alert-period points evaluated against prior periods; "
                                    f"the first {summary['insufficient_history_periods']} periods have insufficient history.")
    charts = draw_cross_period_charts(ctx.tables, panel, cfg, ctx.out / "charts")
    ctx.charts.drawn.update(charts.drawn)
    ctx.charts.skipped.update(charts.skipped)
    log.info("Cross-period: %d periods, %d anomalies flagged, %d wins, %d regressions", len(labels),
             len(ctx.tables["anomalies"]), len(ctx.tables["wins"]), len(ctx.tables["regressions"]))


def stage_ml(ctx: Context) -> None:
    """Optional section 9 features: alert families, unusual combinations, indicative forecast."""
    if not ctx.config["ml"]["enabled"]:
        ctx.notes["ml"] = "Optional ML features are switched off (ml.enabled: false)."
        ctx.charts.skipped["19_forecast"] = "optional ML switched off"
        return
    families, method = assign_families(ctx.panel, ctx.config, input_folder(ctx.inputs))
    ctx.tables["alert_families"] = families
    ctx.tables["family_by_period"], ctx.tables["family_summary"] = family_rollup(ctx.panel, families, ctx.config)
    ctx.notes["families"] = method
    ctx.tables["unusual_combinations"], ctx.notes["unusual"] = unusual_combinations(ctx.panel, ctx.config)
    ctx.tables["forecast"], ctx.notes["forecast"] = forecasts(ctx.panel, ctx.config)
    if len(ctx.tables["forecast"]) and "scoreboard" in ctx.tables:
        path = ctx.out / "charts" / "19_forecast.png"
        total = ctx.tables["forecast"].iloc[0]
        ctx.charts.drawn["19_forecast"] = (path, forecast_chart(ctx.tables["scoreboard"], total, path))
    else:
        ctx.charts.skipped["19_forecast"] = ctx.notes["forecast"].rstrip(".")
    log.info("ML: %d families, %d unusual combinations, %d forecasts", families["family"].nunique(),
             len(ctx.tables["unusual_combinations"]), len(ctx.tables["forecast"]))


def stage_recommend(ctx: Context) -> None:
    """Priority score, rule-based recommendations and portfolio what-ifs."""
    if "alerts" in ctx.tables:
        ctx.tables["priority"] = priority_scores(ctx.panel, ctx.tables["alerts"], ctx.tables.get("alert_trends"),
                                                 ctx.config["priority_weights"])
    ctx.tables["recommendations"] = recommendations(ctx.tables, ctx.panel, ctx.config)
    ctx.tables["what_if"] = portfolio_what_if(ctx.tables, ctx.config)
    log.info("Recommendations: %d", len(ctx.tables["recommendations"]))


def stage_write(ctx: Context) -> None:
    """Write panel.csv, alias suggestions, families, the reports and config_used.yaml."""
    ctx.out.mkdir(parents=True, exist_ok=True)
    if not ctx.latest:
        ctx.latest = latest_label(ctx.panel)
    ctx.panel.to_csv(ctx.out / "panel.csv", index=False)
    ctx.dq.tables["alias_suggestions"].to_csv(ctx.out / "alias_suggestions.csv", index=False)
    if "alert_families" in ctx.tables:
        ctx.tables["alert_families"].to_csv(ctx.out / "alert_families.csv", index=False)
    write_reports(ctx)
    (ctx.out / "config_used.yaml").write_text(yaml.safe_dump(ctx.config, sort_keys=False), encoding="utf-8")
    log.info("Outputs written to %s", ctx.out)


STAGES: list[tuple[str, Callable[[Context], None]]] = [
    ("ingest", stage_ingest),
    ("panel", stage_panel),
    ("checks", stage_checks),
    ("frequency analysis", stage_frequency),
    ("breakdown analysis", stage_breakdown),
    ("cross-period analysis", stage_cross_period),
    ("optional ML", stage_ml),
    ("recommendations", stage_recommend),
    ("write outputs", stage_write),
]


def run_pipeline(ctx: Context) -> Context:
    """Run every stage in order; ctx.stage names the stage in progress if one fails."""
    for name, stage in STAGES:
        ctx.stage = name
        log.info("Stage: %s", name)
        stage(ctx)
    return ctx
