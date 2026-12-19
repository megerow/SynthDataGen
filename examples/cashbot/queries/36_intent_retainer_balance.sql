-- question: What is this client's retainer balance?
-- dialect: sqlite
-- proc: _sp_ChatBot_GetResultsByIntent_RAG (retainer balance)
-- params: client_code
-- columns: ClientCode, RetainerBalance, LastTransactionDate
SELECT c.client_code AS ClientCode,
       ROUND(COALESCE(SUM(d.amount), 0) - COALESCE(SUM(a.amount), 0), 2) AS RetainerBalance,
       MAX(d.deposit_date) AS LastTransactionDate
FROM clients c
LEFT JOIN retainer_deposits d ON d.client_id = c.client_id
LEFT JOIN retainer_applications a ON a.deposit_id = d.deposit_id
WHERE c.client_code = :client_code
GROUP BY c.client_id;
