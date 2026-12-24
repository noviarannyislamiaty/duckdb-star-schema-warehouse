import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from warehouse.engine import Warehouse  # noqa: E402

RAW = ROOT / "data" / "raw"


@pytest.fixture(scope="session")
def raw_dir(tmp_path_factory):
    """Copy of the shipped sample data so tests never mutate it."""
    d = tmp_path_factory.mktemp("raw")
    shutil.copytree(RAW, d, dirs_exist_ok=True)
    return d


@pytest.fixture(scope="session")
def wh_b1(tmp_path_factory, raw_dir):
    wh = Warehouse(tmp_path_factory.mktemp("b1") / "b1.duckdb")
    wh.ingest(raw_dir, 1)
    wh.build()
    yield wh
    wh.close()


@pytest.fixture(scope="session")
def wh_b2(tmp_path_factory, raw_dir):
    """Batch 1 build, then batch 2 incremental build. Also captures the
    batch-1 state and the batch-2 build results."""
    wh = Warehouse(tmp_path_factory.mktemp("b2") / "b2.duckdb")
    wh.ingest(raw_dir, 1)
    wh.build()
    wh.b1_customer_dim = wh.con.execute(
        "SELECT customer_sk, customer_id, valid_from, valid_to FROM marts.dim_customer").fetchall()
    wh.ingest(raw_dir, 2)
    wh.b2_results = {r.model: r for r in wh.build()}
    yield wh
    wh.close()


@pytest.fixture(scope="session")
def wh_full(tmp_path_factory, raw_dir):
    """Both batches ingested up-front, single full build."""
    wh = Warehouse(tmp_path_factory.mktemp("full") / "full.duckdb")
    wh.ingest(raw_dir)
    wh.build(full_refresh=True)
    yield wh
    wh.close()
