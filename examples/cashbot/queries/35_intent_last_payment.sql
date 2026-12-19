-- question: When did this client last pay, and how much?
-- dialect: sqlite
-- proc: _sp_ChatBot_GetResultsByIntent_RAG (last payment)
-- params: client_code
-- columns: ClientCode, PaymentDate, Amount, Method
-- note: May be empty for a client that has never paid.
-- may_be_empty: true
SELECT c.client_code AS ClientCode, p.payment_date AS PaymentDate,
       ROUND(p.applied_amount + p.unapplied_amount, 2) AS Amount, p.payment_method AS Method
FROM payments p JOIN clients c ON c.client_id = p.client_id
WHERE c.client_code = :client_code
ORDER BY p.payment_date DESC
LIMIT 1;
