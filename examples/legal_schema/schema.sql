-- Fictional legal-enterprise schema used as the bundled example and test fixture.
-- Invented for SynthDataGen; it does not describe any real system.
-- Keys are explicit INTs (no IDENTITY) so generated rows load without IDENTITY_INSERT.

CREATE TABLE practice_groups (
    practice_group_id   INT           NOT NULL,
    name                NVARCHAR(100) NOT NULL,
    CONSTRAINT pk_practice_groups PRIMARY KEY (practice_group_id),
    CONSTRAINT uq_practice_groups_name UNIQUE (name)
);

CREATE TABLE offices (
    office_id   INT           NOT NULL,
    name        NVARCHAR(100) NOT NULL,
    city        NVARCHAR(100) NOT NULL,
    country     CHAR(2)       NOT NULL,
    CONSTRAINT pk_offices PRIMARY KEY (office_id),
    CONSTRAINT uq_offices_name UNIQUE (name)
);

CREATE TABLE clients (
    client_id         INT            NOT NULL,
    client_number     VARCHAR(12)    NOT NULL,
    name              NVARCHAR(200)  NOT NULL,
    parent_client_id  INT            NULL,
    status            VARCHAR(20)    NOT NULL,
    opened_on         DATE           NOT NULL,
    closed_on         DATE           NULL,
    CONSTRAINT pk_clients PRIMARY KEY (client_id),
    CONSTRAINT uq_clients_number UNIQUE (client_number),
    CONSTRAINT fk_clients_parent FOREIGN KEY (parent_client_id) REFERENCES clients (client_id),
    CONSTRAINT ck_clients_status CHECK (status IN ('active', 'inactive', 'archived')),
    CONSTRAINT ck_clients_dates CHECK (closed_on IS NULL OR closed_on >= opened_on)
);

CREATE TABLE client_contacts (
    contact_id   INT            NOT NULL,
    client_id    INT            NOT NULL,
    full_name    NVARCHAR(150)  NOT NULL,
    email        VARCHAR(254)   NULL,
    phone        VARCHAR(30)    NULL,
    is_primary   BIT            NOT NULL,
    CONSTRAINT pk_client_contacts PRIMARY KEY (contact_id),
    CONSTRAINT fk_client_contacts_client FOREIGN KEY (client_id) REFERENCES clients (client_id)
);

CREATE TABLE timekeepers (
    timekeeper_id      INT            NOT NULL,
    employee_number    VARCHAR(10)    NOT NULL,
    full_name          NVARCHAR(150)  NOT NULL,
    level              VARCHAR(20)    NOT NULL,
    office_id          INT            NOT NULL,
    practice_group_id  INT            NOT NULL,
    hired_on           DATE           NOT NULL,
    left_on            DATE           NULL,
    CONSTRAINT pk_timekeepers PRIMARY KEY (timekeeper_id),
    CONSTRAINT uq_timekeepers_employee UNIQUE (employee_number),
    CONSTRAINT fk_timekeepers_office FOREIGN KEY (office_id) REFERENCES offices (office_id),
    CONSTRAINT fk_timekeepers_group FOREIGN KEY (practice_group_id)
        REFERENCES practice_groups (practice_group_id),
    CONSTRAINT ck_timekeepers_level CHECK
        (level IN ('partner', 'counsel', 'associate', 'paralegal', 'staff')),
    CONSTRAINT ck_timekeepers_dates CHECK (left_on IS NULL OR left_on >= hired_on)
);

CREATE TABLE rate_cards (
    rate_card_id    INT            NOT NULL,
    level           VARCHAR(20)    NOT NULL,
    effective_from  DATE           NOT NULL,
    hourly_rate     DECIMAL(10, 2) NOT NULL,
    currency        CHAR(3)        NOT NULL,
    CONSTRAINT pk_rate_cards PRIMARY KEY (rate_card_id),
    CONSTRAINT uq_rate_cards_level_date UNIQUE (level, effective_from, currency),
    CONSTRAINT ck_rate_cards_rate CHECK (hourly_rate > 0)
);

CREATE TABLE matters (
    matter_id           INT            NOT NULL,
    client_id           INT            NOT NULL,
    matter_number       VARCHAR(20)    NOT NULL,
    title               NVARCHAR(300)  NOT NULL,
    description         NVARCHAR(2000) NULL,
    matter_type         VARCHAR(40)    NOT NULL,
    fee_arrangement     VARCHAR(20)    NOT NULL,
    practice_group_id   INT            NOT NULL,
    responsible_tk_id   INT            NOT NULL,
    status              VARCHAR(20)    NOT NULL,
    opened_on           DATE           NOT NULL,
    closed_on           DATE           NULL,
    CONSTRAINT pk_matters PRIMARY KEY (matter_id),
    CONSTRAINT uq_matters_number UNIQUE (matter_number),
    CONSTRAINT fk_matters_client FOREIGN KEY (client_id) REFERENCES clients (client_id),
    CONSTRAINT fk_matters_group FOREIGN KEY (practice_group_id)
        REFERENCES practice_groups (practice_group_id),
    CONSTRAINT fk_matters_responsible FOREIGN KEY (responsible_tk_id)
        REFERENCES timekeepers (timekeeper_id),
    CONSTRAINT ck_matters_fee CHECK
        (fee_arrangement IN ('hourly', 'fixed', 'capped', 'contingent')),
    CONSTRAINT ck_matters_status CHECK (status IN ('open', 'closed', 'archived')),
    CONSTRAINT ck_matters_dates CHECK (closed_on IS NULL OR closed_on >= opened_on)
);

