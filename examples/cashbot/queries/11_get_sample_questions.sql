-- question: What sample questions should the chatbot offer this user, for the client or matter in context?
-- dialect: sqlite
-- proc: _sp_ChatBot_GetSampleQuestions
-- params: user_email, client_code, matter_code
-- columns: ID, QuestionVal, DescriptionVal, SortOrder, TypeVal, KeywordsVal
-- note: General questions, plus client or matter questions when one is in context.
SELECT question_id AS ID, question_text AS QuestionVal, description_text AS DescriptionVal,
       sort_order AS SortOrder, type_name AS TypeVal, keywords_text AS KeywordsVal
FROM sample_questions
WHERE scope = 'general'
   OR (scope = 'client' AND :client_code IS NOT NULL AND :matter_code IS NULL)
   OR (scope = 'matter' AND :matter_code IS NOT NULL)
ORDER BY sort_order;
