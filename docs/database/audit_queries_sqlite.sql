PRAGMA table_info(finance_receipt);

PRAGMA foreign_key_list(finance_receipt);

SELECT COUNT(*)
FROM finance_receipt;

SELECT id, app, name, applied
FROM django_migrations
WHERE app = 'finance'
ORDER BY id;

PRAGMA FOREIGN_KEY_CHECK;

SELECT type, name, tbl_name, sql
FROM SQLite_master
where tbl_name like 'finance_%'
AND type IN ('table', 'index')
ORDER BY tbl_name, type;

SELECT name, type, COUNT(*) AS duplicates
FROM finance_category
GROUP BY name, type
HAVING COUNT(*) > 1;

SELECT COUNT(*) AS invalid_amounts
FROM finance_transaction
WHERE amount <= 0;

SELECT COUNT(*) AS uncategorized
FROM finance_transaction
WHERE category_id IS NULL;

SELECT COUNT(*) AS invalid_payment_days
FROM finance_subscription
WHERE payment_day NOT BETWEEN 1 AND 31;

SELECT COUNT(*) AS invalid_limits
FROM finance_budgetlimit
WHERE limit_amount <= 0
   OR STRFTIME('%d', month) <> '01'
   OR STRFTIME('%d', month) IS NULL;
   
  SELECT 'Users' AS table_name, COUNT(*) AS row_count
FROM auth_user

UNION ALL

SELECT 'Categories', COUNT(*)
FROM finance_category

UNION ALL

SELECT 'Transactions', COUNT(*)
FROM finance_transaction

UNION ALL

SELECT 'Budget limits', COUNT(*)
FROM finance_budgetlimit

UNION ALL

SELECT 'Subscriptions', COUNT(*)
FROM finance_subscription

UNION ALL

SELECT 'Receipts', COUNT(*)
FROM finance_receipt;

SELECT *
FROM finance_category
WHERE type NOT IN ('INCOME', 'EXPENSE')
   OR type IS NULL;
   
   SELECT COUNT(*) AS invalid_subscriptions
FROM finance_subscription
WHERE amount <= 0;

SELECT b.id, c.name, c.type, b.limit_amount
FROM finance_budgetlimit b
JOIN finance_category c
    ON b.category_id = c.id
WHERE c.type <> 'EXPENSE';

SELECT name, sql
FROM sqlite_master
WHERE tbl_name GLOB 'finance_*'
AND type IN ('table', 'index')
AND sql IS NOT NULL;
