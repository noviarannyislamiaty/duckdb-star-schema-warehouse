-- config: materialized=view
-- Customer change history: one row per (customer_id, updated_at).
-- Cleans casing/whitespace, normalises country names, removes exact duplicates
-- (keeping the FIRST batch that delivered them, so re-sent unchanged records are
-- not treated as new) and lets a later batch correct a record with the same timestamp.
with cleaned as (
    select
        trim(customer_id)                       as customer_id,
        trim(first_name)                        as first_name,
        trim(last_name)                         as last_name,
        lower(trim(email))                      as email,
        trim(address)                           as address,
        trim(city)                              as city,
        upper(trim(region))                     as region,
        trim(postcode)                          as postcode,
        case lower(trim(country))
            when 'us' then 'US' when 'usa' then 'US' when 'united states' then 'US'
            when 'ca' then 'CA' when 'canada' then 'CA'
            when 'gb' then 'GB' when 'uk' then 'GB' when 'united kingdom' then 'GB'
            else 'UNKNOWN'
        end                                     as country_code,
        lower(trim(segment))                    as segment,
        parse_ts(signup_ts)                     as signup_ts,
        parse_ts(updated_at)                    as updated_at,
        _batch_id,
        _row_num
    from {{ source('raw', 'customers') }}
),
hashed as (
    select *,
        md5(concat_ws('|', first_name, last_name, email, address, city, region,
                      postcode, country_code, segment)) as attr_hash
    from cleaned
),
first_delivery as (
    select * from hashed
    qualify row_number() over (partition by customer_id, updated_at, attr_hash
                               order by _batch_id, _row_num) = 1
)
select * exclude (_row_num)
from first_delivery
qualify row_number() over (partition by customer_id, updated_at
                           order by _batch_id desc, _row_num desc) = 1
