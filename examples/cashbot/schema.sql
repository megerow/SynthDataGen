-- Fictional schema for the CashBot example project.
-- Invented for SynthDataGen. It is NOT the real CashBot database and copies nothing from it: the
-- tables are designed so that everything the chatbot's stored procedures return (client, matter and
-- attorney look-ups, billing, collections, hours, templates, per-user settings) can be produced from
-- them. See docs/specs/cashbot-example/DESIGN.md and README.md in this folder.
-- Keys are explicit values (no IDENTITY) so generated rows load without IDENTITY_INSERT.
-- Derived figures (outstanding balance, aging, WIP, retainer balance) are not stored; the reference
-- queries in queries/ compute them from the facts below.

-- ===== Organisation ================================================================================

CREATE TABLE offices (
    office_id    INT           NOT NULL,
    office_code  VARCHAR(6)    NOT NULL,
    office_name  NVARCHAR(100) NOT NULL,
    city         NVARCHAR(100) NOT NULL,
    country      CHAR(2)       NOT NULL,
    CONSTRAINT pk_offices PRIMARY KEY (office_id),
    CONSTRAINT uq_offices_code UNIQUE (office_code),
    CONSTRAINT uq_offices_name UNIQUE (office_name)
);

CREATE TABLE departments (
    department_id    INT           NOT NULL,
    department_code  VARCHAR(8)    NOT NULL,
    department_name  NVARCHAR(100) NOT NULL,
    CONSTRAINT pk_departments PRIMARY KEY (department_id),
    CONSTRAINT uq_departments_code UNIQUE (department_code),
    CONSTRAINT uq_departments_name UNIQUE (department_name)
);

CREATE TABLE positions (
    position_id    INT         NOT NULL,
    position_name  VARCHAR(40) NOT NULL,
    sort_order     INT         NOT NULL,
    CONSTRAINT pk_positions PRIMARY KEY (position_id),
    CONSTRAINT uq_positions_name UNIQUE (position_name)
);

CREATE TABLE employees (
    employee_id    INT           NOT NULL,
    employee_code  VARCHAR(10)   NOT NULL,
    full_name      NVARCHAR(150) NOT NULL,
    email          VARCHAR(254)  NOT NULL,
    position_id    INT           NOT NULL,
    office_id      INT           NOT NULL,
    department_id  INT           NOT NULL,
    hired_on       DATE          NOT NULL,
    left_on        DATE          NULL,
    is_active      BIT           NOT NULL,
    CONSTRAINT pk_employees PRIMARY KEY (employee_id),
    CONSTRAINT uq_employees_code UNIQUE (employee_code),
    CONSTRAINT uq_employees_email UNIQUE (email),
    CONSTRAINT fk_employees_position FOREIGN KEY (position_id) REFERENCES positions (position_id),
    CONSTRAINT fk_employees_office FOREIGN KEY (office_id) REFERENCES offices (office_id),
    CONSTRAINT fk_employees_department FOREIGN KEY (department_id)
        REFERENCES departments (department_id),
    CONSTRAINT ck_employees_dates CHECK (left_on IS NULL OR left_on >= hired_on)
);

-- ===== Clients and matters =========================================================================

