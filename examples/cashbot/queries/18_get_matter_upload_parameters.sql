-- question: Which matter fields can be chosen for an upload?
-- dialect: sqlite
-- proc: _sp_ChatBot_GetMatterUploadParameters
-- params: 
-- columns: ID, FieldName
SELECT field_id AS ID, field_name AS FieldName FROM matter_upload_fields ORDER BY field_id;
