-- question: What are this user's chatbot display settings?
-- dialect: sqlite
-- proc: _sp_ChatBot_GetUserPersonalization
-- params: user_email
-- columns: UserEmailID, IsPreviouslyAskedQVisible, IsAllowedChatEntry
SELECT user_email AS UserEmailID, is_previously_asked_visible AS IsPreviouslyAskedQVisible,
       is_allowed_chat_entry AS IsAllowedChatEntry
FROM user_personalization WHERE user_email = :user_email;
