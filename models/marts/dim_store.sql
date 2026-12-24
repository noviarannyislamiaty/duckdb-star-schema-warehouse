-- config: materialized=table
select
    store_id as store_key, store_id, store_name, city, region, channel, opened_date
from {{ ref('stg_stores') }}