CREATE TABLE clients (
    client_id              INT            NOT NULL,
    client_code            VARCHAR(12)    NOT NULL,
    client_name            NVARCHAR(200)  NOT NULL,
    status                 VARCHAR(20)    NOT NULL,
    credit_status          VARCHAR(20)    NOT NULL,
    client_type            VARCHAR(30)    NOT NULL,
    address_line1          NVARCHAR(200)  NOT NULL,
    city                   NVARCHAR(100)  NOT NULL,
    state_region           VARCHAR(40)    NULL,
    postal_code            VARCHAR(20)    NOT NULL,
    country                CHAR(2)        NOT NULL,
    account_manager_id     INT            NOT NULL,
    collection_attorney_id INT            NOT NULL,
    tranche_payment_link   VARCHAR(300)   NULL,
    opened_on              DATE           NOT NULL,
    closed_on              DATE           NULL,
    CONSTRAINT pk_clients PRIMARY KEY (client_id),
    CONSTRAINT uq_clients_code UNIQUE (client_code),
    CONSTRAINT fk_clients_acct_mgr FOREIGN KEY (account_manager_id) REFERENCES employees (employee_id),
    CONSTRAINT fk_clients_collect_atty FOREIGN KEY (collection_attorney_id)
        REFERENCES employees (employee_id),
    CONSTRAINT ck_clients_status CHECK (status IN ('active', 'inactive', 'closed')),
    CONSTRAINT ck_clients_credit CHECK (credit_status IN ('normal', 'yellow_hold', 'red_hold')),
    CONSTRAINT ck_clients_dates CHECK (closed_on IS NULL OR closed_on >= opened_on)
);

CREATE TABLE client_contacts (
    contact_id    INT           NOT NULL,
    client_id     INT           NOT NULL,
    full_name     NVARCHAR(150) NOT NULL,
    email         VARCHAR(254)  NULL,
    phone         VARCHAR(30)   NULL,
    contact_role  VARCHAR(20)   NOT NULL,
    is_primary    BIT           NOT NULL,
    CONSTRAINT pk_client_contacts PRIMARY KEY (contact_id),
    CONSTRAINT fk_client_contacts_client FOREIGN KEY (client_id) REFERENCES clients (client_id),
    CONSTRAINT ck_client_contacts_role CHECK (contact_role IN ('billing', 'legal', 'executive'))
);

CREATE TABLE matters (
    matter_id       INT           NOT NULL,
    client_id       INT           NOT NULL,
    matter_code     VARCHAR(20)   NOT NULL,
    matter_name     NVARCHAR(300) NOT NULL,
    status          VARCHAR(20)   NOT NULL,
    fee_arrangement VARCHAR(20)   NOT NULL,
    department_id   INT           NOT NULL,
    office_id       INT           NOT NULL,
    opened_on       DATE          NOT NULL,
    closed_on       DATE          NULL,
    CONSTRAINT pk_matters PRIMARY KEY (matter_id),
    CONSTRAINT uq_matters_code UNIQUE (matter_code),
    CONSTRAINT fk_matters_client FOREIGN KEY (client_id) REFERENCES clients (client_id),
    CONSTRAINT fk_matters_department FOREIGN KEY (department_id)
        REFERENCES departments (department_id),
    CONSTRAINT fk_matters_office FOREIGN KEY (office_id) REFERENCES offices (office_id),
    CONSTRAINT ck_matters_status CHECK (status IN ('open', 'closed', 'archived')),
    CONSTRAINT ck_matters_fee CHECK (fee_arrangement IN ('hourly', 'fixed', 'capped', 'contingent')),
    CONSTRAINT ck_matters_dates CHECK (closed_on IS NULL OR closed_on >= opened_on)
);

CREATE TABLE matter_attorneys (
    matter_id    INT         NOT NULL,
    employee_id  INT         NOT NULL,
    role         VARCHAR(20) NOT NULL,
    assigned_on  DATE        NOT NULL,
    CONSTRAINT pk_matter_attorneys PRIMARY KEY (matter_id, employee_id),
    CONSTRAINT fk_ma_matter FOREIGN KEY (matter_id) REFERENCES matters (matter_id),
    CONSTRAINT fk_ma_employee FOREIGN KEY (employee_id) REFERENCES employees (employee_id),
    CONSTRAINT ck_ma_role CHECK (role IN ('originating', 'billing', 'responsible', 'working'))
);

-- ===== Billing (invoices first: work entries point at the lines that billed them) ===================

