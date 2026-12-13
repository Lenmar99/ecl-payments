"""Static demo snapshot (`make demo`): save the API's read-only answers as JSON files.

The web app built with VITE_DEMO=1 reads these files instead of calling the API, so the
latest closing run can be browsed without a server or database (e.g. on Vercel). Only the
latest closing run is included, as seen by a viewer; anything that writes is left out.

Files go to web/public/demo/: index.json maps each request key to a file name. A key is the
path with its query parameters sorted (web/src/api.ts builds the same key)."""

from __future__ import annotations

import argparse
import json
import shutil
from collections import deque
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit

from fastapi.testclient import TestClient

from api.main import app

OUT = Path(__file__).resolve().parent.parent / "web" / "public" / "demo"
USER = "viewer"
STAGES = {"capital", "issuing_negative_balances", "undrawn_capital_offers"}
# Screens' entry requests (web/src/pages); links found in the answers are followed from here.
START = [
    "/runs?limit=50",
    "/users",
    "/portfolio/summary",
    "/overlays",
    "/docs/model",
    "/replay",
    "/merchants?limit=50",
    "/merchants?limit=10",
    "/monitoring",
    "/stress",
    "/capital/staging",
    "/receivables/matrix",
    "/counterparties",
    "/parameters/requests",
    "/audit?limit=200",
    "/bases/comparison",
    "/portfolio/summary?basis=us_gaap",
]
US_GAAP_SUMMARY = "/portfolio/summary?basis=us_gaap"


def key(path: str) -> str:
    """Path with sorted, non-empty query parameters (mirrors demoKey in web/src/api.ts)."""
    u = urlsplit(path)
    q = sorted((k, v) for k, v in parse_qsl(u.query) if v != "")
    return f"{u.path}?{urlencode(q)}" if q else u.path


def _walk(value: Any) -> list[tuple[str, Any]]:
    """Every (field, value) pair anywhere in a JSON answer."""
    if isinstance(value, dict):
        out = list(value.items())
        for v in value.values():
            out += _walk(v)
        return out
    if isinstance(value, list):
        return [p for v in value for p in _walk(v)]
    return []


def links(path: str, body: Any) -> list[str]:
    """Requests a screen can make from this answer: drill-downs, merchants, lineage."""
    found: list[str] = []
    for field, v in _walk(body):
        if v is None:
            continue
        if field == "merchant_id":
            found.append(f"/merchants/{v}")
        elif field == "run_id" and isinstance(v, str):
            found.append(f"/runs/{v}/lineage")
        elif field == "replay_id" and isinstance(v, str):
            found.append(f"/replay?replay_id={v}")
        elif field == "parameter_version" and isinstance(v, str):
            found.append(f"/scenarios?parameter_version={v}")
        elif field == "exposure_class" and isinstance(v, str) and path == "/portfolio/summary":
            found.append(f"/portfolio/ecl?exposure_class={v}&limit=200")
            found.append(f"/reports/movement?exposure_class={v}")
            if v in STAGES:
                found += [
                    f"/portfolio/ecl?exposure_class={v}&limit=200&stage={s}" for s in (1, 2, 3)
                ]
        elif field == "exposure_class" and isinstance(v, str) and path == US_GAAP_SUMMARY:
            # US GAAP drill-downs: no stages, only credit-impaired (3) can be picked out
            found.append(f"/portfolio/ecl?exposure_class={v}&limit=200&basis=us_gaap")
            if v in STAGES:
                found.append(f"/portfolio/ecl?exposure_class={v}&limit=200&stage=3&basis=us_gaap")
    if path == "/merchants?limit=10":  # Stress lab: single-name failure of the ten largest
        found += [f"/stress/single-name/{r['merchant_id']}" for r in body.get("top", [])]
    return found


def export(out: Path = OUT) -> dict[str, str]:
    client = TestClient(app, headers={"X-User": USER})
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    index: dict[str, str] = {}
    queue = deque(START)
    while queue:
        path = queue.popleft()
        k = key(path)
        if k in index:
            continue
        r = client.get(path)
        if r.status_code != 200:
            print(f"skip {path}: {r.status_code} {r.text[:120]}")
            index[k] = ""
            continue
        body = r.json()
        name = f"{len(index):05d}.json"
        (out / name).write_text(json.dumps(body, separators=(",", ":")))
        index[k] = name
        queue.extend(links(path, body))
    index = {k: v for k, v in index.items() if v}
    (out / "index.json").write_text(json.dumps(index, separators=(",", ":"), sort_keys=True))
    size = sum(f.stat().st_size for f in out.iterdir())
    print(f"{len(index)} answers, {size / 1e6:.1f} MB in {out}")
    return index


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--out", type=Path, default=OUT)
    export(p.parse_args().out)


if __name__ == "__main__":
    main()
