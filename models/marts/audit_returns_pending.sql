-- config: materialized=view
-- Returns that reference an order line not yet loaded (late-arriving facts).
select r.*
from {{ ref('stg_returns') }} r
left join {{ ref('fact_sales') }} f on f.order_line_id = r.order_line_id
where f.order_line_id is null
