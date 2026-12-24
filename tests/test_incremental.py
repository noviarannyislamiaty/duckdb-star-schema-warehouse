"""Incremental loads: only new/changed rows processed, idempotent, equal to full refresh."""
import pytest

KEYS = {"dim_customer": "customer_sk", "dim_product": "product_id",
        "fact_sales": "order_line_id", "fact_returns": "return_id"}


def test_incremental_processes_fewer_rows_than_table(wh_b2):
    r = wh_b2.b2_results
    for m in KEYS:
        assert r[m].mode == "incremental"
        assert 0 < r[m].rows_processed < r[m].rows_total


def test_incremental_row_accounting(wh_b1, wh_b2):
    # total after batch 2 = total after batch 1 + inserted - replaced
    for m in KEYS:
        if m == "dim_customer":
            continue
        r = wh_b2.b2_results[m]
        assert r.rows_total == wh_b1.count(f"marts.{m}") + r.rows_processed - r.rows_deleted, m
    assert wh_b2.b2_results["fact_sales"].rows_deleted > 0  # status updates + healed rows


@pytest.mark.parametrize("model,stg,key", [("fact_sales", "stg_order_lines", "order_line_id"),
                                           ("fact_returns", "stg_returns", "return_id")])
def test_fact_row_counts_match_staging(wh_b2, model, stg, key):
    assert wh_b2.count(f"marts.{model}") == wh_b2.count(f"staging.{stg}")


def test_dim_row_counts(wh_b2):
    assert wh_b2.count("marts.dim_product") == wh_b2.count("staging.stg_products")
    assert wh_b2.count("marts.dim_customer") == wh_b2.count("staging.int_customer_versions") + 1
    assert wh_b2.count("marts.dim_store") == 6
    assert wh_b2.count("marts.dim_date") == 1095


def test_pending_returns_resolved_after_batch2(wh_b1, wh_b2):
    assert wh_b1.count("marts.audit_returns_pending") > 0
    assert wh_b2.count("marts.audit_returns_pending") == 0


def test_status_updates_applied(wh_b1, wh_b2):
    q = "SELECT count(*) FROM marts.fact_sales WHERE order_status IN ('placed','shipped') AND _batch_id = 1"
    assert wh_b1.scalar(q) > 0
    assert wh_b2.scalar("""SELECT count(*) FROM marts.fact_sales WHERE order_status IN ('placed','shipped')
                           AND order_ts < TIMESTAMP '2026-09-15'""") == 0


def test_incremental_equals_full_refresh(wh_b2, wh_full):
    for t, k in KEYS.items():
        assert wh_b2.table_fingerprint(f"marts.{t}", k, ("_batch_id",)) == \
               wh_full.table_fingerprint(f"marts.{t}", k, ("_batch_id",)), t


def test_rerun_is_idempotent(tmp_path, raw_dir):
    from warehouse.engine import Warehouse
    with Warehouse(tmp_path / "w.duckdb") as wh:
        wh.ingest(raw_dir)
        wh.build()
        before = {t: wh.table_fingerprint(f"marts.{t}", k) for t, k in KEYS.items()}
        assert wh.ingest(raw_dir) == {}
        results = wh.build()
        assert all(r.rows_processed == 0 for r in results if r.materialized == "incremental")
        assert before == {t: wh.table_fingerprint(f"marts.{t}", k) for t, k in KEYS.items()}


def test_watermark_and_run_log(wh_b2):
    assert wh_b2.watermark() == 2
    assert wh_b2.scalar("SELECT max(last_batch_id) FROM meta.model_state") == 2
    assert wh_b2.scalar("SELECT count(DISTINCT run_id) FROM meta.run_log") == 2


def test_select_builds_only_chosen_models(tmp_path, raw_dir):
    from warehouse.engine import Warehouse
    with Warehouse(tmp_path / "w.duckdb") as wh:
        wh.ingest(raw_dir, 1)
        built = [r.model for r in wh.build(select="+dim_product")]
        assert built == ["stg_products", "dim_product"]
        assert not wh.exists("marts", "fact_sales")


def test_failed_model_rolls_back(tmp_path, raw_dir):
    from warehouse.engine import Warehouse
    with Warehouse(tmp_path / "w.duckdb") as wh:
        wh.ingest(raw_dir, 1)
        wh.build()
        before = wh.count("marts.fact_sales")
        wh.models["fact_sales"].sql = "-- config: materialized=table unique_key=x\nselect * from no_such_table"
        with pytest.raises(Exception):
            wh.build(select="fact_sales")
        assert wh.count("marts.fact_sales") == before
