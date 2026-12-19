-- question: Which clients have a name or code containing this text?
-- dialect: sqlite
-- proc: _sp_ChatBot_LookupClient
-- params: text, user_email
-- columns: ClientCode, ClientName, ClientUno
-- note: Clients whose name or code contains the text.
SELECT client_code AS ClientCode, client_name AS ClientName, client_id AS ClientUno
FROM clients
WHERE client_name LIKE '%' || :text || '%' OR client_code LIKE '%' || :text || '%'
ORDER BY client_code
LIMIT 20;
