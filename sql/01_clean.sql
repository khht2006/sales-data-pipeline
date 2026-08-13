-- Step 1: clean up the raw data.
--
-- We take the messy tables (raw_*) and make tidy versions (clean_*).
--
-- Important rule: we NEVER delete bad rows here. We just mark them with a
-- flag like "is_missing_customer". If we deleted them, the quality checks
-- later would look at a clean table, say "everything is fine", and the total
-- on the dashboard would quietly be too low.


-- ---- Orders -------------------------------------------------------------
DROP TABLE IF EXISTS clean_orders;

CREATE TABLE clean_orders AS
SELECT
    order_id,
    customer_id,
    order_date,
    UPPER(TRIM(currency)) AS currency,
    LOWER(TRIM(status))   AS status,

    -- Flags for rows that look wrong
    (customer_id IS NULL OR customer_id = '')            AS is_missing_customer,
    (UPPER(TRIM(currency)) NOT IN ('USD','CAD','EUR','GBP')) AS is_bad_currency,
    (LOWER(TRIM(status)) = 'completed')                  AS counts_as_sale
FROM (
    -- The source sometimes sends the same order twice, so keep only one copy
    -- of each order_id. ROW_NUMBER gives each copy a number (1, 2, 3...) and
    -- we keep number 1.
    SELECT *, ROW_NUMBER() OVER (PARTITION BY order_id) AS copy_number
    FROM raw_orders
)
WHERE copy_number = 1;


-- ---- Order items --------------------------------------------------------
DROP TABLE IF EXISTS clean_items;

CREATE TABLE clean_items AS
SELECT
    item_id,
    order_id,
    UPPER(TRIM(sku)) AS sku,
    quantity,
    price,

    -- Work out the line total once, here, so every later query agrees on it
    ROUND(quantity * price, 2) AS line_total,

    (quantity <= 0) AS is_bad_quantity,
    (price <= 0)    AS is_bad_price
FROM (
    SELECT *, ROW_NUMBER() OVER (PARTITION BY item_id) AS copy_number
    FROM raw_items
)
WHERE copy_number = 1;


-- ---- Products -----------------------------------------------------------
DROP TABLE IF EXISTS clean_products;

CREATE TABLE clean_products AS
SELECT
    UPPER(TRIM(sku)) AS sku,
    product_name,
    category,
    cost,
    (cost IS NULL) AS is_missing_cost
FROM (
    SELECT *, ROW_NUMBER() OVER (PARTITION BY UPPER(TRIM(sku))) AS copy_number
    FROM raw_products
)
WHERE copy_number = 1;