CREATE TABLE invoices (
    invoice_id      INT            NOT NULL,
    invoice_number  VARCHAR(20)    NOT NULL,
    client_id       INT            NOT NULL,
    invoice_date    DATE           NOT NULL,
    due_date        DATE           NOT NULL,
    currency        CHAR(3)        NOT NULL,
    total_amount    DECIMAL(14, 2) NOT NULL,
    paid_amount     DECIMAL(14, 2) NOT NULL,
    CONSTRAINT pk_invoices PRIMARY KEY (invoice_id),
    CONSTRAINT uq_invoices_number UNIQUE (invoice_number),
    CONSTRAINT fk_invoices_client FOREIGN KEY (client_id) REFERENCES clients (client_id),
    CONSTRAINT ck_invoices_dates CHECK (due_date >= invoice_date),
    CONSTRAINT ck_invoices_currency CHECK (currency IN ('USD', 'EUR', 'GBP'))
);

CREATE TABLE invoice_lines (
    invoice_line_id  INT            NOT NULL,
    invoice_id       INT            NOT NULL,
    client_id        INT            NOT NULL,
    matter_id        INT            NOT NULL,
    line_type        VARCHAR(10)    NOT NULL,
    posted_on        DATE           NOT NULL,
    description      NVARCHAR(500)  NULL,
    amount           DECIMAL(14, 2) NOT NULL,
    paid_amount      DECIMAL(14, 2) NOT NULL,
    CONSTRAINT pk_invoice_lines PRIMARY KEY (invoice_line_id),
    CONSTRAINT fk_il_invoice FOREIGN KEY (invoice_id) REFERENCES invoices (invoice_id),
    CONSTRAINT fk_il_client FOREIGN KEY (client_id) REFERENCES clients (client_id),
    CONSTRAINT fk_il_matter FOREIGN KEY (matter_id) REFERENCES matters (matter_id),
    CONSTRAINT ck_il_type CHECK (line_type IN ('fee', 'cost')),
    CONSTRAINT ck_il_amount CHECK (amount > 0)
);

CREATE TABLE billing_documents (
    document_id    INT           NOT NULL,
    invoice_id     INT           NOT NULL,
    document_type  VARCHAR(12)   NOT NULL,
    file_name      NVARCHAR(200) NOT NULL,
    file_path      NVARCHAR(400) NOT NULL,
    created_on     DATE          NOT NULL,
    CONSTRAINT pk_billing_documents PRIMARY KEY (document_id),
    CONSTRAINT fk_bd_invoice FOREIGN KEY (invoice_id) REFERENCES invoices (invoice_id),
    CONSTRAINT ck_bd_type CHECK (document_type IN ('invoice', 'cost_backup'))
);

-- ===== Work =========================================================================================

CREATE TABLE time_entries (
    time_entry_id    INT            NOT NULL,
    matter_id        INT            NOT NULL,
    employee_id      INT            NOT NULL,
    work_date        DATE           NOT NULL,
    hours            DECIMAL(5, 2)  NOT NULL,
    rate             DECIMAL(10, 2) NOT NULL,
    narrative        NVARCHAR(1000) NULL,
    invoice_line_id  INT            NULL,
    CONSTRAINT pk_time_entries PRIMARY KEY (time_entry_id),
    CONSTRAINT fk_te_assignment FOREIGN KEY (matter_id, employee_id)
        REFERENCES matter_attorneys (matter_id, employee_id),
    CONSTRAINT fk_te_line FOREIGN KEY (invoice_line_id) REFERENCES invoice_lines (invoice_line_id),
    CONSTRAINT ck_te_hours CHECK (hours > 0 AND hours <= 24),
    CONSTRAINT ck_te_rate CHECK (rate > 0)
);

CREATE TABLE cost_entries (
    cost_entry_id    INT            NOT NULL,
    matter_id        INT            NOT NULL,
    cost_date        DATE           NOT NULL,
    cost_type        VARCHAR(30)    NOT NULL,
    description      NVARCHAR(300)  NULL,
    amount           DECIMAL(12, 2) NOT NULL,
    invoice_line_id  INT            NULL,
    CONSTRAINT pk_cost_entries PRIMARY KEY (cost_entry_id),
    CONSTRAINT fk_ce_matter FOREIGN KEY (matter_id) REFERENCES matters (matter_id),
    CONSTRAINT fk_ce_line FOREIGN KEY (invoice_line_id) REFERENCES invoice_lines (invoice_line_id),
    CONSTRAINT ck_ce_amount CHECK (amount > 0)
);

