-- question: What figures does a statement of account or collection letter for this client need?
-- dialect: sqlite
-- proc: _sp_ChatBot_GetResultsByIntent_RAG (SOA, collection and reminder templates)
-- params: client_code, as_of
-- columns: ClientCode, ClientName, TotalAR, TotalARPast30, LastPaymentDateClient, TranchPaymentLink, AccountManagerName, EmailID, ConfidentialVerbiage
-- note: The figures a statement or collection letter needs.
SELECT c.client_code AS ClientCode, c.client_name AS ClientName,
       ROUND(COALESCE(SUM(i.total_amount - i.paid_amount), 0), 2) AS TotalAR,
       ROUND(COALESCE(SUM(CASE WHEN julianday(:as_of) - julianday(i.invoice_date) > 30
                               THEN i.total_amount - i.paid_amount ELSE 0 END), 0), 2) AS TotalARPast30,
       (SELECT MAX(p.payment_date) FROM payments p WHERE p.client_id = c.client_id) AS LastPaymentDateClient,
       c.tranche_payment_link AS TranchPaymentLink, am.full_name AS AccountManagerName,
       (SELECT group_concat(k.email, ';') FROM client_contacts k
         WHERE k.client_id = c.client_id AND k.contact_role = 'billing' AND k.email IS NOT NULL) AS EmailID,
       (SELECT body FROM lookup_data WHERE category_name = 'ConfidentialVerbiage') AS ConfidentialVerbiage
FROM clients c
JOIN employees am ON am.employee_id = c.account_manager_id
LEFT JOIN invoices i ON i.client_id = c.client_id
WHERE c.client_code = :client_code
GROUP BY c.client_id;
