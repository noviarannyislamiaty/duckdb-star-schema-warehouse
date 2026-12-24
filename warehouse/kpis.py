"""Business KPI queries that run on the star schema."""
from __future__ import annotations

from .engine import Warehouse

VALID = "f.order_status <> 'cancelled'"

HEADLINE_SQL = f"""
with s as (
    select sum(f.net_amount) as revenue, count(distinct f.order_id) as orders,
           sum(f.quantity) as units, count(distinct f.customer_id) as customers
    from marts.fact_sales f where {VALID}
),
r as (select sum(refund_amount) as refunds, sum(qty_returned) as units_returned from marts.fact_returns)
select round(s.revenue, 2) as net_revenue, s.orders, s.units, s.customers,
       round(s.revenue / s.orders, 2) as aov,
       round(100.0 * r.refunds / s.revenue, 2) as return_rate_value_pct,
       round(100.0 * r.units_returned / s.units, 2) as return_rate_units_pct
from s, r
"""

MONTHLY_SQL = f"""
with sales as (
    select d.year_month, sum(f.net_amount) as revenue, count(distinct f.order_id) as orders
    from marts.fact_sales f join marts.dim_date d on d.date_key = f.date_key
    where {VALID} group by 1
),
rets as (
    select d.year_month, sum(r.refund_amount) as refunds
    from marts.fact_returns r join marts.dim_date d on d.date_key = r.order_date_key
    group by 1
)
select s.year_month, round(s.revenue, 2) as revenue, s.orders,
       round(s.revenue / s.orders, 2) as aov,
       round(100.0 * coalesce(r.refunds, 0) / s.revenue, 2) as return_rate_pct
from sales s left join rets r using (year_month)
order by 1
"""

CATEGORY_SQL = f"""
select p.category, round(sum(f.net_amount), 2) as revenue,
       round(100.0 * coalesce(sum(r.refund_amount), 0) / sum(f.net_amount), 2) as return_rate_pct
from marts.fact_sales f
join marts.dim_product p on p.product_sk = f.product_sk
left join (select order_line_id, sum(refund_amount) as refund_amount from marts.fact_returns group by 1) r
       on r.order_line_id = f.order_line_id
where {VALID}
group by 1 order by revenue desc
"""

CHANNEL_SQL = f"""
select s.channel, round(sum(f.net_amount), 2) as revenue, count(distinct f.order_id) as orders
from marts.fact_sales f join marts.dim_store s on s.store_key = f.store_key
where {VALID} group by 1 order by revenue desc
"""

# Cohort = month of a customer's first (non-cancelled) order. Retention = share of
# the cohort that ordered again in month offset k.
COHORT_SQL = f"""
with o as (
    select distinct f.customer_id, date_trunc('month', f.order_ts) as m
    from marts.fact_sales f where {VALID}
),
first as (select customer_id, min(m) as cohort from o group by 1),
act as (
    select strftime(fi.cohort, '%Y-%m') as cohort,
           date_diff('month', fi.cohort, o.m) as month_offset,
           count(distinct o.customer_id) as active
    from o join first fi using (customer_id) group by 1, 2
)
select a.cohort, a.month_offset, a.active,
       round(100.0 * a.active / c.active, 1) as retention_pct
from act a join act c on c.cohort = a.cohort and c.month_offset = 0
order by 1, 2
"""

def _rows(wh: Warehouse, sql: str) -> list[dict]:
    cur = wh.con.execute(sql)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, (float(v) if hasattr(v, "as_tuple") else v for v in row)))
            for row in cur.fetchall()]


def headline(wh: Warehouse) -> dict:
    return _rows(wh, HEADLINE_SQL)[0]


def monthly(wh: Warehouse) -> list[dict]:
    return _rows(wh, MONTHLY_SQL)


def by_category(wh: Warehouse) -> list[dict]:
    return _rows(wh, CATEGORY_SQL)


def by_channel(wh: Warehouse) -> list[dict]:
    return _rows(wh, CHANNEL_SQL)


def cohorts(wh: Warehouse) -> list[dict]:
    return _rows(wh, COHORT_SQL)
