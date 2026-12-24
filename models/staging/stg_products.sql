-- config: materialized=view
-- Latest record per product (Type 1: attribute changes overwrite).
select
    trim(product_id)                             as product_id,
    trim(sku)                                    as sku,
    trim(product_name)                           as product_name,
    initcap_cat                                  as category,
    trim(subcategory)                            as subcategory,
    parse_money(list_price)                      as list_price,
    parse_ts(updated_at)                         as updated_at,
    _batch_id
from (
    select *,
        upper(substr(trim(category), 1, 1)) || lower(substr(trim(category), 2)) as initcap_cat
    from {{ source('raw', 'products') }}
)
qualify row_number() over (partition by trim(product_id)
                           order by parse_ts(updated_at) desc, _batch_id desc, _row_num desc) = 1
