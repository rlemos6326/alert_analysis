"""Rule-based, deterministic recommendations with evidence, actions, what-if and confidence (section 10).

Wording describes patterns ("is consistent with", "suggests"); it never asserts a cause.
What-if figures are arithmetic on the latest period, not predictions.
"""

import numpy as np
import pandas as pd

from alert_analysis.metrics import latest_label
from alert_analysis.trends import ALERT_METRICS

PATTERNS = {
    "Noise": ("Frequent, acknowledged and fixed quickly: consistent with a noisy alert.",
              "Tune thresholds or duration; add hysteresis; dedupe or group; rate-limit; suppress during maintenance; "
              "auto-remediate; downgrade HIGH to LOW or route to a ticket instead of a page"),
    "Frequent and slow": ("Fires often and takes long to repair: the costliest combination.",
                          "Root-cause analysis and a permanent fix; automation; capacity work"),
    "High MTTA": ("Waits long for acknowledgement: suggests a gap between detection and a human.",
                  "Review paging and escalation policy, on-call coverage and time zones, notification channel and routing "
                  "to the right owner; check for alert fatigue; auto-acknowledge where safe; make severity match urgency"),
    "High MTTR": ("Takes long to repair once acknowledged: suggests complex repair.",
                  "Write or improve the runbook; enrich the alert payload (dashboards, logs, recent changes); self-healing; "
                  "check access and permissions; document dependencies; post-incident review"),
    "Mixed severity": ("Raised as both HIGH and LOW: possibly inconsistent severity assignment.",
                       "Standardize the severity definition for this alert"),
    "Rising trend": ("Count is rising over the periods.", "Check recent deploys and changes; compare with interventions"),
    "Recent jump": ("The latest value is far outside its own history.",
                    "Check recent deploys and changes; compare with interventions"),
    "New alert": ("First seen in the latest period.", "Confirm ownership and that a runbook exists"),
    "Chronic offender": ("Present and near the top in most periods.", "Escalate to problem management; stop re-tuning"),
    "Long tail": ("Many alerts fire only once or twice.", "Review whether they are needed; consolidate or remove"),
}


def weighted_after(alerts: pd.DataFrame, column: str, keys: list[str], new_value: float) -> tuple[float, float]:
    """Weighted mean of `column` before and after setting it to new_value for `keys` (only where it is higher)."""
    known = alerts.dropna(subset=[column])
    weights = known["frequency_count"]
    before = float((weights * known[column]).sum() / weights.sum())
    changed = known[column].where(~known["alert_key"].isin(keys), np.minimum(known[column], new_value))
    return before, float((weights * changed).sum() / weights.sum())


def confidence(count: float, periods: int, config: dict) -> str:
    """High, Medium or Low from the latest count and the number of trend-series periods."""
    rule = config["confidence"]
    if count >= rule["high_count"] and periods >= rule["high_periods"]:
        return "High"
    if count >= config["min_count_for_ranking"] and periods >= rule["medium_periods"]:
        return "Medium"
    return "Low"


def _volume_what_if(row: dict, total_per_30d: float, reduction: float) -> str:
    cut = row["count_per_30d"] * reduction
    return f"If it fell by {reduction:.0%}, total alerts would drop by {cut / total_per_30d:.1%} ({cut:,.0f} alerts per 30 days)."


def _time_what_if(alerts: pd.DataFrame, row: dict, column: str, cut: float, name: str) -> str:
    before, after = weighted_after(alerts, column, [row["alert_key"]], cut)
    return f"If its {name} matched the median ({cut:,.0f} min), weighted {name} would fall from {before:,.1f} to {after:,.1f} min."