-- ===== Cash =========================================================================================

CREATE TABLE payments (
    payment_id        INT            NOT NULL,
    client_id         INT            NOT NULL,
    payment_date      DATE           NOT NULL,
    payment_method    VARCHAR(20)    NOT NULL,
    reference_number  VARCHAR(30)    NOT NULL,
    applied_amount    DECIMAL(14, 2) NOT NULL,
    unapplied_amount  DECIMAL(14, 2) NOT NULL,
    CONSTRAINT pk_payments PRIMARY KEY (payment_id),
    CONSTRAINT uq_payments_reference UNIQUE (reference_number),
    CONSTRAINT fk_payments_client FOREIGN KEY (client_id) REFERENCES clients (client_id),
    CONSTRAINT ck_payments_method CHECK (payment_method IN ('wire', 'check', 'ach', 'card')),
    CONSTRAINT ck_payments_unapplied CHECK (unapplied_amount >= 0)
);

-- A payment is applied to individual invoice lines, at most once per line and never for more than the
-- line's amount, so an invoice can be paid in part and nothing is ever overpaid.
CREATE TABLE payment_allocations (
    allocation_id    INT            NOT NULL,
    payment_id       INT            NOT NULL,
    invoice_line_id  INT            NOT NULL,
    applied_amount   DECIMAL(14, 2) NOT NULL,
    CONSTRAINT pk_payment_allocations PRIMARY KEY (allocation_id),
    CONSTRAINT uq_pa_line UNIQUE (invoice_line_id),
    CONSTRAINT fk_pa_payment FOREIGN KEY (payment_id) REFERENCES payments (payment_id),
    CONSTRAINT fk_pa_line FOREIGN KEY (invoice_line_id) REFERENCES invoice_lines (invoice_line_id),
    CONSTRAINT ck_pa_amount CHECK (applied_amount > 0)
);

-- Money a client has deposited as a retainer, and what has been done with each deposit. An application draws on
-- one deposit, at most once and never for more than that deposit, so a retainer balance
-- (deposits - applications) is never negative.
CREATE TABLE retainer_deposits (
    deposit_id    INT            NOT NULL,
    client_id     INT            NOT NULL,
    deposit_date  DATE           NOT NULL,
    amount        DECIMAL(14, 2) NOT NULL,
    CONSTRAINT pk_retainer_deposits PRIMARY KEY (deposit_id),
    CONSTRAINT fk_rd_client FOREIGN KEY (client_id) REFERENCES clients (client_id),
    CONSTRAINT ck_rd_amount CHECK (amount > 0)
);

CREATE TABLE retainer_applications (
    application_id    INT            NOT NULL,
    deposit_id        INT            NOT NULL,
    application_type  VARCHAR(10)    NOT NULL,
    applied_on        DATE           NOT NULL,
    amount            DECIMAL(14, 2) NOT NULL,
    CONSTRAINT pk_retainer_applications PRIMARY KEY (application_id),
    CONSTRAINT uq_ra_deposit UNIQUE (deposit_id),
    CONSTRAINT fk_ra_deposit FOREIGN KEY (deposit_id) REFERENCES retainer_deposits (deposit_id),
    CONSTRAINT ck_ra_type CHECK (application_type IN ('applied', 'refund')),
    CONSTRAINT ck_ra_amount CHECK (amount > 0)
);

