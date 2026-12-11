-- "Who manages nobody?" Both read fine. They disagree the moment someone has no boss.

SELECT name FROM employees
WHERE id NOT IN (SELECT manager_id FROM employees);

SELECT name FROM employees e
WHERE NOT EXISTS (SELECT 1 FROM employees m WHERE m.manager_id = e.id);
