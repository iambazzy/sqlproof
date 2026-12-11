-- "Which customers spent over 100?"
-- Four readings an analyst or a model might write. They all look right.

SELECT c.name
FROM customers c JOIN orders o ON o.customer_id = c.id
WHERE o.total > 100;

SELECT c.name
FROM customers c JOIN orders o ON o.customer_id = c.id
WHERE o.total >= 100;

SELECT DISTINCT c.name
FROM customers c JOIN orders o ON o.customer_id = c.id
WHERE o.total > 100;

SELECT c.name
FROM customers c
JOIN (SELECT customer_id, SUM(total) AS spent FROM orders GROUP BY customer_id) s
  ON s.customer_id = c.id
WHERE s.spent > 100;
