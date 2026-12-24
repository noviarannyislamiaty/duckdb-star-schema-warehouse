-- config: materialized=incremental unique_key=return_id
-- Grain: one row per return. Returns whose order line has not arrived yet wait
-- in audit_returns_pending and are picked up automatically on a later run.
select
    r.return_id,
    r.order_line_id,
    f.order_id,
    cast(strftime(r.return_ts, '%Y%m%d') as integer)                          as return_date_key,
    f.date_key                                                               as order_date_key,
    f.customer_sk,
    f.product_sk,
    f.store_key,
    least(r.qty_returned, f.quantity)                                        as qty_returned,
    round(least(r.qty_returned, f.quantity) * f.unit_price * (1 - f.discount_pct), 2) as refund_amount,
    r.reason,
    r.return_ts,
    greatest(r._batch_id, f._batch_id)                                       as _batch_id
from {{ ref('stg_returns') }} r
join {{ ref('fact_sales') }} f on f.order_line_id = r.order_line_id
{% if is_incremental %}
where r._batch_id > {{ last_batch_id }}
   or r.return_id not in (select return_id from {{ this }})
   or r.return_id in (
        select t.return_id from {{ this }} t
        join {{ ref('fact_sales') }} f2 on f2.order_line_id = t.order_line_id
        where t.customer_sk <> f2.customer_sk
   )
{% endif %}
