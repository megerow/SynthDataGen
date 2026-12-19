-- question: Which timekeepers have a name or code containing this text?
-- dialect: sqlite
-- proc: _sp_ChatBot_LookupTimekeeper
-- params: text, user_email
-- columns: EmployeeName, EmployeeCode, EmployeeVal
SELECT full_name AS EmployeeName, employee_code AS EmployeeCode,
       full_name || ' (' || employee_code || ')' AS EmployeeVal
FROM employees
WHERE full_name LIKE '%' || :text || '%' OR employee_code LIKE '%' || :text || '%'
ORDER BY employee_code
LIMIT 20;