CREATE TABLE matter_timekeepers (
    matter_id      INT         NOT NULL,
    timekeeper_id  INT         NOT NULL,
    role           VARCHAR(30) NOT NULL,
    assigned_on    DATE        NOT NULL,
    CONSTRAINT pk_matter_timekeepers PRIMARY KEY (matter_id, timekeeper_id),
    CONSTRAINT fk_mt_matter FOREIGN KEY (matter_id) REFERENCES matters (matter_id),
    CONSTRAINT fk_mt_timekeeper FOREIGN KEY (timekeeper_id) REFERENCES timekeepers (timekeeper_id)
);

CREATE TABLE invoices (
    invoice_id      INT            NOT NULL,
    invoice_number  VARCHAR(20)    NOT NULL,
    client_id       INT            NOT NULL,
    issued_on       DATE           NOT NULL,
    due_on          DATE           NOT NULL,
    status          VARCHAR(20)    NOT NULL,
    total_amount    DECIMAL(14, 2) NOT NULL,
    currency        CHAR(3)        NOT NULL,
    CONSTRAINT pk_invoices PRIMARY KEY (invoice_id),
    CONSTRAINT uq_invoices_number UNIQUE (invoice_number),
    CONSTRAINT fk_invoices_client FOREIGN KEY (client_id) REFERENCES clients (client_id),
    CONSTRAINT ck_invoices_status CHECK
        (status IN ('draft', 'issued', 'paid', 'disputed', 'written_off')),
    CONSTRAINT ck_invoices_dates CHECK (due_on >= issued_on)
);

CREATE TABLE invoice_lines (
    invoice_line_id  INT            NOT NULL,
    invoice_id       INT            NOT NULL,
    matter_id        INT            NOT NULL,
    description      NVARCHAR(500)  NULL,
    amount           DECIMAL(14, 2) NOT NULL,
    CONSTRAINT pk_invoice_lines PRIMARY KEY (invoice_line_id),
    CONSTRAINT fk_invoice_lines_invoice FOREIGN KEY (invoice_id) REFERENCES invoices (invoice_id),
    CONSTRAINT fk_invoice_lines_matter FOREIGN KEY (matter_id) REFERENCES matters (matter_id)
);

CREATE TABLE time_entries (
    time_entry_id    INT            NOT NULL,
    matter_id        INT            NOT NULL,
    timekeeper_id    INT            NOT NULL,
    work_date        DATE           NOT NULL,
    hours            DECIMAL(5, 2)  NOT NULL,
    rate             DECIMAL(10, 2) NOT NULL,
    narrative        NVARCHAR(1000) NULL,
    billing_code     VARCHAR(10)    NULL,
    invoice_line_id  INT            NULL,
    CONSTRAINT pk_time_entries PRIMARY KEY (time_entry_id),
    CONSTRAINT fk_time_entries_mt FOREIGN KEY (matter_id, timekeeper_id)
        REFERENCES matter_timekeepers (matter_id, timekeeper_id),
    CONSTRAINT fk_time_entries_line FOREIGN KEY (invoice_line_id)
        REFERENCES invoice_lines (invoice_line_id),
    CONSTRAINT ck_time_entries_hours CHECK (hours > 0 AND hours <= 24),
    CONSTRAINT ck_time_entries_rate CHECK (rate > 0)
);

CREATE TABLE conflict_checks (
    conflict_check_id  INT            NOT NULL,
    matter_id          INT            NOT NULL,
    checked_on         DATE           NOT NULL,
    checked_by_tk_id   INT            NOT NULL,
    outcome            VARCHAR(20)    NOT NULL,
    notes              NVARCHAR(1000) NULL,
    CONSTRAINT pk_conflict_checks PRIMARY KEY (conflict_check_id),
    CONSTRAINT fk_conflict_checks_matter FOREIGN KEY (matter_id) REFERENCES matters (matter_id),
    CONSTRAINT fk_conflict_checks_tk FOREIGN KEY (checked_by_tk_id)
        REFERENCES timekeepers (timekeeper_id),
    CONSTRAINT ck_conflict_checks_outcome CHECK
        (outcome IN ('cleared', 'waiver_required', 'conflicted_out'))
);
