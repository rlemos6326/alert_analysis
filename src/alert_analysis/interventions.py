"""Interventions (section 8.6): read interventions.csv from the input folder and compare before with after.

Before = trend-series periods that end before the date; after = periods that start on or after it. A period that
contains the date is left out of both. Results are indicative: alerts chosen for being the worst tend to improve
anyway (regression to the mean).
"""

from pathlib import Path

import numpy as np
import pandas as pd

from alert_analysis.clean import alert_key, apply_aliases
from alert_analysis.errors import ToolError
from alert_analysis.metrics import weighted_mean
from alert_analysis.quality import DataQuality
from alert_analysis.schema import INTERVENTIONS_CSV
from alert_analysis.trends import series_panel

COLUMNS = ["date", "alert_description", "action", "owner"]
ALL = "all"


def read_interventions(folder: Path, aliases: pd.DataFrame, panel: pd.DataFrame, dq: DataQuality) -> pd.DataFrame:
    """Rows with a parsed date and the alert_key they apply to ('all' for the whole portfolio)."""
    path = folder / INTERVENTIONS_CSV
    if not path.is_file():
        return pd.DataFrame(columns=[*COLUMNS, "alert_key"])
    table = pd.read_csv(path, dtype=str, keep_default_na=False)
    missing = [c for c in COLUMNS if c not in table.columns]
    if missing:
        raise ToolError(f"{INTERVENTIONS_CSV} columns {COLUMNS}", f"missing columns {missing}",
                        f"fix the header row of {INTERVENTIONS_CSV} in the input folder")
    table["date"] = pd.to_datetime(table["date"], errors="coerce")
    bad_dates = table["date"].isna()
    if bad_dates.any():
        dq.add("interventions", f"{INTERVENTIONS_CSV}: rows {(table.index[bad_dates] + 2).tolist()} have no readable date "
               "(use YYYY-MM-DD); ignored")
    table = table[~bad_dates].copy()
    keys = apply_aliases(alert_key(table["alert_description"]), aliases)
    table["alert_key"] = keys.where(keys != ALL, ALL)
    unknown = (table["alert_key"] != ALL) & ~table["alert_key"].isin(panel["alert_key"])
    if unknown.any():
        dq.add("interventions", f"{INTERVENTIONS_CSV}: rows {(table.index[unknown] + 2).tolist()} name an alert not found in "
               "the data; check the spelling or aliases.csv", alerts=table.loc[unknown, "alert_key"].tolist())
    return table[~unknown].sort_values(["date", "alert_key"], kind="stable").reset_index(drop=True)


def _side(df: pd.DataFrame) -> dict[str, float]:
    """Alerts per 30 days (period-length weighted) and count-weighted MTTA/MTTR over a set of rows."""
    periods = df.groupby("period_label").agg(count=("frequency_count", "sum"), days=("days", "first"))
    days = periods["days"].sum()
    return {"periods": len(periods), "per_30d": float(periods["count"].sum() * 30 / days) if days else np.nan,
            "mtta": weighted_mean(df["mean_mtta_minutes"], df["frequency_count"]),
            "mttr": weighted_mean(df["mean_mttr_minutes"], df["frequency_count"])}


def before_after(panel: pd.DataFrame, interventions: pd.DataFrame) -> pd.DataFrame:
    """One row per intervention with before and after values and their changes."""
    df = series_panel(panel)
    rows = []
    for item in interventions.to_dict("records"):
        scope = df if item["alert_key"] == ALL else df[df["alert_key"] == item["alert_key"]]
        before = _side(scope[scope["period_end"] < item["date"]])
        after = _side(scope[scope["period_start"] >= item["date"]])
        row = {"date": item["date"], "alert_key": item["alert_key"], "action": item["action"], "owner": item["owner"],
               "periods_before": before["periods"], "periods_after": after["periods"]}
        for name in ("per_30d", "mtta", "mttr"):
            row[f"{name}_before"], row[f"{name}_after"] = before[name], after[name]
            row[f"{name}_change"] = after[name] - before[name]
        rows.append(row)
    return pd.DataFrame(rows)
