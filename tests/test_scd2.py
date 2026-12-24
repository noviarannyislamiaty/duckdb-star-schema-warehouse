"""SCD Type 2 correctness for dim_customer, including late-arriving changes."""


def test_exactly_one_current_version_per_customer(wh_b2):
    bad = wh_b2.scalar("""SELECT count(*) FROM (SELECT customer_id FROM marts.dim_customer GROUP BY 1
                         HAVING count(*) FILTER (WHERE is_current) <> 1)""")
    assert bad == 0


def test_versions_are_contiguous_without_overlap(wh_b2):
    bad = wh_b2.scalar("""SELECT count(*) FROM (
        SELECT valid_to, lead(valid_from) OVER (PARTITION BY customer_id ORDER BY valid_from) nxt
        FROM marts.dim_customer) WHERE nxt IS NOT NULL AND nxt <> valid_to""")
    assert bad == 0


def test_current_rows_are_open_ended(wh_b2):
    assert wh_b2.scalar("""SELECT count(*) FROM marts.dim_customer
                           WHERE is_current AND valid_to <> TIMESTAMP '9999-12-31'""") == 0
    assert wh_b2.scalar("""SELECT count(*) FROM marts.dim_customer
                           WHERE NOT is_current AND valid_to = TIMESTAMP '9999-12-31'""") == 0


def test_versions_numbered_sequentially(wh_b2):
    bad = wh_b2.scalar("""SELECT count(*) FROM (SELECT customer_id, max(version) mx, count(*) n
                         FROM marts.dim_customer GROUP BY 1) WHERE mx <> n""")
    assert bad == 0


def test_identical_records_do_not_create_versions(wh_b2):
    bad = wh_b2.scalar("""SELECT count(*) FROM (
        SELECT attr_hash, lag(attr_hash) OVER (PARTITION BY customer_id ORDER BY valid_from) prev
        FROM marts.dim_customer) WHERE attr_hash = prev""")
    assert bad == 0


def test_address_changes_produce_history(wh_b1, wh_b2):
    hist = lambda w: w.scalar("""SELECT count(*) FROM (SELECT customer_id FROM marts.dim_customer
                                 GROUP BY 1 HAVING count(*) > 1)""")
    assert hist(wh_b1) == 150          # 150 in-batch movers
    assert hist(wh_b2) > hist(wh_b1)   # batch 2 adds more movers + late changes


def test_late_arriving_change_inserted_in_the_past(wh_b2):
    # a change dated July 2026 delivered in batch 2 must become a closed-or-current
    # version that starts in July, before batch-2 changes of other customers
    n = wh_b2.scalar("""
        SELECT count(DISTINCT customer_id) FROM marts.dim_customer d
        WHERE version = 2 AND month(valid_from) = 7 AND year(valid_from) = 2026
          AND customer_id IN (SELECT customer_id FROM staging.stg_customers WHERE _batch_id = 2)""")
    assert n >= 10


def test_surrogate_keys_stable_for_untouched_customers(wh_b2):
    current = {r[0] for r in wh_b2.con.execute("SELECT customer_sk FROM marts.dim_customer").fetchall()}
    old = {r[0] for r in wh_b2.b1_customer_dim}
    touched = {r[0] for r in wh_b2.con.execute(
        "SELECT DISTINCT customer_id FROM staging.stg_customers WHERE _batch_id = 2").fetchall()}
    for sk, cid, _, _ in wh_b2.b1_customer_dim:
        if cid not in touched:
            assert sk in current
    assert len(old - current) == 0  # versions are closed, never deleted


def test_closed_version_keeps_key_but_gets_valid_to(wh_b2):
    changed = [(sk, vt) for sk, cid, vf, vt in wh_b2.b1_customer_dim
               if vt.year == 9999 and wh_b2.scalar(
                   "SELECT NOT is_current FROM marts.dim_customer WHERE customer_sk = ?", [sk])]
    assert len(changed) > 100
    sk = changed[0][0]
    assert wh_b2.scalar("SELECT valid_to < TIMESTAMP '9999-12-31' FROM marts.dim_customer WHERE customer_sk=?", [sk])


def test_facts_point_to_version_valid_at_order_time(wh_b2):
    bad = wh_b2.scalar("""SELECT count(*) FROM marts.fact_sales f JOIN marts.dim_customer d USING (customer_sk)
                          WHERE f.customer_sk <> '-1' AND NOT (f.order_ts >= d.valid_from AND f.order_ts < d.valid_to)""")
    assert bad == 0


def test_movers_have_facts_on_multiple_versions(wh_b2):
    n = wh_b2.scalar("""SELECT count(*) FROM (SELECT customer_id FROM marts.fact_sales
                         GROUP BY 1 HAVING count(DISTINCT customer_sk) > 1)""")
    assert n > 50


def test_unknown_member_used_then_healed(wh_b1, wh_b2):
    q = "SELECT count(*) FROM marts.fact_sales WHERE customer_sk = '-1'"
    assert wh_b1.scalar(q) > 0
    assert wh_b2.scalar(q) == 0
    assert wh_b2.scalar("SELECT count(*) FROM marts.dim_customer WHERE customer_sk = '-1'") == 1
