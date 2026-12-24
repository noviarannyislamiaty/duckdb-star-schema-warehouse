-- config: materialized=view
select
    trim(order_line_id)                       as order_line_id,
    trim(order_id)                            as order_id,
    trim(product_id)                          as product_id,
    try_cast(quantity as integer)             as quantity,
    parse_money(unit_price)                   as unit_price,
    try_cast(discount_pct as decimal(5, 4))   as discount_pct,
    parse_ts(updated_at)                      as updated_at,
    _batch_id
from {{ source('raw', 'order_lines') }}
qualify row_number() over (partition by trim(order_line_id)
                           order by parse_ts(updated_at) desc, _batch_id desc, _row_num desc) = 1
