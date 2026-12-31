{{ config(materialized='incremental', unique_key='sale_id') }}

SELECT
    sale_id,
    store_id,
    order_date,
    COUNT(*) AS line_items,
    SUM(amount_usd) AS total_revenue_usd
FROM {{ ref('stg_bakery_sales') }}
WHERE order_date >= CURRENT_DATE() - INTERVAL 3 DAY
{% if is_incremental() %}
  AND order_date > (SELECT MAX(order_date) FROM {{ this }})
{% endif %}
GROUP BY 1, 2, 3
