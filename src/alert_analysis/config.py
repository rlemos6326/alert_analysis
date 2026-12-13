"""Load thresholds and layout overrides from config/config.yaml."""

from pathlib import Path
from typing import Any

import yaml

from alert_analysis.paths import project_root


def default_config_path() -> Path:
    """Return the project's config/config.yaml."""
    return project_root() / "config" / "config.yaml"


def load_config(path: Path | None = None) -> dict[str, Any]:
    """Read the YAML config file into a dict."""
    with open(path or default_config_path(), encoding="utf-8") as fh:
        return yaml.safe_load(fh)
