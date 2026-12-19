-- question: What invoices has this client been sent, optionally for one matter?
-- dialect: sqlite
-- proc: _sp_ChatBot_GetResultsByIntent_RAG (InvoiceHistory)
-- params: client_code, matter_code
-- columns: InvoiceNumber, InvoiceDate, TotalAmount, PaidAmount, Currency
SELECT i.invoice_number AS InvoiceNumber, i.invoice_date AS InvoiceDate,
       ROUND(i.total_amount, 2) AS TotalAmount, ROUND(i.paid_amount, 2) AS PaidAmount, i.currency AS Currency
FROM invoices i JOIN clients c ON c.client_id = i.client_id
WHERE c.client_code = :client_code
  AND (:matter_code IS NULL OR EXISTS (
        SELECT 1 FROM invoice_lines l JOIN matters m ON m.matter_id = l.matter_id
        WHERE l.invoice_id = i.invoice_id AND m.matter_code = :matter_code))
ORDER BY i.invoice_date DESC;
