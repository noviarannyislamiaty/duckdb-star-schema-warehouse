-- config: materialized=view
-- Collapses the change history into SCD Type 2 versions. Consecutive records
-- with identical tracked attributes are merged; each version is valid on the
-- half-open interval [valid_from, valid_to). The surrogate key is a hash of
-- (customer_id, valid_from) so it is stable across incremental rebuilds.
with ordered as (
    select *,
        lag(attr_hash) over (partition by customer_id order by updated_at) as prev_hash
    from {{ ref('stg_customers') }}
),
changes as (
    select * from ordered
    where prev_hash is null or prev_hash <> attr_hash
)
select
    substr(md5(customer_id || '|' || strftime(updated_at, '%Y-%m-%d %H:%M:%S')), 1, 16) as customer_sk,
    customer_id,
    first_name,
    last_name,
    email,
    address,
    city,
    region,
    postcode,
    country_code,
    segment,
    min(signup_ts) over (partition by customer_id)                            as signup_ts,
    updated_at                                                                as valid_from,
    coalesce(lead(updated_at) over w, timestamp '9999-12-31 00:00:00')        as valid_to,
    lead(updated_at) over w is null                                           as is_current,
    row_number() over w                                                       as version,
    attr_hash
from changes
window w as (partition by customer_id order by updated_at)
