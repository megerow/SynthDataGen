-- question: What fees and costs were billed per invoice for this client and matter?
-- dialect: sqlite
-- proc: _sp_Get_CreditMemoInfo
-- params: client_code, matter_code
-- columns: ClientCode, ClientName, AcctMgrName, CollectAttyName, CollectAttyNumber, MatterCode, InvoiceNumber, InvoiceDate, Costs, Fees
-- note: Fees and costs per invoice and matter, the base for a credit memo.
SELECT c.client_code AS ClientCode, c.client_name AS ClientName, am.full_name AS AcctMgrName,
       ca.full_name AS CollectAttyName, ca.employee_code AS CollectAttyNumber,
       m.matter_code AS MatterCode, i.invoice_number AS InvoiceNumber, i.invoice_date AS InvoiceDate,
       ROUND(SUM(CASE WHEN l.line_type = 'cost' THEN l.amount ELSE 0 END), 2) AS Costs,
       ROUND(SUM(CASE WHEN l.line_type = 'fee'  THEN l.amount ELSE 0 END), 2) AS Fees
FROM invoice_lines l
JOIN invoices i ON i.invoice_id = l.invoice_id
JOIN matters m ON m.matter_id = l.matter_id
JOIN clients c ON c.client_id = i.client_id
JOIN employees am ON am.employee_id = c.account_manager_id
JOIN employees ca ON ca.employee_id = c.collection_attorney_id
WHERE c.client_code = :client_code AND (:matter_code IS NULL OR m.matter_code = :matter_code)
GROUP BY i.invoice_id, m.matter_id
ORDER BY i.invoice_date DESC;
