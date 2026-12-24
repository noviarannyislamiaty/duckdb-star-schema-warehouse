import csv
import shutil

import pytest

from warehouse.engine import Warehouse


def _csv_rows(path):
    with open(path, newline="") as fh:
        return sum(1 for _ in csv.DictReader(fh))


def test_ingest_row_counts_match_csv(wh_b2, raw_dir):
    for table in ["customers", "orders", "order_lines", "returns"]:
        expected = sum(_csv_rows(raw_dir / f"batch_00{b}" / f"{table}.csv") for b in (1, 2))
        assert wh_b2.count(f"raw.{table}") == expected


def test_ingest_tags_batch_id(wh_b2):
    rows = dict(wh_b2.con.execute("SELECT _batch_id, count(*) FROM raw.orders GROUP BY 1").fetchall())
    assert set(rows) == {1, 2}


def test_reingest_is_noop(tmp_path, raw_dir):
    with Warehouse(tmp_path / "w.duckdb") as wh:
        first = wh.ingest(raw_dir, 1)
        assert first[1]["orders"] > 0
        assert wh.ingest(raw_dir, 1) == {}
        assert wh.watermark() == 1


def test_changed_file_for_ingested_batch_is_rejected(tmp_path, raw_dir):
    copy = tmp_path / "raw"
    shutil.copytree(raw_dir, copy)
    with Warehouse(tmp_path / "w.duckdb") as wh:
        wh.ingest(copy, 1)
        with open(copy / "batch_001" / "stores.csv", "a") as fh:
            fh.write("S99,Tampered,x,y,retail,2020-01-01\n")
        with pytest.raises(ValueError, match="changed"):
            wh.ingest(copy, 1)


@pytest.mark.parametrize("model,key", [
    ("stg_orders", "order_id"), ("stg_order_lines", "order_line_id"), ("stg_products", "product_id"),
    ("stg_returns", "return_id"), ("stg_stores", "store_id")])
def test_staging_deduplicates_to_one_row_per_key(wh_b2, model, key):
    total = wh_b2.count(f"staging.{model}")
    distinct = wh_b2.scalar(f"SELECT count(DISTINCT {key}) FROM staging.{model}")
    assert total == distinct
    raw_table = model.replace("stg_", "")
    assert wh_b2.count(f"raw.{raw_table}") > total or model == "stg_stores"


def test_staging_parses_all_timestamps_and_money(wh_b2):
    assert wh_b2.scalar("SELECT count(*) FROM staging.stg_orders WHERE order_ts IS NULL") == 0
    assert wh_b2.scalar("SELECT count(*) FROM staging.stg_order_lines WHERE unit_price IS NULL") == 0
    assert wh_b2.scalar("SELECT count(*) FROM staging.stg_customers WHERE updated_at IS NULL") == 0


def test_staging_normalises_codes(wh_b2):
    assert {r[0] for r in wh_b2.con.execute("SELECT DISTINCT country_code FROM staging.stg_customers").fetchall()} \
        == {"US", "CA", "GB"}
    statuses = {r[0] for r in wh_b2.con.execute("SELECT DISTINCT order_status FROM staging.stg_orders").fetchall()}
    assert statuses <= {"placed", "shipped", "delivered", "cancelled"}
    assert wh_b2.scalar("SELECT count(*) FROM staging.stg_customers WHERE email <> lower(trim(email))") == 0


def test_resent_unchanged_customers_keep_first_batch(wh_b2):
    # 50 records re-sent in batch 2 are byte-identical to batch-1 records: they must
    # not be attributed to batch 2 (otherwise they would trigger needless reprocessing)
    resent = wh_b2.scalar("""
        SELECT count(*) FROM staging.stg_customers s
        WHERE s._batch_id = 1 AND EXISTS (
            SELECT 1 FROM raw.customers r WHERE r._batch_id = 2 AND trim(r.customer_id) = s.customer_id
              AND parse_ts(r.updated_at) = s.updated_at)""")
    assert resent >= 40


def test_status_update_from_batch2_wins(wh_b2):
    n = wh_b2.scalar("""
        SELECT count(*) FROM staging.stg_orders o
        WHERE o._batch_id = 2 AND o.order_id IN (SELECT trim(order_id) FROM raw.orders WHERE _batch_id = 1)""")
    assert n > 100
