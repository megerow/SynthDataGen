-- question: Which departments have a name or code containing this text?
-- dialect: sqlite
-- proc: _sp_ChatBot_LookupDept
-- params: text, user_email
-- columns: DepartmentName, DepartmentCode, DepartmentVal
SELECT department_name AS DepartmentName, department_code AS DepartmentCode,
       department_name AS DepartmentVal
FROM departments
WHERE department_name LIKE '%' || :text || '%' OR department_code LIKE '%' || :text || '%'
ORDER BY department_name;
