"""Alert identity: keys, human-approved aliases, duplicate rows (section 4.1, 4.4)."""

import fnmatch
from pathlib import Path

import numpy as np
import pandas as pd

from alert_analysis.errors import ToolError
from alert_analysis.schema import ALIASES_CSV, TIME_COLUMNS

ALIAS_COLUMNS = ["raw_pattern", "canonical_name"]


def alert_key(descriptions: pd.Series) -> pd.Series:
    """Strip, casefold and collapse whitespace."""
    return descriptions.astype("string").str.strip().str.casefold().str.replace(r"\s+", " ", regex=True)


def read_aliases(folder: Path) -> pd.DataFrame:
    """Read the optional aliases.csv (raw_pattern, canonical_name) from the input folder."""
    path = folder / ALIASES_CSV
    if not path.is_file():
        return pd.DataFrame(columns=ALIAS_COLUMNS)
    table = pd.read_csv(path, dtype=str, keep_default_na=False)
    missing = [c for c in ALIAS_COLUMNS if c not in table.columns]
    if missing:
        raise ToolError(f"{ALIASES_CSV} columns {ALIAS_COLUMNS}", f"missing columns {missing}",
                        f"fix the header row of {ALIASES_CSV} in the input folder")
    return table


def apply_aliases(keys: pd.Series, aliases: pd.DataFrame) -> pd.Series:
    """Map keys matching a raw_pattern (exact or shell-style wildcard, after key normalization) to the canonical key."""
    out = keys.copy()
    patterns = alert_key(aliases["raw_pattern"])
    targets = alert_key(aliases["canonical_name"])
    for pattern, target in zip(patterns, targets):
        out = out.mask(keys.str.fullmatch(fnmatch.translate(pattern)), target)
    return out


def combine_duplicates(rows: pd.DataFrame, count_col: str) -> pd.DataFrame:
    """One row per (period_label, alert_key): counts summed, mean times weighted by count."""
    rows = rows.copy()
    times = [c for c in TIME_COLUMNS if c in rows]
    for c in times:
        valid = rows[c].notna()
        rows[f"_w_{c}"] = (rows[count_col] * rows[c]).where(valid)
        rows[f"_n_{c}"] = rows[count_col].where(valid)
    sums = [c for c in rows.columns if c not in ("period_label", "alert_key", "alert_description", "row", *times)]
    grouped = rows.groupby(["period_label", "alert_key"], sort=True)[sums].sum(min_count=1).reset_index()
    for c in times:
        grouped[c] = grouped[f"_w_{c}"] / grouped[f"_n_{c}"].replace(0, np.nan)
    return grouped.drop(columns=[c for c in grouped if c.startswith("_")])
