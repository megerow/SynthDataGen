-- question: How many hours were worked on each matter, by attorney, department, office or position?
-- dialect: sqlite
-- proc: _sp_ChatBot_GetResultsByIntent_RAG (hours worked)
-- params: start_date, end_date, employee_code, dept_code, office_code, position_name
-- columns: MatterCode, MatterName, TotalHours, Timekeepers
-- note: Hours by matter, filtered by attorney, department, office or position.
SELECT m.matter_code AS MatterCode, m.matter_name AS MatterName,
       ROUND(SUM(t.hours), 1) AS TotalHours, COUNT(DISTINCT t.employee_id) AS Timekeepers
FROM time_entries t
JOIN matters m ON m.matter_id = t.matter_id
JOIN employees e ON e.employee_id = t.employee_id
JOIN positions p ON p.position_id = e.position_id
JOIN departments d ON d.department_id = m.department_id
JOIN offices o ON o.office_id = m.office_id
WHERE t.work_date BETWEEN :start_date AND :end_date
  AND (:employee_code IS NULL OR e.employee_code = :employee_code)
  AND (:dept_code IS NULL OR d.department_code = :dept_code)
  AND (:office_code IS NULL OR o.office_code = :office_code)
  AND (:position_name IS NULL OR p.position_name = :position_name)
GROUP BY m.matter_id
ORDER BY TotalHours DESC
LIMIT 20;
