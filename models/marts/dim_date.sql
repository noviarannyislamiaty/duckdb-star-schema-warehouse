-- config: materialized=table
-- Calendar dimension covering 2025-2027.
select
    cast(strftime(d, '%Y%m%d') as integer)     as date_key,
    cast(d as date)                            as full_date,
    year(d)                                    as year,
    quarter(d)                                 as quarter,
    month(d)                                   as month,
    strftime(d, '%B')                          as month_name,
    strftime(d, '%Y-%m')                       as year_month,
    weekofyear(d)                              as iso_week,
    isodow(d)                                  as iso_day_of_week,
    strftime(d, '%A')                          as day_name,
    isodow(d) in (6, 7)                        as is_weekend
from generate_series(timestamp '2025-01-01', timestamp '2027-12-31', interval 1 day) as t(d)
