-- question: Which matters have a name or code containing this text, optionally for one client?
-- dialect: sqlite
-- proc: _sp_ChatBot_LookupMatter
-- params: text, client_code, user_email
-- columns: MatterCode, MatterName, MatterUno
-- note: Matters by name or code, optionally within one client.
SELECT m.matter_code AS MatterCode, m.matter_name AS MatterName, m.matter_id AS MatterUno
FROM matters m JOIN clients c ON c.client_id = m.client_id
WHERE (m.matter_name LIKE '%' || :text || '%' OR m.matter_code LIKE '%' || :text || '%')
  AND (:client_code IS NULL OR c.client_code = :client_code)
ORDER BY m.matter_code
LIMIT 20;
