-- question: How many open matters does each practice group have?
-- dialect: tsql
-- note: Only matters with status 'open'; closed and archived matters are left out.
SELECT pg.name AS practice_group, COUNT(*) AS open_matters
FROM matters m
JOIN practice_groups pg ON pg.practice_group_id = m.practice_group_id
WHERE m.status = 'open'
GROUP BY pg.name
ORDER BY open_matters DESC;
