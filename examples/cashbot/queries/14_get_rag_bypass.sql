-- question: Which questions skip retrieval and go straight to a known intent?
-- dialect: sqlite
-- proc: _sp_ChatBot_GetRAGBypass
-- params: user_email
-- columns: Id, QuestionVal, UserIntent, UserIntentForLog, IsActive
SELECT rag_bypass_id AS Id, question_text AS QuestionVal, user_intent AS UserIntent,
       user_intent_for_log AS UserIntentForLog, is_active AS IsActive
FROM rag_bypass
WHERE (user_email IS NULL OR user_email = :user_email) AND is_active = 1;
