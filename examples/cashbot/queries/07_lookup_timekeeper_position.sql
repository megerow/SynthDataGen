-- question: Which timekeeper positions match this text?
-- dialect: sqlite
-- proc: _sp_ChatBot_LookupTimekeeperPosition
-- params: text, user_email
-- columns: TkprPosition, TkprPositionVal
SELECT position_name AS TkprPosition, position_name AS TkprPositionVal
FROM positions
WHERE position_name LIKE '%' || :text || '%'
ORDER BY sort_order;
