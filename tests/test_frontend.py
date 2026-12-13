"""Front end (section 21): pinned dependencies, no off-machine references in the source or the build, served by the local app."""

import json
import re
from pathlib import Path

import pytest
from conftest import synthetic_config
from fastapi.testclient import TestClient

from alert_analysis.serve import FRONTEND_DIST, build_platform

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
REMOTE = re.compile(r"""(?:src|href)\s*=\s*["'](?:https?:)?//|@import|url\(\s*["']?(?:https?:)?//""", re.I)
# XML namespace identifiers and React's error-page text are strings in the bundle; nothing fetches them.
ALLOWED_URLS = ("http://www.w3.org/", "https://react.dev/errors/")
URL = re.compile(r"https?://[^\s\"'`)<>]+")
built = pytest.mark.skipif(not (FRONTEND_DIST / "index.html").is_file(), reason="front end not built (cd frontend && npm install && npm run build)")


def test_dependencies_are_pinned_exactly() -> None:
    package = json.loads((FRONTEND / "package.json").read_text(encoding="utf-8"))
    for section in ("dependencies", "devDependencies"):
        for name, version in package[section].items():
            assert re.fullmatch(r"\d+\.\d+\.\d+", version), f"{name}: {version}"


def test_source_loads_nothing_from_another_host() -> None:
    for path in [FRONTEND / "index.html", *sorted((FRONTEND / "src").rglob("*"))]:
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            assert not REMOTE.search(text), path.name
            assert not URL.search(text), f"{path.name}: URL string"


@built
def test_build_references_nothing_off_machine() -> None:
    for path in sorted(FRONTEND_DIST.rglob("*")):
        if not path.is_file():
            continue
        assert path.suffix in {".html", ".js", ".css"}, f"unexpected build file {path.name}"
        text = path.read_text(encoding="utf-8")
        assert not REMOTE.search(text), path.name
        for url in URL.findall(text):
            assert url.startswith(ALLOWED_URLS), f"{path.name}: {url}"


@built
def test_local_app_serves_the_built_ui(tmp_path: Path) -> None:
    watch = tmp_path / "in"
    watch.mkdir()
    app, store, _ = build_platform(watch, tmp_path / "store", synthetic_config(), background=False)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        page = client.get("/")
        assert page.status_code == 200 and '<div id="root">' in page.text
        assert "default-src 'self'" in page.headers["content-security-policy"]
        asset = re.search(r'src="(/assets/[^"]+\.js)"', page.text).group(1)
        assert client.get(asset).status_code == 200
        assert client.get("/api/health").json() == {"ok": True}
        assert client.get("/", headers={"host": "evil.example"}).status_code == 403
    store.close()
