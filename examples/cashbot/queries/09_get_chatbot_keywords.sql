-- question: What are the chatbot's own trigger keywords?
-- dialect: sqlite
-- proc: _sp_ChatBot_GetChatBot_Keywords
-- params: 
-- columns: Value
SELECT keyword AS Value FROM chatbot_keywords ORDER BY keyword;
