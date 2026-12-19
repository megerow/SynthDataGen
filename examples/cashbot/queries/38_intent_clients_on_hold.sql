-- question: Which clients are on credit hold, and how much do they owe?
-- dialect: sqlite
-- proc: _sp_ChatBot_GetResultsByIntent_RAG (ClientType, red hold)
-- params: as_of
-- columns: ClientCode, ClientName, CreditStatus, TotalAR
SELECT c.client_code AS ClientCode, c.client_name AS ClientName, c.credit_status AS CreditStatus,
       ROUND(COALESCE(SUM(i.total_amount - i.paid_amount), 0), 2) AS TotalAR
FROM clients c LEFT JOIN invoices i ON i.client_id = c.client_id
WHERE c.credit_status = 'red_hold'
GROUP BY c.client_id
ORDER BY TotalAR DESC;
