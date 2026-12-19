-- question: Suggest up to five clients matching what I am typing, with their status.
-- dialect: sqlite
-- proc: _sp_ChatBot_PromptLookupClient
-- params: text
-- columns: ClientCode, ClientName, ClientStatus
-- note: The autocomplete in the chat box: at most five rows with the client's status.
SELECT client_code AS ClientCode, client_name AS ClientName, status AS ClientStatus
FROM clients
WHERE client_name LIKE '%' || :text || '%' OR client_code LIKE '%' || :text || '%'
ORDER BY client_code
LIMIT 5;
