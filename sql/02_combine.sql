-- Step 2: put everything together into one big table.
--
-- One row per item sold, with the order info, the product info, and the
-- price converted to US dollars. Every report we build reads from this
-- table, so if we fix something here it's fixed everywhere.

DROP TABLE IF EXISTS sales;

CREATE TABLE sales AS
SELECT
    i.item_id,
    i.order_id,
    o.order_date,
    o.customer_id,
    o.currency,
    o.status,

    i.sku,
    -- If a product isn't in our product list we still keep the row, but the
    -- name and category come out empty. We use LEFT JOIN for this on purpose:
    -- a normal JOIN would make those rows disappear and our sales total would
    -- silently drop with nothing to explain why.
    p.product_name,
    COALESCE(p.category, 'Unknown') AS category,
    p.cost,

    i.quantity,
    i.price,
    i.line_total,

    -- Convert to USD. The API gives us "1 USD = 1.39 CAD", so to go from CAD
    -- back to USD we divide.
    ROUND(i.line_total / COALESCE(r.rate_from_usd, 1.0), 2) AS total_usd,
    ROUND((i.line_total - i.quantity * COALESCE(p.cost, 0))
          / COALESCE(r.rate_from_usd, 1.0), 2)              AS profit_usd,

    -- Copy the problem flags through so we can count them later
    (p.sku IS NULL) AS is_unknown_product,
    o.is_missing_customer,
    o.is_bad_currency,
    i.is_bad_quantity,
    i.is_bad_price,

    -- One place decides whether a row counts towards our sales numbers.
    -- Everything else just checks this column.
    (o.counts_as_sale = 1
     AND i.is_bad_quantity = 0
     AND i.is_bad_price = 0
     AND o.is_bad_currency = 0
     AND p.sku IS NOT NULL) AS counts_in_totals

FROM clean_items i
JOIN clean_orders o        ON o.order_id = i.order_id
LEFT JOIN clean_products p ON p.sku = i.sku
LEFT JOIN raw_rates r      ON r.currency = o.currency;
