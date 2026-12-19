-- question: What are the details of these matters?
-- dialect: sqlite
-- proc: _sp_ChatBot_GetMatterUploadedData
-- params: matter_json
-- columns: MatterCode, MatterName, ClientCode, Status, OpenedOn, ClosedOn, ResponsibleAttorney, BillingAttorney, OriginatingAttorney, Office, Department
-- note: Matter details for a list of matter codes (JSON array), one column per selectable field.
SELECT m.matter_code AS MatterCode, m.matter_name AS MatterName, c.client_code AS ClientCode,
       m.status AS Status, m.opened_on AS OpenedOn, m.closed_on AS ClosedOn,
       (SELECT e.full_name FROM matter_attorneys a JOIN employees e ON e.employee_id = a.employee_id
         WHERE a.matter_id = m.matter_id AND a.role = 'responsible' LIMIT 1) AS ResponsibleAttorney,
       (SELECT e.full_name FROM matter_attorneys a JOIN employees e ON e.employee_id = a.employee_id
         WHERE a.matter_id = m.matter_id AND a.role = 'billing' LIMIT 1) AS BillingAttorney,
       (SELECT e.full_name FROM matter_attorneys a JOIN employees e ON e.employee_id = a.employee_id
         WHERE a.matter_id = m.matter_id AND a.role = 'originating' LIMIT 1) AS OriginatingAttorney,
       o.office_name AS Office, d.department_name AS Department
FROM json_each(:matter_json) j
JOIN matters m ON m.matter_code = j.value
JOIN clients c ON c.client_id = m.client_id
JOIN offices o ON o.office_id = m.office_id
JOIN departments d ON d.department_id = m.department_id;
