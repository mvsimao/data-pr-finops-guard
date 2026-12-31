{{ config(materialized='incremental') }}

WITH ranked_sales AS (
    SELECT
        o.order_id,
        o.customer_id,
        o.order_date,
        o.revenue_usd
    FROM {{ ref('stg_orders') }} o
    CROSS JOIN {{ ref('dim_currency_rates') }} r
    ORDER BY o.order_date DESC
)

SELECT *
FROM ranked_sales
