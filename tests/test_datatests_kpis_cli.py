import json

import duckdb
import pytest

from warehouse import docs, kpis
from warehouse.cli import main
from warehouse.datatests import _compile_column_test, _compile_model_test, compile_tests, run_tests, summarize
from warehouse.project import Model


# ---------------------------------------------------------------- data tests
def test_all_data_tests_pass_after_batch2(wh_b2):
    s = summarize(run_tests(wh_b2))
    assert s["FAIL"] == 0 and s["WARN"] == 0 and s["TOTAL"] >= 50


def test_unknown_member_warns_after_batch1(wh_b1):
    res = run_tests(wh_b1)
    assert summarize(res)["FAIL"] == 0
    warns = [r for r in res if r.status == "WARN"]
    assert len(warns) == 1 and "customer_sk" in warns[0].name


def test_every_test_type_is_compiled(wh_b2):
    kinds = {t.name.split("_")[0] for t in compile_tests(wh_b2)}
    assert {"unique", "not", "relationships", "accepted", "expression", "scd2"} <= kinds


@pytest.fixture()
def toy():
    con = duckdb.connect()
    con.execute("CREATE TABLE p AS SELECT * FROM (VALUES (1), (2)) t(id)")
    con.execute("CREATE TABLE c AS SELECT * FROM (VALUES (1, 'a'), (1, 'b'), (3, NULL)) t(pid, v)")
    con.execute("""CREATE TABLE d AS SELECT * FROM (VALUES
        ('k1', TIMESTAMP '2026-01-01', TIMESTAMP '2026-03-01', false),
        ('k1', TIMESTAMP '2026-02-01', TIMESTAMP '9999-12-31', true),
        ('k2', TIMESTAMP '2026-01-01', TIMESTAMP '9999-12-31', true),
        ('k2', TIMESTAMP '2026-01-05', TIMESTAMP '9999-12-31', true)) t(k, vf, vt, cur)""")
    models = {"p": Model("p", "main", None, ""), "c": Model("c", "main", None, "")}
    return con, models


def _fail(con, t):
    return con.execute(f"SELECT count(*) FROM ({t.sql})").fetchone()[0]


def test_unique_detects_duplicates(toy):
    con, models = toy
    assert _fail(con, _compile_column_test("c", "c", "pid", "unique", models)) == 1


def test_not_null_detects_nulls(toy):
    con, models = toy
    assert _fail(con, _compile_column_test("c", "c", "v", "not_null", models)) == 1


def test_relationships_detects_orphans(toy):
    con, models = toy
    t = _compile_column_test("c", "c", "pid", {"relationships": {"to": "p", "field": "id"}}, models)
    assert _fail(con, t) == 1


def test_accepted_values_detects_unexpected(toy):
    con, models = toy
    assert _fail(con, _compile_column_test("c", "c", "v", {"accepted_values": ["a"]}, models)) == 1


def test_scd2_tests_detect_overlap_and_double_current(toy):
    con, models = toy
    overlap = _compile_model_test("d", "d", {"scd2_no_overlap_or_gap": {"key": "k", "from": "vf", "to": "vt"}}, models)
    current = _compile_model_test("d", "d", {"scd2_one_current": {"key": "k", "current": "cur"}}, models)
    assert _fail(con, overlap) == 2
    assert _fail(con, current) == 1


def test_severity_warn_does_not_fail(toy):
    con, models = toy
    t = _compile_model_test("c", "c", {"expression": "pid < 2", "severity": "warn"}, models)
    assert t.severity == "warn" and _fail(con, t) == 1


def test_unknown_test_type_rejected(toy):
    _, models = toy
    with pytest.raises(ValueError):
        _compile_column_test("c", "c", "pid", "is_prime", models)


# --------------------------------------------------------------------- KPIs
def test_headline_revenue_matches_raw_sum(wh_b2):
    h = kpis.headline(wh_b2)
    manual = wh_b2.scalar("""SELECT round(sum(l.quantity * l.unit_price * (1 - l.discount_pct)), 2)
        FROM staging.stg_order_lines l JOIN staging.stg_orders o USING (order_id)
        WHERE o.order_status <> 'cancelled'""")
    assert abs(h["net_revenue"] - float(manual)) < 5.0  # line-level rounding only


def test_aov_and_return_rate(wh_b2):
    h = kpis.headline(wh_b2)
    assert h["aov"] == pytest.approx(h["net_revenue"] / h["orders"], abs=0.01)
    assert 0 < h["return_rate_value_pct"] < 20


def test_monthly_covers_both_batches(wh_b2):
    months = [r["year_month"] for r in kpis.monthly(wh_b2)]
    assert months[0] == "2026-01" and months[-1] == "2026-11" and len(months) == 11


def test_channel_revenue_sums_to_total(wh_b2):
    total = sum(r["revenue"] for r in kpis.by_channel(wh_b2))
    assert total == pytest.approx(kpis.headline(wh_b2)["net_revenue"], abs=0.05)


def test_cohort_month0_is_100pct(wh_b2):
    rows = kpis.cohorts(wh_b2)
    assert all(r["retention_pct"] == 100.0 for r in rows if r["month_offset"] == 0)
    assert all(0 < r["retention_pct"] <= 100 for r in rows)


# --------------------------------------------------------------- docs & CLI
def test_lineage_and_catalog(wh_b2, tmp_path):
    nodes, edges = docs.lineage_edges(wh_b2)
    assert ("raw.customers", "stg_customers") in edges and ("dim_customer", "fact_sales") in edges
    png = docs.draw_lineage(wh_b2, tmp_path / "lineage.png")
    assert png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    cat = docs.write_catalog(wh_b2, tmp_path / "catalog.md").read_text()
    for m in wh_b2.models:
        assert f"| {m} |" in cat


def test_kpi_charts_render(wh_b2, tmp_path):
    for p in (docs.draw_kpi_chart(wh_b2, tmp_path / "k.png"), docs.draw_cohort_chart(wh_b2, tmp_path / "c.png")):
        assert p.stat().st_size > 10_000


def test_cli_end_to_end(tmp_path, raw_dir, capsys):
    db = str(tmp_path / "cli.duckdb")
    assert main(["--db", db, "--raw", str(raw_dir), "ingest", "--batch", "1"]) == 0
    assert main(["--db", db, "--raw", str(raw_dir), "build"]) == 0
    assert main(["--db", db, "--raw", str(raw_dir), "build", "--ingest"]) == 0
    assert main(["--db", db, "test"]) == 0
    assert main(["--db", db, "docs", "--out", str(tmp_path / "d")]) == 0
    assert main(["--db", db, "kpi", "--out", str(tmp_path / "o")]) == 0
    out = capsys.readouterr().out
    assert "FAIL=0" in out and (tmp_path / "d" / "lineage.png").exists()
    assert json.loads(out[out.index("{", out.index("net_revenue") - 10):out.index("}", out.index("net_revenue")) + 1])


def test_cli_test_exit_code_nonzero_on_failure(tmp_path, raw_dir):
    db = str(tmp_path / "f.duckdb")
    main(["--db", db, "--raw", str(raw_dir), "build", "--ingest"])
    con = duckdb.connect(db)
    con.execute("INSERT INTO marts.dim_store SELECT * FROM marts.dim_store LIMIT 1")
    con.close()
    assert main(["--db", db, "test"]) == 1
