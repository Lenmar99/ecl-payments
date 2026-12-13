from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api.main


def test_health_needs_no_user(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api.main, "DB_PATH", tmp_path / "missing.duckdb")
    client = TestClient(api.main.app)
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.json()["seeded"] is False


def test_every_other_endpoint_needs_a_user(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api.main, "DB_PATH", tmp_path / "missing.duckdb")
    client = TestClient(api.main.app)
    assert client.get("/api/inventory").status_code == 401
    assert client.get("/portfolio/summary").status_code == 401


def test_dev_proxy_covers_every_api_path() -> None:
    """The Vite dev server proxies API paths; a missing one serves index.html instead of JSON."""
    import re

    config = (Path(__file__).resolve().parent.parent / "web" / "vite.config.ts").read_text()
    block = config[config.index("export const apiPaths") : config.index("];")]
    proxied = set(re.findall(r'"(/[a-z]+)"', block))
    api_paths = {
        "/" + r.path.split("/")[1] for r in api.main.app.routes if hasattr(r, "methods")
    } - {"/openapi.json", "/redoc"}
    assert api_paths <= proxied, sorted(api_paths - proxied)
