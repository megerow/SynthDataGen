-- question: How much unbilled time and cost does this client have?
-- dialect: sqlite
-- proc: _sp_ChatBot_GetResultsByIntent_RAG (accruals)
-- params: client_code
-- columns: ClientCode, ClientName, WIPFees, WIPCost, WIPFeesAndCost
-- note: Unbilled time and costs.
SELECT c.client_code AS ClientCode, c.client_name AS ClientName,
       ROUND(COALESCE((SELECT SUM(t.hours * t.rate) FROM time_entries t JOIN matters m ON m.matter_id = t.matter_id
                        WHERE m.client_id = c.client_id AND t.invoice_line_id IS NULL), 0), 2) AS WIPFees,
       ROUND(COALESCE((SELECT SUM(e.amount) FROM cost_entries e JOIN matters m ON m.matter_id = e.matter_id
                        WHERE m.client_id = c.client_id AND e.invoice_line_id IS NULL), 0), 2) AS WIPCost,
       ROUND(COALESCE((SELECT SUM(t.hours * t.rate) FROM time_entries t JOIN matters m ON m.matter_id = t.matter_id
                        WHERE m.client_id = c.client_id AND t.invoice_line_id IS NULL), 0)
           + COALESCE((SELECT SUM(e.amount) FROM cost_entries e JOIN matters m ON m.matter_id = e.matter_id
                        WHERE m.client_id = c.client_id AND e.invoice_line_id IS NULL), 0), 2) AS WIPFeesAndCost
FROM clients c WHERE c.client_code = :client_code;
