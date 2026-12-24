-- config: materialized=incremental unique_key=product_id
-- Type 1 product dimension (latest attributes overwrite).
select
    cast(substr(product_id, 2) as integer)   as product_sk,
    product_id, sku, product_name, category, subcategory, list_price, updated_at,
    _batch_id
from {{ ref('stg_products') }}
{% if is_incremental %}
where _batch_id > {{ last_batch_id }}
{% endif %}
