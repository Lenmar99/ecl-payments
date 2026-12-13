from collections.abc import Iterator
from pathlib import Path

import pytest

from db.seed import build
from db.store import Connection


@pytest.fixture(scope="session")
def seeded_db(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Connection]:
    """A full-scale synthetic database built from the seed config (about 15 s)."""
    path: Path = tmp_path_factory.mktemp("db") / "ecl.duckdb"
    con, _ = build(path)
    yield con
    con.close()
