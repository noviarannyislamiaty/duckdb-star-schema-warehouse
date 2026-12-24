"""Synthetic raw-source generator.

Produces two operational CSV export batches for *Larkspur & Pine Home Co.*
(a FICTIONAL online homeware retailer invented for this demo). The data is
deliberately messy, the way real exports are:

* exact duplicate rows inside a batch,
* records re-sent unchanged in a later batch,
* customers who change address (several times, sometimes inside one batch),
* a late-arriving *dimension change* (batch 2 holds an address change dated
  in the batch-1 period),
* late-arriving *facts* (September orders that only show up in batch 2),
* order lines whose header arrives one batch later,
* orders placed by customers whose master record arrives one batch later,
* returns whose order line is not loaded yet,
* order status updates (shipped -> delivered / cancelled),
* inconsistent casing / whitespace, mixed date formats, prices like "$12.50",
  country names spelled three different ways.

Everything is driven by a single seed, so output is fully reproducible.
"""
from __future__ import annotations

import csv
import random
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

RAW_TABLES = ["stores", "products", "customers", "orders", "order_lines", "returns"]

BATCH1_START = datetime(2026, 1, 1)
BATCH1_END = datetime(2026, 9, 30, 23, 59)
BATCH2_START = datetime(2026, 10, 1)
BATCH2_END = datetime(2026, 11, 30, 23, 59)

CATEGORIES = {
    "Kitchen": ["Cookware", "Utensils", "Storage"],
    "Dining": ["Tableware", "Glassware", "Linen"],
    "Bedroom": ["Bedding", "Pillows", "Throws"],
    "Bath": ["Towels", "Accessories"],
    "Living": ["Cushions", "Lighting", "Rugs", "Decor"],
}
ADJ = ["Oak", "Linen", "Stoneware", "Copper", "Woven", "Velvet", "Ceramic", "Bamboo",
       "Marble", "Cotton", "Rattan", "Glass"]
COUNTRY_VARIANTS = {
    "US": ["US", "us", "USA", "United States", " united states "],
    "CA": ["CA", "Canada", "canada "],
    "GB": ["GB", "UK", "United Kingdom"],
}
CITIES = {
    "US": [("Portland", "OR"), ("Austin", "TX"), ("Denver", "CO"), ("Raleigh", "NC")],
    "CA": [("Halifax", "NS"), ("Calgary", "AB")],
    "GB": [("Leeds", "ENG"), ("Bristol", "ENG")],
}
STREETS = ["Maple St", "Harbor Rd", "Cedar Ave", "Elm Way", "Birch Ln", "Willow Ct",
           "Juniper Dr", "Aspen Pl", "Laurel St", "Hazel Rd"]
FIRST = ["Avery", "Jordan", "Riley", "Casey", "Morgan", "Quinn", "Rowan", "Sage", "Kai",
         "Noor", "Ari", "Dana", "Emery", "Hayden", "Jules", "Remy", "Sasha", "Tatum"]
LAST = ["Hart", "Lane", "Moss", "Reed", "Stone", "Vale", "Wren", "Brook", "Frost",
        "Gale", "Hale", "Pike", "Rowe", "Shaw", "Thorne", "Yates"]
SEGMENTS = ["consumer", "consumer", "consumer", "trade"]
RETURN_REASONS = ["Damaged", "damaged ", "WRONG_ITEM", "wrong item", "changed mind",
                  "Changed_Mind", "not as described", "LATE_DELIVERY"]


def _fmt_ts(ts: datetime, rnd: random.Random) -> str:
    """Mixed timestamp formats, as different source systems emit them."""
    r = rnd.random()
    if r < 0.70:
        return ts.strftime("%Y-%m-%d %H:%M:%S")
    if r < 0.85:
        return ts.strftime("%Y/%m/%d %H:%M:%S")
    return ts.strftime("%Y-%m-%dT%H:%M:%S")


def _fmt_money(v: float, rnd: random.Random) -> str:
    r = rnd.random()
    if r < 0.75:
        return f"{v:.2f}"
    if r < 0.90:
        return f"${v:.2f}"
    return f" {v:.2f} "


def _messy_case(s: str, rnd: random.Random) -> str:
    r = rnd.random()
    if r < 0.8:
        return s
    if r < 0.9:
        return s.upper()
    return f" {s.lower()} "


def _rand_ts(rnd: random.Random, start: datetime, end: datetime) -> datetime:
    span = int((end - start).total_seconds())
    return (start + timedelta(seconds=rnd.randint(0, span))).replace(microsecond=0)


