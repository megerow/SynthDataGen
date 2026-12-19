-- question: Which stored document holds this credit memo?
-- dialect: sqlite
-- proc: CreditMemoFileCopy (document id lookup, held in Cosmos in the real app)
-- params: credit_memo_number
-- columns: CreditMemoNumber, NetDocsId, UserEmail
SELECT cm.credit_memo_number AS CreditMemoNumber, cm.netdocs_document_id AS NetDocsId, d.user_email AS UserEmail
FROM credit_memos cm LEFT JOIN document_logs d ON d.credit_memo_number = cm.credit_memo_number
WHERE cm.credit_memo_number = :credit_memo_number;
