-- question: What are this client's receivables, unbilled work, retainer balance and unapplied cash?
-- dialect: sqlite
-- proc: _sp_ChatBot_GetToolsInfo
-- params: client_code, user_email
-- columns: ClientCode, ClientName, CollectionAttorneyName, ClientAddress, ARFees, ARCost, ARFeesAndCost, WIPFees, WIPCost, WIPFeesAndCost, RetainerBalance, UnappliedBalance
-- note: Receivables, unbilled work, retainer and unapplied cash for one client.
WITH ar AS (
  SELECT l.client_id,
         SUM(CASE WHEN l.line_type = 'fee'  THEN l.amount - l.paid_amount ELSE 0 END) AS fees,
         SUM(CASE WHEN l.line_type = 'cost' THEN l.amount - l.paid_amount ELSE 0 END) AS costs
  FROM invoice_lines l GROUP BY l.client_id),
wip_fees AS (
  SELECT m.client_id, SUM(t.hours * t.rate) AS amount
  FROM time_entries t JOIN matters m ON m.matter_id = t.matter_id
  WHERE t.invoice_line_id IS NULL GROUP BY m.client_id),
wip_costs AS (
  SELECT m.client_id, SUM(e.amount) AS amount
  FROM cost_entries e JOIN matters m ON m.matter_id = e.matter_id
  WHERE e.invoice_line_id IS NULL GROUP BY m.client_id),
retainer AS (
  SELECT d.client_id, SUM(d.amount) - COALESCE(SUM(a.amount), 0) AS balance
  FROM retainer_deposits d LEFT JOIN retainer_applications a ON a.deposit_id = d.deposit_id
  GROUP BY d.client_id),
unapplied AS (
  SELECT client_id, SUM(unapplied_amount) AS balance FROM payments GROUP BY client_id)
SELECT c.client_code AS ClientCode, c.client_name AS ClientName, ca.full_name AS CollectionAttorneyName,
       c.address_line1 || ', ' || c.city || ' ' || c.postal_code || ', ' || c.country AS ClientAddress,
       ROUND(COALESCE(ar.fees, 0), 2) AS ARFees, ROUND(COALESCE(ar.costs, 0), 2) AS ARCost,
       ROUND(COALESCE(ar.fees, 0) + COALESCE(ar.costs, 0), 2) AS ARFeesAndCost,
       ROUND(COALESCE(wf.amount, 0), 2) AS WIPFees, ROUND(COALESCE(wc.amount, 0), 2) AS WIPCost,
       ROUND(COALESCE(wf.amount, 0) + COALESCE(wc.amount, 0), 2) AS WIPFeesAndCost,
       ROUND(COALESCE(r.balance, 0), 2) AS RetainerBalance, ROUND(COALESCE(u.balance, 0), 2) AS UnappliedBalance
FROM clients c
JOIN employees ca ON ca.employee_id = c.collection_attorney_id
LEFT JOIN ar ON ar.client_id = c.client_id
LEFT JOIN wip_fees wf ON wf.client_id = c.client_id
LEFT JOIN wip_costs wc ON wc.client_id = c.client_id
LEFT JOIN retainer r ON r.client_id = c.client_id
LEFT JOIN unapplied u ON u.client_id = c.client_id
WHERE c.client_code = :client_code;