CREATE TABLE credit_memos (
    credit_memo_id         INT            NOT NULL,
    credit_memo_number     VARCHAR(20)    NOT NULL,
    invoice_id             INT            NOT NULL,
    client_id              INT            NOT NULL,
    matter_id              INT            NOT NULL,
    memo_date              DATE           NOT NULL,
    fees_amount            DECIMAL(14, 2) NOT NULL,
    costs_amount           DECIMAL(14, 2) NOT NULL,
    reason                 NVARCHAR(300)  NULL,
    netdocs_document_id    VARCHAR(40)    NULL,
    CONSTRAINT pk_credit_memos PRIMARY KEY (credit_memo_id),
    CONSTRAINT uq_credit_memos_number UNIQUE (credit_memo_number),
    CONSTRAINT fk_cm_invoice FOREIGN KEY (invoice_id) REFERENCES invoices (invoice_id),
    CONSTRAINT fk_cm_client FOREIGN KEY (client_id) REFERENCES clients (client_id),
    CONSTRAINT fk_cm_matter FOREIGN KEY (matter_id) REFERENCES matters (matter_id)
);

CREATE TABLE write_offs (
    write_off_id          INT            NOT NULL,
    invoice_id            INT            NOT NULL,
    client_id             INT            NOT NULL,
    write_off_date        DATE           NOT NULL,
    amount                DECIMAL(14, 2) NOT NULL,
    reason                NVARCHAR(300)  NULL,
    approved_by_employee_id INT          NOT NULL,
    CONSTRAINT pk_write_offs PRIMARY KEY (write_off_id),
    CONSTRAINT fk_wo_invoice FOREIGN KEY (invoice_id) REFERENCES invoices (invoice_id),
    CONSTRAINT fk_wo_client FOREIGN KEY (client_id) REFERENCES clients (client_id),
    CONSTRAINT fk_wo_approver FOREIGN KEY (approved_by_employee_id) REFERENCES employees (employee_id),
    CONSTRAINT ck_wo_amount CHECK (amount > 0)
);

-- ===== Documents (a stand-in for the document-management system) ====================================

CREATE TABLE netdocs_documents (
    document_id    VARCHAR(40)   NOT NULL,
    client_id      INT           NOT NULL,
    document_type  VARCHAR(30)   NOT NULL,
    document_name  NVARCHAR(200) NOT NULL,
    created_on     DATE          NOT NULL,
    CONSTRAINT pk_netdocs_documents PRIMARY KEY (document_id),
    CONSTRAINT fk_nd_client FOREIGN KEY (client_id) REFERENCES clients (client_id),
    CONSTRAINT ck_nd_type CHECK (document_type IN
        ('engagement_letter', 'credit_memo', 'statement', 'other'))
);

CREATE TABLE engagement_letters (
    engagement_letter_id  INT           NOT NULL,
    client_id             INT           NOT NULL,
    is_approved           BIT           NOT NULL,
    status_text           NVARCHAR(200) NOT NULL,
    signed_on             DATE          NULL,
    netdocs_document_id   VARCHAR(40)   NULL,
    CONSTRAINT pk_engagement_letters PRIMARY KEY (engagement_letter_id),
    CONSTRAINT fk_el_client FOREIGN KEY (client_id) REFERENCES clients (client_id)
);

-- ===== Templates and named text =====================================================================

CREATE TABLE email_templates (
    template_id    INT            NOT NULL,
    template_name  VARCHAR(60)    NOT NULL,
    body           NVARCHAR(4000) NOT NULL,
    CONSTRAINT pk_email_templates PRIMARY KEY (template_id),
    CONSTRAINT uq_email_templates_name UNIQUE (template_name)
);

CREATE TABLE lookup_data (
    lookup_id      INT            NOT NULL,
    category_name  VARCHAR(60)    NOT NULL,
    body           NVARCHAR(4000) NOT NULL,
    CONSTRAINT pk_lookup_data PRIMARY KEY (lookup_id),
    CONSTRAINT uq_lookup_data_category UNIQUE (category_name)
);

-- ===== Chatbot settings and curated lists ===========================================================

CREATE TABLE chatbot_keywords (
    keyword_id  INT         NOT NULL,
    keyword     VARCHAR(60) NOT NULL,
    CONSTRAINT pk_chatbot_keywords PRIMARY KEY (keyword_id),
    CONSTRAINT uq_chatbot_keywords UNIQUE (keyword)
);

