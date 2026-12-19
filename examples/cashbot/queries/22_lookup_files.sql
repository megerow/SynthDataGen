-- question: Where is the stored file for this invoice, and what e-mail goes with it?
-- dialect: sqlite
-- proc: _sp_ChatBot_LookupFiles
-- params: file_number_text, user_email, file_type
-- columns: BodyEmail, FromEmailID, ToEmailID, SubjectVal, ChatReplyMessage, FilePath, FileNumber
-- note: The stored file for an invoice (or its cost backup) and the e-mail to send it with.
SELECT 'Please find the attached ' || d.document_type || ' for ' || i.invoice_number || '.' AS BodyEmail,
       'cashbot@example.com' AS FromEmailID, :user_email AS ToEmailID,
       'Copy of ' || d.document_type || ' ' || i.invoice_number AS SubjectVal,
       'Alright! Emailed ' || d.document_type || ' ' || i.invoice_number || ' to ' || :user_email AS ChatReplyMessage,
       d.file_path AS FilePath, i.invoice_number AS FileNumber
FROM billing_documents d JOIN invoices i ON i.invoice_id = d.invoice_id
WHERE i.invoice_number = :file_number_text AND d.document_type = COALESCE(:file_type, 'invoice');
