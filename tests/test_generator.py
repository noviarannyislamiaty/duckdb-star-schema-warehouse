import csv
from collections import Counter

from warehouse.generator import RAW_TABLES, GeneratorConfig, generate, write_batches


def _read(raw_dir, batch, table):
    with open(raw_dir / f"batch_{batch:03d}" / f"{table}.csv", newline="") as fh:
        return list(csv.DictReader(fh))


def test_generator_is_deterministic():
    a, b = generate(GeneratorConfig(seed=7)), generate(GeneratorConfig(seed=7))
    assert a[1].rows["orders"] == b[1].rows["orders"]
    assert a[2].rows["customers"] == b[2].rows["customers"]


def test_different_seed_changes_data():
    assert generate(GeneratorConfig(seed=1))[1].rows["orders"] != generate(GeneratorConfig(seed=2))[1].rows["orders"]


def test_shipped_sample_matches_generator(tmp_path, raw_dir):
    write_batches(tmp_path)
    for b in (1, 2):
        for t in RAW_TABLES:
            assert (tmp_path / f"batch_{b:03d}" / f"{t}.csv").read_bytes() == \
                   (raw_dir / f"batch_{b:03d}" / f"{t}.csv").read_bytes()


def test_raw_has_exact_duplicates(raw_dir):
    rows = [tuple(r.values()) for r in _read(raw_dir, 1, "orders")]
    assert max(Counter(rows).values()) >= 2


def test_raw_is_messy(raw_dir):
    lines = _read(raw_dir, 1, "order_lines")
    assert any(r["unit_price"].startswith("$") for r in lines)
    orders = _read(raw_dir, 1, "orders")
    assert any("/" in r["order_ts"] for r in orders) and any("T" in r["order_ts"] for r in orders)
    assert len({r["status"] for r in orders}) > 4
    countries = {r["country"] for r in _read(raw_dir, 1, "customers")}
    assert {"USA", "United States"} <= {c.strip() for c in countries} | countries


def test_late_arriving_customers_have_batch1_orders(raw_dir):
    b1_customers = {r["customer_id"] for r in _read(raw_dir, 1, "customers")}
    b1_order_customers = {r["customer_id"] for r in _read(raw_dir, 1, "orders")}
    late = b1_order_customers - b1_customers
    assert len(late) > 0
    b2_customers = {r["customer_id"] for r in _read(raw_dir, 2, "customers")}
    assert late <= b2_customers


def test_late_arriving_order_lines_header_in_batch2(raw_dir):
    b1_orders = {r["order_id"] for r in _read(raw_dir, 1, "orders")}
    orphan = {r["order_id"] for r in _read(raw_dir, 1, "order_lines")} - b1_orders
    assert len(orphan) == 15
    assert orphan <= {r["order_id"] for r in _read(raw_dir, 2, "orders")}


def test_batch2_contains_status_updates_for_batch1_orders(raw_dir):
    b1 = {r["order_id"] for r in _read(raw_dir, 1, "orders")}
    b2 = {r["order_id"] for r in _read(raw_dir, 2, "orders")}
    assert len(b1 & b2) > 100
