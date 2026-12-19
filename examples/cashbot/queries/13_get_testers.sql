-- question: Who are the chatbot testers and when does their access run?
-- dialect: sqlite
-- proc: _sp_ChatBot_GetTesters
-- params: 
-- columns: UserEmailId, StartDate, EndDate
SELECT user_email AS UserEmailId, start_date AS StartDate, end_date AS EndDate
FROM testers ORDER BY tester_id;
