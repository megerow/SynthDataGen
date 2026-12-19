-- question: How many hours did each timekeeper record in the last three months?
-- dialect: tsql
SELECT tk.full_name, SUM(te.hours) AS hours
FROM time_entries te
JOIN timekeepers tk ON tk.timekeeper_id = te.timekeeper_id
WHERE te.work_date >= DATEADD(month, -3, CAST(GETDATE() AS DATE))
GROUP BY tk.full_name
ORDER BY hours DESC;
