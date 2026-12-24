-- config: materialized=view
select
    trim(store_id)                  as store_id,
    trim(store_name)                as store_name,
    trim(city)                      as city,
    upper(trim(region))             as region,
    lower(trim(channel))            as channel,
    try_cast(opened_date as date)   as opened_date,
    _batch_id
from {{ source('raw', 'stores') }}
qualify row_number() over (partition by trim(store_id) order by _batch_id desc, _row_num desc) = 1
