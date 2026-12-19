-- proc: _sp_Chatbot_GetLookupData
-- params: category_name
-- columns: Body
SELECT body AS Body FROM lookup_data WHERE category_name = :category_name;
