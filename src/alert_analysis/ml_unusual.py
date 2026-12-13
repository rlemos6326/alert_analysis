"""Unusual combinations (section 8.5, multivariate): IsolationForest on standardized alert-period features.

Runs only with at least `min_rows` alert-period rows, fixed random_state and n_jobs=1. The univariate anomalies are
the non-ML fallback. Each flag is explained by the features furthest from typical (largest standardized values).
"""

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler

from alert_analysis.trends import series_panel

FEATURES = {"log_count": "alerts per 30 days (log)", "mean_mtta_minutes": "MTTA", "mean_mttr_minutes": "MTTR",
            "high_share": "HIGH share"}


def feature_rows(panel: pd.DataFrame) -> pd.DataFrame:
    """Alert-period rows of the trend series where the alert fired and every feature is known."""
    df = series_panel(panel)
    df = df[df["frequency_count"] > 0].copy()
    df["log_count"] = np.log1p(df["count_per_30d"])
    return df.dropna(subset=list(FEATURES)).reset_index(drop=True)


def _explain(z: np.ndarray) -> str:
    order = np.argsort(-np.abs(z), kind="stable")[:2]
    names = list(FEATURES.values())
    return "; ".join(f"{names[i]} {'high' if z[i] > 0 else 'low'} ({z[i]:+.1f} sd)" for i in order)


def unusual_combinations(panel: pd.DataFrame, config: dict) -> tuple[pd.DataFrame, str]:
    """Flagged alert-periods with an explanation, most unusual first; plus a note on whether it ran."""
    rule = config["isolation_forest"]
    rows = feature_rows(panel)
    columns = ["alert_key", "alert_description", "period_label", "count_per_30d", "mean_mtta_minutes",
               "mean_mttr_minutes", "high_share", "anomaly_score", "explanation"]
    if len(rows) < rule["min_rows"]:
        return pd.DataFrame(columns=columns), (f"Unusual combinations not run: {len(rows)} alert-period rows, "
                                               f"at least {rule['min_rows']} needed.")
    z = StandardScaler().fit_transform(rows[list(FEATURES)].to_numpy(dtype="float64"))
    model = IsolationForest(contamination=rule["contamination"], random_state=42, n_jobs=1).fit(z)
    rows["anomaly_score"] = -model.score_samples(z)
    flagged = model.predict(z) == -1
    rows["explanation"] = [_explain(v) for v in z]
    out = rows.loc[flagged, columns].sort_values(["anomaly_score", "alert_key"], ascending=[False, True], kind="stable")
    note = (f"IsolationForest over {len(rows)} alert-period rows (contamination {rule['contamination']}): "
            f"{int(flagged.sum())} unusual combinations of volume, MTTA, MTTR and HIGH share.")
    return out.reset_index(drop=True), note
