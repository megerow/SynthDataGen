-- question: Which keywords flag a message as possible fraud?
-- dialect: sqlite
-- proc: _sp_ChatBot_GetFraudKeywords
-- params: 
-- columns: Value
SELECT keyword AS Value FROM fraud_keywords ORDER BY keyword;
