-- config: materialized=view
-- Latest version of each order header (status updates arrive in later batches).
select
    trim(order_id)                 as order_id,
    trim(customer_id)              as customer_id,
    trim(store_id)                 as store_id,
    parse_ts(order_ts)             as order_ts,
    lower(trim(status))            as order_status,
    parse_ts(updated_at)           as updated_at,
    _batch_id
from {{ source('raw', 'orders') }}
qualify row_number() over (partition by trim(order_id)
                           order by parse_ts(updated_at) desc, _batch_id desc, _row_num desc) = 1