CREATE TABLE fraud_keywords (
    fraud_keyword_id  INT         NOT NULL,
    keyword           VARCHAR(60) NOT NULL,
    CONSTRAINT pk_fraud_keywords PRIMARY KEY (fraud_keyword_id),
    CONSTRAINT uq_fraud_keywords UNIQUE (keyword)
);

CREATE TABLE sample_question_types (
    type_id     INT         NOT NULL,
    type_name   VARCHAR(40) NOT NULL,
    sort_order  INT         NOT NULL,
    CONSTRAINT pk_sample_question_types PRIMARY KEY (type_id),
    CONSTRAINT uq_sample_question_types UNIQUE (type_name)
);

CREATE TABLE sample_questions (
    question_id       INT           NOT NULL,
    question_text     NVARCHAR(400) NOT NULL,
    description_text  NVARCHAR(200) NOT NULL,
    type_name         VARCHAR(40)   NOT NULL,
    sort_order        INT           NOT NULL,
    keywords_text     VARCHAR(200)  NOT NULL,
    scope             VARCHAR(10)   NOT NULL,
    CONSTRAINT pk_sample_questions PRIMARY KEY (question_id),
    CONSTRAINT ck_sample_questions_scope CHECK (scope IN ('general', 'client', 'matter'))
);

CREATE TABLE user_personalization (
    user_email                  VARCHAR(254) NOT NULL,
    is_previously_asked_visible BIT          NOT NULL,
    is_allowed_chat_entry       BIT          NOT NULL,
    CONSTRAINT pk_user_personalization PRIMARY KEY (user_email)
);

CREATE TABLE testers (
    tester_id   INT          NOT NULL,
    user_email  VARCHAR(254) NOT NULL,
    start_date  DATE         NOT NULL,
    end_date    DATE         NOT NULL,
    CONSTRAINT pk_testers PRIMARY KEY (tester_id),
    CONSTRAINT ck_testers_dates CHECK (end_date >= start_date)
);

CREATE TABLE rag_bypass (
    rag_bypass_id       INT           NOT NULL,
    user_email          VARCHAR(254)  NULL,
    question_text       NVARCHAR(200) NOT NULL,
    user_intent         VARCHAR(60)   NOT NULL,
    user_intent_for_log VARCHAR(60)   NOT NULL,
    is_active           BIT           NOT NULL,
    CONSTRAINT pk_rag_bypass PRIMARY KEY (rag_bypass_id)
);

CREATE TABLE user_access (
    user_email   VARCHAR(254) NOT NULL,
    module_name  VARCHAR(40)  NOT NULL,
    has_access   BIT          NOT NULL,
    CONSTRAINT pk_user_access PRIMARY KEY (user_email, module_name)
);

CREATE TABLE matter_upload_fields (
    field_id    INT         NOT NULL,
    field_name  VARCHAR(60) NOT NULL,
    CONSTRAINT pk_matter_upload_fields PRIMARY KEY (field_id),
    CONSTRAINT uq_matter_upload_fields UNIQUE (field_name)
);

CREATE TABLE chatbot_intents (
    intent_id     INT           NOT NULL,
    intent_name   VARCHAR(60)   NOT NULL,
    description   NVARCHAR(300) NOT NULL,
    sends_email   BIT           NOT NULL,
    CONSTRAINT pk_chatbot_intents PRIMARY KEY (intent_id),
    CONSTRAINT uq_chatbot_intents_name UNIQUE (intent_name)
);

-- ===== Cosmos-shaped (flat versions of items CashBot keeps in Cosmos DB) ============================

