-- question: How many hours were worked on this matter each week, and by how many timekeepers?
-- dialect: sqlite
-- proc: _sp_ChatBot_GetWorkedHrsByMatter
-- params: matter_uno, start_date, end_date, user_email
-- columns: WorkDate, WorkedHrs, AttyCount, TotAttyCount
-- note: Hours and timekeepers per week (week starts Monday) for the project-hours chart.
SELECT date(t.work_date, '-' || ((CAST(strftime('%w', t.work_date) AS INTEGER) + 6) % 7) || ' days') AS WorkDate,
       ROUND(SUM(t.hours), 1) AS WorkedHrs,
       COUNT(DISTINCT t.employee_id) AS AttyCount,
       (SELECT COUNT(DISTINCT x.employee_id) FROM time_entries x
         WHERE x.matter_id = :matter_uno AND x.work_date BETWEEN :start_date AND :end_date) AS TotAttyCount
FROM time_entries t
WHERE t.matter_id = :matter_uno AND t.work_date BETWEEN :start_date AND :end_date
GROUP BY 1
ORDER BY 1;
