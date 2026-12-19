-- proc: _sp_ChatBot_GetEmailTemplates
-- params: 
-- columns: TemplateName, Body
SELECT template_name AS TemplateName, body AS Body FROM email_templates ORDER BY template_name;