CREATE TABLE query_logs (
    log_id                  VARCHAR(36)   NOT NULL,
    activity_id             VARCHAR(40)   NOT NULL,
    user_email              VARCHAR(254)  NOT NULL,
    user_text               NVARCHAR(500) NOT NULL,
    intent_name             VARCHAR(60)   NOT NULL,
    entities_text           NVARCHAR(500) NULL,
    selected_client_codes   VARCHAR(200)  NULL,
    selected_matter_code    VARCHAR(20)   NULL,
    selected_employee_code  VARCHAR(10)   NULL,
    selected_dept_code      VARCHAR(8)    NULL,
    selected_office_code    VARCHAR(6)    NULL,
    selected_position_name  VARCHAR(40)   NULL,
    log_time                DATETIME2     NOT NULL,
    is_helpful              BIT           NULL,
    is_starred              BIT           NOT NULL,
    thumbs_down_reason      NVARCHAR(256) NULL,
    response_text           NVARCHAR(1500) NULL,
    is_rag_bypass           BIT           NOT NULL,
    CONSTRAINT pk_query_logs PRIMARY KEY (log_id)
);

CREATE TABLE document_logs (
    document_log_id     VARCHAR(36)   NOT NULL,
    credit_memo_number  VARCHAR(20)   NOT NULL,
    user_email          VARCHAR(254)  NOT NULL,
    user_name           NVARCHAR(150) NOT NULL,
    file_id             VARCHAR(40)   NOT NULL,
    CONSTRAINT pk_document_logs PRIMARY KEY (document_log_id)
);

CREATE TABLE promissory_note_values (
    pn_id                VARCHAR(36)   NOT NULL,
    client_code          VARCHAR(12)   NOT NULL,
    client_name          NVARCHAR(200) NOT NULL,
    interest_rate        DECIMAL(6, 3) NOT NULL,
    post_interest_rate   DECIMAL(6, 3) NOT NULL,
    log_time             DATETIME2     NOT NULL,
    created_by           VARCHAR(254)  NOT NULL,
    from_date            DATE          NOT NULL,
    to_date              DATE          NOT NULL,
    mature_date          DATE          NOT NULL,
    notes                NVARCHAR(500) NULL,
    action               VARCHAR(20)   NOT NULL,
    CONSTRAINT pk_promissory_note_values PRIMARY KEY (pn_id),
    CONSTRAINT ck_pnv_action CHECK (action IN ('email', 'excel')),
    CONSTRAINT ck_pnv_dates CHECK (to_date >= from_date AND mature_date >= to_date)
);

CREATE TABLE promissory_note_lines (
    line_id           INT            NOT NULL,
    pn_id             VARCHAR(36)    NOT NULL,
    line_date         DATE           NOT NULL,
    begin_balance     DECIMAL(14, 2) NOT NULL,
    interest          DECIMAL(14, 2) NOT NULL,
    payment           DECIMAL(14, 2) NOT NULL,
    end_balance       DECIMAL(14, 2) NOT NULL,
    unpaid_interest   DECIMAL(14, 2) NOT NULL,
    total             DECIMAL(14, 2) NOT NULL,
    CONSTRAINT pk_promissory_note_lines PRIMARY KEY (line_id),
    CONSTRAINT fk_pnl_note FOREIGN KEY (pn_id) REFERENCES promissory_note_values (pn_id)
);

CREATE TABLE interest_rates (
    interest_rate_id    INT         NOT NULL,
    interest_rate_from  VARCHAR(20) NOT NULL,
    interest_rate_to    VARCHAR(20) NOT NULL,
    CONSTRAINT pk_interest_rates PRIMARY KEY (interest_rate_id)
);

CREATE TABLE bot_error_logs (
    error_id         VARCHAR(36)   NOT NULL,
    user_id          VARCHAR(254)  NOT NULL,
    conversation_id  VARCHAR(36)   NOT NULL,
    activity_text    NVARCHAR(500) NULL,
    channel          VARCHAR(20)   NOT NULL,
    logged_at        DATETIME2     NOT NULL,
    error_message    NVARCHAR(500) NOT NULL,
    stack_trace      NVARCHAR(1000) NULL,
    CONSTRAINT pk_bot_error_logs PRIMARY KEY (error_id)
);