@dataclass
class Batch:
    rows: dict[str, list[dict]] = field(default_factory=lambda: {t: [] for t in RAW_TABLES})


@dataclass
class GeneratorConfig:
    seed: int = 42
    n_customers: int = 1200
    n_products: int = 150
    n_orders_b1: int = 9000
    n_orders_b2: int = 3000
    n_new_customers_b2: int = 200


def generate(cfg: GeneratorConfig | None = None) -> dict[int, Batch]:
    cfg = cfg or GeneratorConfig()
    rnd = random.Random(cfg.seed)
    b1, b2 = Batch(), Batch()

    # ---------------- stores ----------------
    stores = [
        ("S01", "Larkspur & Pine Riverside", "Portland", "OR", "retail", "2019-03-01"),
        ("S02", "Larkspur & Pine Old Town", "Austin", "TX", "retail", "2020-06-15"),
        ("S03", "Larkspur & Pine Harbourfront", "Halifax", "NS", "retail", "2021-04-10"),
        ("S04", "Larkspur & Pine Northgate", "Leeds", "ENG", "retail", "2022-09-01"),
        ("WEB", "Larkspur & Pine Online", "n/a", "n/a", "online", "2018-01-01"),
    ]
    for s in stores:
        b1.rows["stores"].append(dict(zip(
            ["store_id", "store_name", "city", "region", "channel", "opened_date"], s)))
    b2_store = dict(store_id="S05", store_name="Larkspur & Pine Pop-Up Denver", city="Denver",
                    region="CO", channel="popup", opened_date="2026-10-01")
    b2.rows["stores"].append(b2_store)
    b2.rows["stores"].append(dict(b1.rows["stores"][0]))  # re-sent unchanged

    # ---------------- products ----------------
    products = {}
    for i in range(1, cfg.n_products + 1):
        cat = rnd.choice(list(CATEGORIES))
        sub = rnd.choice(CATEGORIES[cat])
        price = round(rnd.uniform(6, 240), 2)
        pid = f"P{i:04d}"
        products[pid] = dict(product_id=pid, sku=f"LP-{cat[:3].upper()}-{i:04d}",
                             product_name=f"{rnd.choice(ADJ)} {sub[:-1] if sub.endswith('s') else sub} {i}",
                             category=cat, subcategory=sub, list_price=price,
                             updated_at=datetime(2025, 12, 1))
    for p in products.values():
        row = dict(p)
        row["list_price"] = _fmt_money(p["list_price"], rnd)
        row["category"] = _messy_case(p["category"], rnd)
        row["updated_at"] = _fmt_ts(p["updated_at"], rnd)
        b1.rows["products"].append(row)
    b1.rows["products"] += [dict(r) for r in rnd.sample(b1.rows["products"], 4)]  # dupes
    b1_price = {pid: p["list_price"] for pid, p in products.items()}
    # batch 2: price changes on 10 products (SCD1 overwrite) + 15 new products
    for pid in rnd.sample(sorted(products), 10):
        p = products[pid]
        p["list_price"] = round(p["list_price"] * 1.08, 2)
        p["updated_at"] = datetime(2026, 10, 1, 9, 0)
        row = dict(p)
        row["list_price"] = _fmt_money(p["list_price"], rnd)
        row["updated_at"] = _fmt_ts(p["updated_at"], rnd)
        b2.rows["products"].append(row)
    for i in range(cfg.n_products + 1, cfg.n_products + 16):
        cat = rnd.choice(list(CATEGORIES))
        sub = rnd.choice(CATEGORIES[cat])
        pid = f"P{i:04d}"
        products[pid] = dict(product_id=pid, sku=f"LP-{cat[:3].upper()}-{i:04d}",
                             product_name=f"{rnd.choice(ADJ)} {sub} {i} (AW26)",
                             category=cat, subcategory=sub,
                             list_price=round(rnd.uniform(6, 240), 2),
                             updated_at=datetime(2026, 10, 1, 9, 0))
        row = dict(products[pid])
        row["list_price"] = _fmt_money(row["list_price"], rnd)
        row["updated_at"] = _fmt_ts(row["updated_at"], rnd)
        b2.rows["products"].append(row)
    b1_products = [f"P{i:04d}" for i in range(1, cfg.n_products + 1)]
    all_products = sorted(products)

    # ---------------- customers ----------------
    def new_address(country: str) -> dict:
        city, region = rnd.choice(CITIES[country])
        return dict(address=f"{rnd.randint(1, 999)} {rnd.choice(STREETS)}", city=city,
                    region=region, postcode=f"{rnd.randint(10000, 99999)}")

    customers: dict[str, dict] = {}  # current state, used by order generation
    signup: dict[str, datetime] = {}

    def customer_row(cid: str, state: dict, updated: datetime) -> dict:
        email = state["email"]
        if rnd.random() < 0.15:
            email = f"  {email.upper()} "
        country = rnd.choice(COUNTRY_VARIANTS[state["country"]])
        return dict(customer_id=cid, first_name=state["first_name"],
                    last_name=state["last_name"], email=email,
                    address=state["address"], city=state["city"], region=state["region"],
                    postcode=state["postcode"], country=country, segment=state["segment"],
                    signup_ts=_fmt_ts(signup[cid], rnd), updated_at=_fmt_ts(updated, rnd))

    def make_customer(i: int, start: datetime, end: datetime) -> str:
        cid = f"C{i:05d}"
        country = rnd.choices(list(COUNTRY_VARIANTS), weights=[6, 2, 2])[0]
        fn, ln = rnd.choice(FIRST), rnd.choice(LAST)
        customers[cid] = dict(first_name=fn, last_name=ln,
                              email=f"{fn.lower()}.{ln.lower()}{i}@example.com",
                              country=country, segment=rnd.choice(SEGMENTS), **new_address(country))
        signup[cid] = _rand_ts(rnd, start, end)
        return cid

    # Customers who exist in batch 1
    b1_customers = [make_customer(i, datetime(2025, 1, 1), datetime(2026, 8, 31))
                    for i in range(1, cfg.n_customers + 1)]
    # 20 of them are "late-arriving": their master record only lands in batch 2
    late_customers = set(rnd.sample(b1_customers, 20))
    # history: list of (cid, updated_at, state snapshot, batch)
    history: list[tuple[str, datetime, dict, int]] = []
    for cid in b1_customers:
        history.append((cid, signup[cid], dict(customers[cid]), 2 if cid in late_customers else 1))
    # 150 address changes inside batch 1
    movers_b1 = rnd.sample([c for c in b1_customers if c not in late_customers], 150)
    for cid in movers_b1:
        when = _rand_ts(rnd, max(signup[cid], BATCH1_START) + timedelta(days=5), BATCH1_END - timedelta(days=1))
        customers[cid].update(new_address(customers[cid]["country"]))
        history.append((cid, when, dict(customers[cid]), 1))
    # versions resolved over time, needed to keep orders after signup
    # batch 2: 180 address changes dated Oct-Nov
    movers_b2 = rnd.sample([c for c in b1_customers if c not in late_customers], 180)
    for cid in movers_b2:
        last_change = max(h[1] for h in history if h[0] == cid)
        when = _rand_ts(rnd, max(last_change, BATCH2_START) + timedelta(hours=1), BATCH2_END - timedelta(days=1))
        customers[cid].update(new_address(customers[cid]["country"]))
        history.append((cid, when, dict(customers[cid]), 2))
    # 10 late-arriving dimension changes: dated in July, delivered in batch 2,
    # for customers who have no other change after July.
    candidates = [c for c in b1_customers if c not in late_customers and c not in movers_b2
                  and c not in movers_b1 and signup[c] < datetime(2026, 6, 1)]
    late_changes = rnd.sample(candidates, 10)
    for cid in late_changes:
        when = _rand_ts(rnd, datetime(2026, 7, 1), datetime(2026, 7, 31))
        customers[cid].update(new_address(customers[cid]["country"]))
        history.append((cid, when, dict(customers[cid]), 2))
    # 200 new customers in batch 2
    b2_new = [make_customer(i, BATCH2_START, datetime(2026, 11, 15))
              for i in range(cfg.n_customers + 1, cfg.n_customers + 1 + cfg.n_new_customers_b2)]
    for cid in b2_new:
        history.append((cid, signup[cid], dict(customers[cid]), 2))

    for cid, when, state, batch in sorted(history, key=lambda h: (h[3], h[1], h[0])):
        target = b1 if batch == 1 else b2
        target.rows["customers"].append(customer_row(cid, state, when))
    # exact duplicates in batch 1 and re-sent unchanged records in batch 2
    b1.rows["customers"] += [dict(r) for r in rnd.sample(b1.rows["customers"], 40)]
    b2.rows["customers"] += [dict(r) for r in rnd.sample(b1.rows["customers"], 50)]

    def versions_at(cid: str) -> list[tuple[datetime, dict]]:
        return sorted([(h[1], h[2]) for h in history if h[0] == cid], key=lambda x: x[0])

    # ---------------- orders & lines ----------------
    order_seq = [0]
    line_seq = [0]
    line_info: dict[str, dict] = {}

    def make_order(start: datetime, end: datetime, cust_pool: list[str], store_pool: list[str],
                   prod_pool: list[str], price_book: dict) -> tuple[dict, list[dict]]:
        ts = _rand_ts(rnd, start, end)
        eligible = [c for c in cust_pool if signup[c] < ts]
        cid = rnd.choice(eligible)
        order_seq[0] += 1
        oid = f"O{order_seq[0]:06d}"
        store = rnd.choices(store_pool, weights=[8 if s == "WEB" else (2 if s == "S05" else 3)
                                                 for s in store_pool])[0]
        age_days = (BATCH1_END - ts).days if ts <= BATCH1_END else (BATCH2_END - ts).days
        status = "delivered" if age_days > 10 else rnd.choice(["placed", "shipped"])
        if rnd.random() < 0.03:
            status = "cancelled"
        order = dict(order_id=oid, customer_id=cid, store_id=store, order_ts=ts, status=status,
                     updated_at=ts + timedelta(hours=rnd.randint(1, 72)))
        lines = []
        for _ in range(rnd.choices([1, 2, 3, 4], weights=[45, 30, 15, 10])[0]):
            line_seq[0] += 1
            lid = f"L{line_seq[0]:07d}"
            pid = rnd.choice(prod_pool)
            qty = rnd.choices([1, 2, 3, 4, 6], weights=[60, 22, 9, 6, 3])[0]
            disc = rnd.choices([0, 0.05, 0.1, 0.2], weights=[70, 12, 12, 6])[0]
            lines.append(dict(order_line_id=lid, order_id=oid, product_id=pid, quantity=qty,
                              unit_price=price_book.get(pid, products[pid]["list_price"]), discount_pct=disc,
                              updated_at=order["updated_at"]))
            line_info[lid] = dict(order=order, qty=qty)
        return order, lines

    def order_row(o: dict) -> dict:
        return dict(order_id=o["order_id"], customer_id=o["customer_id"], store_id=o["store_id"],
                    order_ts=_fmt_ts(o["order_ts"], rnd), status=_messy_case(o["status"].capitalize()
                    if rnd.random() < 0.5 else o["status"], rnd), updated_at=_fmt_ts(o["updated_at"], rnd))

    def line_row(ln: dict) -> dict:
        return dict(order_line_id=ln["order_line_id"], order_id=ln["order_id"],
                    product_id=ln["product_id"], quantity=str(ln["quantity"]),
                    unit_price=_fmt_money(ln["unit_price"], rnd), discount_pct=str(ln["discount_pct"]),
                    updated_at=_fmt_ts(ln["updated_at"], rnd))

    b1_store_ids = [s[0] for s in stores]
    b1_orders, b2_orders = [], []
    b1_cust_pool = b1_customers
    for _ in range(cfg.n_orders_b1):
        o, ls = make_order(BATCH1_START, BATCH1_END, b1_cust_pool, b1_store_ids, b1_products, b1_price)
        b1_orders.append((o, ls))
    # late-arriving facts: 40 September orders that are only exported in batch 2
    sept = [x for x in b1_orders if x[0]["order_ts"] >= datetime(2026, 9, 1)]
    late_orders = set(x[0]["order_id"] for x in rnd.sample(sept, 40))
    # 15 orders whose lines are in batch 1 but whose header lands in batch 2
    remaining = [x for x in b1_orders if x[0]["order_id"] not in late_orders]
    late_headers = set(x[0]["order_id"] for x in rnd.sample(remaining, 15))

    for o, ls in b1_orders:
        if o["order_id"] in late_orders:
            b2.rows["orders"].append(order_row(o))
            b2.rows["order_lines"] += [line_row(ln) for ln in ls]
            continue
        (b2 if o["order_id"] in late_headers else b1).rows["orders"].append(order_row(o))
        b1.rows["order_lines"] += [line_row(ln) for ln in ls]
    b1.rows["orders"] += [dict(r) for r in rnd.sample(b1.rows["orders"], 150)]
    b1.rows["order_lines"] += [dict(r) for r in rnd.sample(b1.rows["order_lines"], 250)]

    # status updates for batch-1 orders still in flight + some cancellations
    in_flight = [o for o, _ in b1_orders if o["status"] in ("placed", "shipped")
                 and o["order_id"] not in late_orders and o["order_id"] not in late_headers]
    for o in in_flight:
        o["status"] = "delivered" if rnd.random() > 0.05 else "cancelled"
        o["updated_at"] = datetime(2026, 10, 2, 8, 0) + timedelta(minutes=rnd.randint(0, 6000))
        b2.rows["orders"].append(order_row(o))

    b2_store_ids = b1_store_ids + ["S05"]
    b2_cust_pool = [c for c in b1_customers] + b2_new
    for _ in range(cfg.n_orders_b2):
        o, ls = make_order(BATCH2_START, BATCH2_END, b2_cust_pool, b2_store_ids, all_products, {})
        b2_orders.append((o, ls))
        b2.rows["orders"].append(order_row(o))
        b2.rows["order_lines"] += [line_row(ln) for ln in ls]
    b2.rows["orders"] += [dict(r) for r in rnd.sample(b2.rows["orders"], 60)]

    # ---------------- returns ----------------
    ret_seq = [0]

    def make_return(lid: str, earliest: datetime, latest: datetime) -> dict | None:
        info = line_info[lid]
        o = info["order"]
        if o["status"] != "delivered":
            return None
        start = o["order_ts"] + timedelta(days=3)
        if start >= latest:
            return None
        ret_seq[0] += 1
        when = _rand_ts(rnd, max(start, earliest), latest)
        qty = rnd.randint(1, info["qty"])
        return dict(return_id=f"R{ret_seq[0]:06d}", order_line_id=lid, return_ts=_fmt_ts(when, rnd),
                    qty_returned=str(qty), reason=rnd.choice(RETURN_REASONS),
                    updated_at=_fmt_ts(when, rnd))

    b1_lines = [ln["order_line_id"] for o, ls in b1_orders for ln in ls
                if o["order_id"] not in late_orders]
    for lid in rnd.sample(b1_lines, int(len(b1_lines) * 0.07)):
        r = make_return(lid, BATCH1_START, BATCH1_END)
        if r:
            b1.rows["returns"].append(r)
    # one return in batch 1 whose order line arrives only in batch 2 (pending)
    late_lines = [ln["order_line_id"] for o, ls in b1_orders for ln in ls
                  if o["order_id"] in late_orders and o["status"] == "delivered"]
    for lid in late_lines[:3]:
        r = make_return(lid, datetime(2026, 9, 1), BATCH1_END)
        if r:
            b1.rows["returns"].append(r)
    b1.rows["returns"] += [dict(r) for r in rnd.sample(b1.rows["returns"], 10)]
    b2_lines = [ln["order_line_id"] for o, ls in b2_orders for ln in ls] + late_lines[3:]
    for lid in rnd.sample(b2_lines, int(len(b2_lines) * 0.06)):
        r = make_return(lid, BATCH2_START, BATCH2_END)
        if r:
            b2.rows["returns"].append(r)
    # returns in Oct/Nov for older batch-1 lines
    for lid in rnd.sample(b1_lines, 120):
        r = make_return(lid, BATCH2_START, BATCH2_END)
        if r:
            b2.rows["returns"].append(r)

    return {1: b1, 2: b2}


def write_batches(out_dir: Path | str, cfg: GeneratorConfig | None = None) -> dict[int, dict[str, int]]:
    """Generate and write batch_001/ and batch_002/ CSV folders. Returns row counts."""
    out_dir = Path(out_dir)
    batches = generate(cfg)
    counts: dict[int, dict[str, int]] = {}
    for bid, batch in batches.items():
        bdir = out_dir / f"batch_{bid:03d}"
        bdir.mkdir(parents=True, exist_ok=True)
        counts[bid] = {}
        for table in RAW_TABLES:
            rows = batch.rows[table]
            with open(bdir / f"{table}.csv", "w", newline="", encoding="utf-8") as fh:
                if rows:
                    w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
                    w.writeheader()
                    w.writerows(rows)
            counts[bid][table] = len(rows)
    return counts


if __name__ == "__main__":  # pragma: no cover
    import json
    print(json.dumps(write_batches(Path(__file__).resolve().parents[1] / "data" / "raw"), indent=2))
