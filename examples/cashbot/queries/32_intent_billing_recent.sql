-- question: What are this client's most recent invoices?
-- dialect: sqlite
-- proc: _sp_ChatBot_GetResultsByIntent_RAG (BillingRecent)
-- params: client_code
-- columns: InvoiceNumber, InvoiceDate, TotalAmount, OutstandingAmount
SELECT i.invoice_number AS InvoiceNumber, i.invoice_date AS InvoiceDate,
       ROUND(i.total_amount, 2) AS TotalAmount, ROUND(i.total_amount - i.paid_amount, 2) AS OutstandingAmount
FROM invoices i JOIN clients c ON c.client_id = i.client_id
WHERE c.client_code = :client_code
ORDER BY i.invoice_date DESC
LIMIT 5;