def _frequency_hits(tables: dict, config: dict, total_per_30d: float) -> list[dict]:
    if "classification" not in tables:
        return []
    alerts, cls = tables["alerts"], tables["classification"]
    cuts = tables["classification_cuts"].iloc[0]
    reduction = config["what_if"]["reduction"]
    mtta_burden = set(tables["rank_mtta_burden"]["alert_key"])
    mttr_burden = set(tables["rank_mttr_burden"]["alert_key"])
    hits = []
    for r in cls.to_dict("records"):
        base = (f"{r['frequency_count']:,.0f} alerts ({r['share']:.1%} of volume), MTTA {r['mean_mtta_minutes']:,.0f} min, "
                f"MTTR {r['mean_mttr_minutes']:,.0f} min")
        if r["quadrant"] == "Frequent and fast" and r["mean_mtta_minutes"] <= cuts["mean_mtta_minutes"]:
            hits.append(_hit(r, "Noise", base + "; both times at or below the median.", _volume_what_if(r, total_per_30d, reduction)))
        if r["quadrant"] == "Frequent and slow":
            hits.append(_hit(r, "Frequent and slow", f"{base}; {r['burden_total_min'] / 60:,.0f} alert-hours in the period.",
                             _time_what_if(alerts, r, "mean_mttr_minutes", cuts["mean_mttr_minutes"], "MTTR")))
        if r["alert_key"] in mtta_burden and r["mean_mtta_minutes"] > cuts["mean_mtta_minutes"]:
            hits.append(_hit(r, "High MTTA", f"MTTA {r['mean_mtta_minutes']:,.0f} min vs a median of {cuts['mean_mtta_minutes']:,.0f}; "
                             f"{r['ack_share']:.0%} of its end-to-end time is waiting for acknowledgement.",
                             _time_what_if(alerts, r, "mean_mtta_minutes", cuts["mean_mtta_minutes"], "MTTA")))
        if r["alert_key"] in mttr_burden and r["mean_mttr_minutes"] > cuts["mean_mttr_minutes"] and r["quadrant"] != "Frequent and slow":
            hits.append(_hit(r, "High MTTR", f"MTTR {r['mean_mttr_minutes']:,.0f} min vs a median of {cuts['mean_mttr_minutes']:,.0f}.",
                             _time_what_if(alerts, r, "mean_mttr_minutes", cuts["mean_mttr_minutes"], "MTTR")))
    return hits


def _hit(row: dict, pattern: str, evidence: str, what_if: str) -> dict:
    return {"alert_key": row["alert_key"], "pattern": pattern, "evidence": evidence, "what_if": what_if}


def _severity_hits(tables: dict) -> list[dict]:
    if "severity" not in tables:
        return []
    sev = tables["severity"]
    total_high = sev["high"].sum()
    return [_hit(r, "Mixed severity", f"{r['high']:,.0f} HIGH and {r['low']:,.0f} LOW ({r['minority_share']:.0%} in the minority severity).",
                 f"Standardizing to LOW would remove {r['high']:,.0f} HIGH alerts ({r['high'] / total_high:.1%} of all HIGH).")
            for r in sev[sev["mixed_flag"]].to_dict("records")]


def _cross_period_hits(tables: dict, config: dict, latest_rates: pd.Series, total_per_30d: float) -> list[dict]:
    if "alert_trends" not in tables:
        return []
    hits = []
    trends = tables["alert_trends"]
    rising = trends[(trends["metric"] == "count_per_30d") & (trends["direction"] == "rising") & (trends["trend"] != "no clear trend")]
    for r in rising.to_dict("records"):
        evidence = (f"Alerts per 30 days rising by {r['pct_of_mean_per_30d']:.1f}% of its mean per 30 days over "
                    f"{r['n_periods']} periods (fitted change {r['fitted_change']:+,.0f}); {r['trend']}.")
        hits.append(_hit(r, "Rising trend", evidence,
                         f"Holding it at its fitted start level would avoid about {r['fitted_change']:,.0f} alerts per 30 days."))
    latest = tables["scoreboard"]["period_label"].iloc[-1]
    for r in tables["anomalies"][tables["anomalies"]["period_label"] == latest].to_dict("records"):
        unit = "alerts per 30 days" if r["metric"] == "count_per_30d" else "min"
        hits.append(_hit(r, "Recent jump", f"{ALERT_METRICS[r['metric']].capitalize()} {r['value']:,.1f} vs a median of {r['history_median']:,.1f} "
                         f"in prior periods (robust z {r['robust_z']:.1f}).",
                         f"Returning to its usual level would change it by {-r['change']:+,.1f} {unit}."))
    for r in tables["events"][tables["events"]["status"] == "New"].to_dict("records"):
        hits.append(_hit(r, "New alert", f"First seen in {r['to_period']} with {r['count_per_30d_1']:,.1f} alerts per 30 days.",
                         f"It adds {r['count_per_30d_1'] / total_per_30d:.1%} of current volume."))
    reduction = config["what_if"]["reduction"]
    for r in tables["chronic_offenders"].to_dict("records"):
        row = {"count_per_30d": latest_rates.get(r["alert_key"], 0.0)}
        hits.append(_hit(r, "Chronic offender", f"Fired in {r['presence_share']:.0%} of periods and was in the top "
                         f"{config['top_n']} in {r['top_share']:.0%} of them.", _volume_what_if(row, total_per_30d, reduction)))
    return hits


