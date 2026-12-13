"""The README documents every config key (section 19.6)."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_readme_documents_every_config_key() -> None:
    keys = yaml.safe_load((ROOT / "config" / "config.yaml").read_text(encoding="utf-8"))
    documented = set(re.findall(r"^\| `(\w+)` \|", (ROOT / "README.md").read_text(encoding="utf-8"), re.M))
    assert sorted(set(keys) - documented) == []
