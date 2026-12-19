-- question: Which offices have a name or code containing this text?
-- dialect: sqlite
-- proc: _sp_ChatBot_LookupOffice
-- params: text, user_email
-- columns: OfficeName, OfficeCode, OfficeVal
SELECT office_name AS OfficeName, office_code AS OfficeCode, office_name AS OfficeVal
FROM offices
WHERE office_name LIKE '%' || :text || '%' OR office_code LIKE '%' || :text || '%' OR city LIKE '%' || :text || '%'
ORDER BY office_name;
