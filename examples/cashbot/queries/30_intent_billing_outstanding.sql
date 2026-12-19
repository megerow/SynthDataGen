-- question: Which invoices does this client still owe on, oldest first?
-- dialect: sqlite
-- proc: _sp_ChatBot_GetResultsByIntent_RAG (BillingOutstanding)
-- params: client_code, as_of
-- columns: InvoiceNumber, InvoiceDate, DueDate, TotalAmount, PaidAmount, OutstandingAmount, DaysOutstanding
-- note: Invoices with a balance, oldest first.
SELECT i.invoice_number AS InvoiceNumber, i.invoice_date AS InvoiceDate, i.due_date AS DueDate,
       ROUND(i.total_amount, 2) AS TotalAmount, ROUND(i.paid_amount, 2) AS PaidAmount,
       ROUND(i.total_amount - i.paid_amount, 2) AS OutstandingAmount,
       CAST(julianday(:as_of) - julianday(i.invoice_date) AS INTEGER) AS DaysOutstanding
FROM invoices i JOIN clients c ON c.client_id = i.client_id
WHERE c.client_code = :client_code AND i.total_amount > i.paid_amount
ORDER BY i.invoice_date;
