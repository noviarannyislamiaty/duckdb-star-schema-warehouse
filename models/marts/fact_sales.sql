-- config: materialized=incremental unique_key=order_line_id
-- Grain: one row per order line. The customer key is resolved point-in-time
-- against the SCD2 dimension (the version valid when the order was placed).
-- Incremental runs process (a) lines or headers that arrived/changed after the
-- last run and (b) "self-heal" rows whose customer key is the unknown member or
-- no longer matches a version window (late-arriving customers / changes).
with joined as (
    select
        l.order_line_id, l.order_id, o.customer_id, o.store_id, o.order_ts, o.order_status,
        l.product_id, l.quantity, l.unit_price, l.discount_pct,
        greatest(l._batch_id, o._batch_id) as _batch_id
    from {{ ref('stg_order_lines') }} l
    join {{ ref('stg_orders') }} o on o.order_id = l.order_id
),
cust as (
    select customer_sk, customer_id, valid_from, valid_to
    from {{ ref('dim_customer') }}
    where customer_sk <> '-1'
)
select
    j.order_line_id,
    j.order_id,
    cast(strftime(j.order_ts, '%Y%m%d') as integer)                       as date_key,
    coalesce(c.customer_sk, '-1')                                         as customer_sk,
    j.customer_id,
    p.product_sk,
    j.store_id                                                            as store_key,
    j.quantity,
    j.unit_price,
    j.discount_pct,
    round(j.quantity * j.unit_price, 2)                                   as gross_amount,
    round(j.quantity * j.unit_price * (1 - j.discount_pct), 2)            as net_amount,
    j.order_status,
    j.order_ts,
    j._batch_id
from joined j
left join cust c
       on c.customer_id = j.customer_id
      and j.order_ts >= c.valid_from and j.order_ts < c.valid_to
left join {{ ref('dim_product') }} p on p.product_id = j.product_id
{% if is_incremental %}
where j._batch_id > {{ last_batch_id }}
   or j.order_line_id in (
        select f.order_line_id
        from {{ this }} f
        left join cust c2 on c2.customer_sk = f.customer_sk
        where c2.customer_sk is null
           or f.order_ts < c2.valid_from or f.order_ts >= c2.valid_to
   )
{% endif %}
