-- question: Do the amounts in this bulk payment file match what is outstanding on each invoice?
-- dialect: sqlite
-- proc: _sp_Get_DownloadedGooglePaymentDetails
-- params: payment_json
-- columns: InvoiceNumber, ClientCode, InvoiceTotal, PaidAmount, Outstanding, UploadedAmount, MatchesOutstanding
-- note: A bulk payment file (JSON array of invoice_number and amount) checked against what is outstanding.
SELECT i.invoice_number AS InvoiceNumber, c.client_code AS ClientCode,
       ROUND(i.total_amount, 2) AS InvoiceTotal, ROUND(i.paid_amount, 2) AS PaidAmount,
       ROUND(i.total_amount - i.paid_amount, 2) AS Outstanding,
       CAST(json_extract(p.value, '$.amount') AS REAL) AS UploadedAmount,
       CASE WHEN ABS((i.total_amount - i.paid_amount) - json_extract(p.value, '$.amount')) < 0.005 THEN 1 ELSE 0 END AS MatchesOutstanding
FROM json_each(:payment_json) p
JOIN invoices i ON i.invoice_number = json_extract(p.value, '$.invoice_number')
JOIN clients c ON c.client_id = i.client_id;
