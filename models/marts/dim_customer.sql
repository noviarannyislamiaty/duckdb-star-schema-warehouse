-- config: materialized=incremental unique_key=customer_id
-- SCD Type 2 customer dimension. Incremental runs only recompute the version
-- chains of customers that received new/changed records since the last run
-- (delete+insert on customer_id), which also handles late-arriving changes
-- dated in the past. Row '-1' is the unknown member for late-arriving customers.
select
    customer_sk, customer_id, first_name, last_name, email, address, city, region,
    postcode, country_code, segment, signup_ts, valid_from, valid_to, is_current,
    version, attr_hash
from {{ ref('int_customer_versions') }}
{% if is_incremental %}
where customer_id in (
    select customer_id from {{ ref('stg_customers') }} where _batch_id > {{ last_batch_id }}
)
{% else %}
union all
select '-1', 'UNKNOWN', 'Unknown', 'Unknown', null, null, null, null, null, 'UNKNOWN',
       'unknown', null, timestamp '1900-01-01 00:00:00', timestamp '9999-12-31 00:00:00',
       true, 1, null
{% endif %}
