-- question: What keywords does the chatbot recognise?
-- dialect: sqlite
-- proc: _sp_ChatBot_GetKeywords
-- params: 
-- columns: Keyword
SELECT keyword AS Keyword FROM chatbot_keywords ORDER BY keyword;
