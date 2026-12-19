-- question: Does this user have access to this module?
-- dialect: sqlite
-- proc: _sp_ChatBot_CheckUserAccess
-- params: user_email, module_name
-- columns: HasAccess
-- note: One row, 0 when the user has no entry for the module.
SELECT COALESCE(MAX(has_access), 0) AS HasAccess
FROM user_access WHERE user_email = :user_email AND module_name = :module_name;