def recommendations(tables: dict, panel: pd.DataFrame, config: dict) -> pd.DataFrame:
    """One row per alert with all matched patterns merged, ranked by priority score; portfolio rows last."""
    latest = panel[panel["period_label"] == latest_label(panel)]
    rates = latest.set_index("alert_key")["count_per_30d"]
    counts = latest.set_index("alert_key")["frequency_count"]
    total = float(rates.sum())
    hits = _frequency_hits(tables, config, total) + _severity_hits(tables) + _cross_period_hits(tables, config, rates, total)
    periods = int(panel.loc[panel["in_series"], "period_label"].nunique())
    rows = _merge(pd.DataFrame(hits, columns=["alert_key", "pattern", "evidence", "what_if"]), counts, periods, config)
    if "priority" in tables:
        score = tables["priority"].set_index("alert_key")["priority_score"]
        rows["priority_score"] = rows["alert_key"].map(score)
    else:
        rows["priority_score"] = np.nan
    descriptions = latest.set_index("alert_key")["alert_description"]
    rows.insert(1, "alert_description", rows["alert_key"].map(descriptions))
    rows = rows.sort_values(["priority_score", "alert_key"], ascending=[False, True], na_position="last", kind="stable")
    rows.insert(0, "scope", "alert")
    return pd.concat([rows, _portfolio(tables, config, periods)], ignore_index=True)


def _merge(hits: pd.DataFrame, counts: pd.Series, periods: int, config: dict) -> pd.DataFrame:
    rows = []
    for key, group in hits.groupby("alert_key", sort=True):
        patterns = list(dict.fromkeys(group["pattern"]))
        rows.append({"alert_key": key, "pattern": "; ".join(patterns),
                     "reading": " ".join(PATTERNS[p][0] for p in patterns),
                     "evidence": " ".join(group["evidence"]),
                     "actions": _join_actions(patterns),
                     "what_if": " ".join(dict.fromkeys(group["what_if"])),
                     "confidence": confidence(float(counts.get(key, 0.0)), periods, config)})
    return pd.DataFrame(rows, columns=["alert_key", "pattern", "reading", "evidence", "actions", "what_if", "confidence"])


def _join_actions(patterns: list[str]) -> str:
    """Unique actions in pattern order, one sentence: only the first starts with a capital."""
    actions = list(dict.fromkeys(a for p in patterns for a in PATTERNS[p][1].split("; ")))
    return "; ".join([actions[0]] + [a[0].lower() + a[1:] for a in actions[1:]])


def _portfolio(tables: dict, config: dict, periods: int) -> pd.DataFrame:
    """Portfolio-level recommendations: the long tail."""
    if "alerts" not in tables:
        return pd.DataFrame()
    alerts = tables["alerts"]
    tail = alerts[alerts["frequency_count"] <= 2]
    if len(tail) < max(3, 0.1 * len(alerts)):
        return pd.DataFrame()
    share = tail["frequency_count"].sum() / alerts["frequency_count"].sum()
    return pd.DataFrame([{
        "scope": "portfolio", "alert_key": "(all alerts)", "alert_description": "Long tail of alerts that fire once or twice",
        "pattern": "Long tail", "reading": PATTERNS["Long tail"][0],
        "evidence": f"{len(tail)} of {len(alerts)} alerts fired at most twice, {share:.1%} of volume.",
        "actions": PATTERNS["Long tail"][1],
        "what_if": f"Removing them would cut distinct alerts by {len(tail) / len(alerts):.0%} and volume by {share:.1%}.",
        "confidence": "Medium" if periods >= config["confidence"]["medium_periods"] else "Low", "priority_score": np.nan}])


def portfolio_what_if(tables: dict, config: dict) -> pd.DataFrame:
    """The two section-10 what-ifs: top alerts by volume reduced, and top burden alerts at the median MTTR."""
    if "alerts" not in tables:
        return pd.DataFrame(columns=["scenario", "before", "after", "unit"])
    alerts, n, cut = tables["alerts"], config["what_if"]["top_alerts"], config["what_if"]["reduction"]
    total = alerts["count_per_30d"].sum()
    top_volume = alerts.nlargest(n, "count_per_30d")["count_per_30d"].sum() * cut
    top_burden = alerts.nlargest(n, "burden_total_min")["alert_key"].tolist()
    median = tables["classification_cuts"].iloc[0]["mean_mttr_minutes"]
    before, after = weighted_after(alerts, "mean_mttr_minutes", top_burden, median)
    return pd.DataFrame([
        {"scenario": f"Top {n} alerts by volume fall by {cut:.0%}", "before": total, "after": total - top_volume,
         "unit": "alerts per 30 days"},
        {"scenario": f"Top {n} alerts by burden repaired at the median MTTR ({median:,.0f} min)", "before": before,
         "after": after, "unit": "weighted MTTR, min"},
    ])
