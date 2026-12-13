"""Alert families (section 9.1): TF-IDF clustering with a keyword fallback, human overrides, roll-ups.

Clustering runs only with at least `min_alerts` distinct alerts. Tokens containing digits (instance IDs, hostnames)
are removed first so they do not drive the grouping. Families are suggestions for human review.
"""

import os
import re
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from scipy.sparse import csr_matrix, hstack
from sklearn.cluster import KMeans
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import normalize

from alert_analysis.clean import alert_key
from alert_analysis.metrics import weighted_mean
from alert_analysis.paths import project_root
from alert_analysis.schema import FAMILY_OVERRIDES_CSV
from alert_analysis.trends import min_abs_change, series_panel, trend_stats, midpoint_days

os.environ.setdefault("LOKY_MAX_CPU_COUNT", "1")  # single process (section 20.1); avoids probing CPU cores
OVERRIDES_CSV = FAMILY_OVERRIDES_CSV
ID_TOKEN = re.compile(r"\b\w*\d\w*\b")


def clean_text(descriptions: pd.Series) -> pd.Series:
    """Lowercase and drop tokens that contain digits."""
    return descriptions.str.casefold().str.replace(ID_TOKEN, " ", regex=True).str.replace(r"\s+", " ", regex=True).str.strip()


def _features(text: pd.Series) -> tuple[csr_matrix, csr_matrix, TfidfVectorizer]:
    words = TfidfVectorizer(analyzer="word", ngram_range=(1, 2), max_df=0.9, min_df=1)
    chars = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), max_df=0.9, min_df=1)
    word_matrix = words.fit_transform(text)
    return normalize(hstack([word_matrix, chars.fit_transform(text)]).tocsr()), word_matrix, words


def cluster_families(descriptions: pd.Series, k_min: int, k_max: int) -> tuple[pd.Series, int, float]:
    """KMeans on word and character TF-IDF, k chosen by silhouette. Returns (labels, k, silhouette)."""
    text = clean_text(descriptions)
    matrix, word_matrix, words = _features(text)
    best = (None, 0, -1.0)
    for k in range(k_min, min(k_max, len(text) - 1) + 1):
        labels = KMeans(n_clusters=k, n_init=10, random_state=42).fit_predict(matrix)
        score = silhouette_score(matrix, labels)
        if score > best[2] + 1e-12:
            best = (labels, k, float(score))
    labels, k, score = best
    terms = np.array(words.get_feature_names_out())
    single = np.array([" " not in t for t in terms])
    names = {}
    for cluster in range(k):
        weights = np.asarray(word_matrix[labels == cluster].mean(axis=0)).ravel() * single
        top = [i for i in np.argsort(-weights, kind="stable")[:2] if weights[i] > 0]
        names[cluster] = " / ".join(terms[top]) if top else f"family {cluster + 1}"
    return pd.Series([names[c] for c in labels], index=descriptions.index), k, score


def keyword_families(descriptions: pd.Series, families: dict[str, list[str]]) -> pd.Series:
    """First family whose keyword appears in the description; 'other' otherwise."""
    text = descriptions.str.casefold()
    out = pd.Series("other", index=descriptions.index)
    for name, words in reversed(list(families.items())):
        pattern = "|".join(re.escape(w.casefold()) for w in words)
        out = out.mask(text.str.contains(pattern, regex=True), name)
    return out


def load_keyword_families() -> dict[str, list[str]]:
    """Read config/families.yaml: family name -> list of keywords."""
    with open(project_root() / "config" / "families.yaml", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def assign_families(panel: pd.DataFrame, config: dict, input_dir: Path) -> tuple[pd.DataFrame, str]:
    """One row per alert with its family and the method used; overrides from the input folder win."""
    alerts = panel.drop_duplicates("alert_key", keep="last")[["alert_key", "alert_description"]].reset_index(drop=True)
    rule = config["ml"]["families"]
    if len(alerts) >= rule["min_alerts"]:
        alerts["family"], k, score = cluster_families(alerts["alert_description"], rule["k_min"], rule["k_max"])
        method = f"TF-IDF clustering (KMeans, k = {k} by silhouette {score:.2f})"
    else:
        alerts["family"] = keyword_families(alerts["alert_description"], load_keyword_families())
        method = f"keyword families from config/families.yaml (fewer than {rule['min_alerts']} distinct alerts)"
    alerts["method"] = "clustering" if "TF-IDF" in method else "keywords"
    overrides = input_dir / OVERRIDES_CSV
    if overrides.is_file():
        table = pd.read_csv(overrides, dtype=str)
        mapping = dict(zip(alert_key(table["alert_description"]), table["family"]))
        hit = alerts["alert_key"].isin(mapping)
        alerts.loc[hit, "family"] = alerts.loc[hit, "alert_key"].map(mapping)
        alerts.loc[hit, "method"] = "override"
    return alerts.sort_values(["family", "alert_key"], kind="stable").reset_index(drop=True), method


def family_rollup(panel: pd.DataFrame, families: pd.DataFrame, config: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Per family and trend-series period: alerts per 30 days, share, weighted MTTA/MTTR; plus a trend per family."""
    df = series_panel(panel).merge(families[["alert_key", "family"]], on="alert_key")
    rows = []
    for (label, family), g in df.groupby(["period_label", "family"], sort=False):
        rows.append({"period_label": label, "family": family, "period_start": g["period_start"].iloc[0],
                     "period_end": g["period_end"].iloc[0], "alerts": int((g["frequency_count"] > 0).sum()),
                     "count_per_30d": g["count_per_30d"].sum(),
                     "weighted_mtta_minutes": weighted_mean(g["mean_mtta_minutes"], g["frequency_count"]),
                     "weighted_mttr_minutes": weighted_mean(g["mean_mttr_minutes"], g["frequency_count"])})
    by_period = pd.DataFrame(rows)
    by_period["share"] = by_period["count_per_30d"] / by_period.groupby("period_label")["count_per_30d"].transform("sum")
    trends = []
    for family, g in by_period.sort_values("period_start", kind="stable").groupby("family", sort=True):
        x = midpoint_days(g["period_start"], g["period_end"])
        stats = trend_stats(x, g["count_per_30d"].to_numpy(dtype="float64"), config, min_abs_change("count_per_30d", config))
        latest = g.iloc[-1]
        trends.append({"family": family, "alerts": latest["alerts"], "count_per_30d": latest["count_per_30d"],
                       "share": latest["share"], "weighted_mtta_minutes": latest["weighted_mtta_minutes"],
                       "weighted_mttr_minutes": latest["weighted_mttr_minutes"], **stats})
    summary = pd.DataFrame(trends).sort_values(["count_per_30d", "family"], ascending=[False, True], kind="stable")
    return by_period, summary.reset_index(drop=True)
