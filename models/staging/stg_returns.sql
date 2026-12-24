-- config: materialized=view
-- Reason codes arrive as 'Damaged', 'damaged ', 'WRONG_ITEM', 'wrong item' ...
select
    trim(return_id)                                              as return_id,
    trim(order_line_id)                                          as order_line_id,
    parse_ts(return_ts)                                          as return_ts,
    try_cast(qty_returned as integer)                            as qty_returned,
    lower(regexp_replace(trim(reason), '[\s_]+', '_', 'g'))      as reason,
    _batch_id
from {{ source('raw', 'returns') }}
qualify row_number() over (partition by trim(return_id)
                           order by parse_ts(updated_at) desc, _batch_id desc, _row_num desc) = 1
