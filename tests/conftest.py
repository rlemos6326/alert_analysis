"""Shared fixtures: synthetic datasets, a synthetic-prefix config, socket restore."""

import socket
from pathlib import Path

import pandas as pd
import pytest
import yaml

from alert_analysis.config import load_config
from alert_analysis.pipeline import Context, stage_checks, stage_ingest, stage_panel
from alert_analysis.synthetic import PREFIX, VARIANT_CONFIG, write_dataset


@pytest.fixture(autouse=True)
def restore_socket(monkeypatch: pytest.MonkeyPatch) -> None:
    """net_guard.install() patches socket globally; undo it after each test."""
    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, getattr(socket.socket, name))
    monkeypatch.setattr(socket, "create_connection", socket.create_connection)
    monkeypatch.setattr(socket, "getaddrinfo", socket.getaddrinfo)


def synthetic_config(variant: str = "base", **overrides: object) -> dict:
    """Project config with the synthetic file prefix and any variant overrides."""
    config = load_config()
    config["file_prefix"] = PREFIX
    config.update(VARIANT_CONFIG.get(variant, {}))
    config.update(overrides)
    return config


def load(folder: Path, config: dict) -> Context:
    """Run ingest, panel and checks in-process; return the context."""
    ctx = Context([folder], folder.parent / "out", config)
    for stage in (stage_ingest, stage_panel, stage_checks):
        stage(ctx)
    return ctx


@pytest.fixture(scope="session")
def base_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return write_dataset(tmp_path_factory.mktemp("base") / "data")


@pytest.fixture(scope="session")
def base_ctx(base_dir: Path) -> Context:
    return load(base_dir, synthetic_config())


@pytest.fixture
def config_file(tmp_path: Path):
    """Write a config YAML with the synthetic prefix and return a factory taking overrides."""
    def make(**overrides: object) -> Path:
        path = tmp_path / "config.yaml"
        path.write_text(yaml.safe_dump(synthetic_config(**overrides)), encoding="utf-8")
        return path
    return make


def periods_of(panel: pd.DataFrame) -> list[str]:
    return panel["period_label"].drop_duplicates().tolist()
