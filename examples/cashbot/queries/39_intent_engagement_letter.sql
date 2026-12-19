-- question: Does this client have an approved engagement letter on file?
-- dialect: sqlite
-- proc: _sp_ChatBot_GetResultsByIntent_RAG (EngagementLetter)
-- params: client_code
-- columns: IsApproved, StatusText, SignedOn, NetDocsId
-- note: May be empty for a client with no letter on file.
-- may_be_empty: true
SELECT e.is_approved AS IsApproved, e.status_text AS StatusText, e.signed_on AS SignedOn,
       e.netdocs_document_id AS NetDocsId
FROM engagement_letters e JOIN clients c ON c.client_id = e.client_id
WHERE c.client_code = :client_code
ORDER BY e.engagement_letter_id;
