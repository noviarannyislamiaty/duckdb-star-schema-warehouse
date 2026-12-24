"""Command line interface: python -m warehouse <command>."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from . import docs, kpis
from .datatests import run_tests, summarize
from .engine import DEFAULT_DB, DEFAULT_RAW, ROOT, Warehouse
from .generator import write_batches


def _print_build(results) -> None:
    print(f"{'model':<24}{'materialized':<14}{'mode':<13}{'processed':>10}{'replaced':>10}{'total':>9}{'sec':>8}")
    for r in results:
        print(f"{r.model:<24}{r.materialized:<14}{r.mode:<13}{r.rows_processed:>10}{r.rows_deleted:>10}"
              f"{r.rows_total:>9}{r.seconds:>8.3f}")


def _print_tests(results) -> dict:
    for r in results:
        print(f"  {r.status:<5} {r.name}" + (f"  ({r.failures} failing rows)" if r.failures else ""))
    s = summarize(results)
    print(f"Done. PASS={s['PASS']} WARN={s['WARN']} FAIL={s['FAIL']} TOTAL={s['TOTAL']}")
    return s


def cmd_generate(a) -> int:
    counts = write_batches(a.raw, None)
    print(json.dumps(counts, indent=2))
    return 0


def cmd_ingest(a) -> int:
    with Warehouse(a.db) as wh:
        loaded = wh.ingest(a.raw, a.batch)
        print(json.dumps(loaded, indent=2) if loaded else "nothing new to ingest")
    return 0


def cmd_build(a) -> int:
    with Warehouse(a.db) as wh:
        if a.ingest:
            wh.ingest(a.raw)
        _print_build(wh.build(select=a.select, full_refresh=a.full_refresh))
    return 0


def cmd_test(a) -> int:
    with Warehouse(a.db) as wh:
        s = _print_tests(run_tests(wh))
    return 1 if s["FAIL"] else 0


def cmd_docs(a) -> int:
    out = Path(a.out)
    with Warehouse(a.db) as wh:
        for p in (docs.draw_lineage(wh, out / "lineage.png"), docs.write_catalog(wh, out / "catalog.md")):
            print("wrote", p)
    return 0


def cmd_kpi(a) -> int:
    out = Path(a.out)
    with Warehouse(a.db) as wh:
        print(json.dumps(kpis.headline(wh), indent=2))
        for p in (docs.draw_kpi_chart(wh, out / "kpi_monthly.png"),
                  docs.draw_cohort_chart(wh, out / "cohort_retention.png")):
            print("wrote", p)
    return 0


def _snapshot(wh: Warehouse) -> dict:
    return {
        "rows": {t: wh.count(f"marts.{t}") for t in
                 ["dim_customer", "dim_product", "dim_store", "dim_date", "fact_sales", "fact_returns"]},
        "unknown_customer_fact_rows": int(wh.scalar("SELECT count(*) FROM marts.fact_sales WHERE customer_sk='-1'")),
        "pending_returns": wh.count("marts.audit_returns_pending"),
        "customers_with_history": int(wh.scalar(
            "SELECT count(*) FROM (SELECT customer_id FROM marts.dim_customer GROUP BY 1 HAVING count(*) > 1)")),
    }


def _fingerprints(wh: Warehouse) -> dict:
    keys = {"dim_customer": "customer_sk", "dim_product": "product_id", "fact_sales": "order_line_id",
            "fact_returns": "return_id"}
    return {t: wh.table_fingerprint(f"marts.{t}", k, exclude=("_batch_id",)) for t, k in keys.items()}


def cmd_demo(a) -> int:
    """End-to-end demo: generate -> batch 1 -> build/test -> batch 2 -> incremental
    build/test -> idempotent re-run -> full-refresh equivalence -> docs & KPIs."""
    db = Path(a.db)
    for p in (db, Path(str(db) + ".wal")):
        if p.exists():
            os.remove(p)
    raw = Path(a.raw)
    out = Path(a.out)
    res: dict = {}
    t0 = time.perf_counter()
    res["raw_rows"] = write_batches(raw)
    with Warehouse(db) as wh:
        print("== batch 1: ingest + initial build ==")
        wh.ingest(raw, 1)
        b1 = wh.build()
        _print_build(b1)
        t1 = run_tests(wh)
        s1 = _print_tests(t1)
        res["batch1"] = {"snapshot": _snapshot(wh), "tests": s1,
                         "warn_tests": [r.name for r in t1 if r.status == "WARN"],
                         "build_seconds": round(sum(r.seconds for r in b1), 3)}

        print("== batch 2: incremental build ==")
        wh.ingest(raw, 2)
        b2 = wh.build()
        _print_build(b2)
        s2 = _print_tests(run_tests(wh))
        res["batch2"] = {"snapshot": _snapshot(wh), "tests": s2,
                         "incremental": {r.model: {"processed": r.rows_processed, "replaced": r.rows_deleted,
                                                   "total": r.rows_total}
                                         for r in b2 if r.materialized == "incremental"},
                         "build_seconds": round(sum(r.seconds for r in b2), 3)}

        print("== re-run (idempotence) ==")
        before = _fingerprints(wh)
        re_ingest = wh.ingest(raw)
        b3 = wh.build()
        _print_build(b3)
        res["rerun"] = {"ingested_files": sum(len(v) for v in re_ingest.values()),
                        "rows_processed": {r.model: r.rows_processed for r in b3 if r.materialized == "incremental"},
                        "fingerprints_unchanged": before == _fingerprints(wh)}

        print("== full refresh equivalence ==")
        incr_fp = _fingerprints(wh)
        wh.build(full_refresh=True)
        res["full_refresh_matches_incremental"] = incr_fp == _fingerprints(wh)
        print("full refresh == incremental:", res["full_refresh_matches_incremental"])

        res["kpis"] = {"headline": kpis.headline(wh), "by_channel": kpis.by_channel(wh),
                       "by_category": kpis.by_category(wh), "monthly": kpis.monthly(wh)}
        docs.draw_lineage(wh, out / "lineage.png")
        docs.draw_kpi_chart(wh, out / "kpi_monthly.png")
        docs.draw_cohort_chart(wh, out / "cohort_retention.png")
        docs.write_catalog(wh, out / "catalog.md")
    res["total_seconds"] = round(time.perf_counter() - t0, 2)
    out.mkdir(parents=True, exist_ok=True)
    (out / "demo_results.json").write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
    print(json.dumps(res["kpis"]["headline"], indent=2))
    print("wrote", out / "demo_results.json")
    return 0 if s2["FAIL"] == 0 else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="warehouse", description="DuckDB star-schema warehouse (dbt-like runner)")
    p.add_argument("--db", default=str(DEFAULT_DB), help="DuckDB database file")
    p.add_argument("--raw", default=str(DEFAULT_RAW), help="folder with batch_NNN/ CSV exports")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("generate", help="write synthetic raw CSV batches").set_defaults(fn=cmd_generate)
    g = sub.add_parser("ingest", help="append new raw batches to raw.* (idempotent)")
    g.add_argument("--batch", type=int, default=None)
    g.set_defaults(fn=cmd_ingest)
    b = sub.add_parser("build", help="run models in DAG order")
    b.add_argument("--select", default=None, help="e.g. fact_sales, +fact_sales, dim_customer+")
    b.add_argument("--full-refresh", action="store_true")
    b.add_argument("--ingest", action="store_true", help="ingest any new raw batches first")
    b.set_defaults(fn=cmd_build)
    sub.add_parser("test", help="run data tests (unique, not_null, relationships, ...)").set_defaults(fn=cmd_test)
    d = sub.add_parser("docs", help="lineage graph PNG + model catalog")
    d.add_argument("--out", default=str(ROOT / "docs"))
    d.set_defaults(fn=cmd_docs)
    k = sub.add_parser("kpi", help="KPI summary + charts")
    k.add_argument("--out", default=str(ROOT / "outputs"))
    k.set_defaults(fn=cmd_kpi)
    dm = sub.add_parser("demo", help="end-to-end two-batch demo")
    dm.add_argument("--out", default=str(ROOT / "outputs"))
    dm.set_defaults(fn=cmd_demo)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
