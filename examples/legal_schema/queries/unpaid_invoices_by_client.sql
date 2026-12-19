-- question: Which clients have issued or disputed invoices that are past due, and for how much?
-- dialect: tsql
-- note: Past due means due_on is before today; paid, draft and written-off invoices are left out.
SELECT c.client_number, c.name AS client_name, COUNT(*) AS invoices_past_due,
       SUM(i.total_amount) AS amount_past_due
FROM invoices i
JOIN clients c ON c.client_id = i.client_id
WHERE i.status IN ('issued', 'disputed') AND i.due_on < CAST(GETDATE() AS DATE)
GROUP BY c.client_number, c.name
ORDER BY amount_past_due DESC;
