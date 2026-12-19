-- A second fictional schema (intellectual-property prosecution), unrelated to the legal example.
-- Invented for SynthDataGen. Application numbers use the clearly fictional prefix FX so they can
-- never be mistaken for a real filing.
CREATE TABLE applicants (
    applicant_id   INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    legal_name     NVARCHAR(200) NOT NULL,
    country        CHAR(2) NOT NULL,
    contact_email  VARCHAR(254) NULL
);

CREATE TABLE inventors (
    inventor_id  INT NOT NULL PRIMARY KEY,
    full_name    NVARCHAR(150) NOT NULL,
    city         NVARCHAR(100) NULL,
    email        VARCHAR(254) NULL
);

CREATE TABLE applications (
    application_id      INT NOT NULL PRIMARY KEY,
    application_number  VARCHAR(20) NOT NULL,
    applicant_id        INT NOT NULL,
    title               NVARCHAR(300) NOT NULL,
    abstract            NVARCHAR(2000) NULL,
    filing_date         DATE NOT NULL,
    publication_date    DATE NULL,
    grant_date          DATE NULL,
    status              VARCHAR(20) NOT NULL,
    claim_count         INT NOT NULL,
    CONSTRAINT uq_app_number UNIQUE (application_number),
    CONSTRAINT fk_app_applicant FOREIGN KEY (applicant_id) REFERENCES applicants (applicant_id),
    CONSTRAINT ck_app_status CHECK (status IN ('filed', 'published', 'granted', 'abandoned')),
    CONSTRAINT ck_app_dates CHECK (publication_date IS NULL OR publication_date >= filing_date),
    CONSTRAINT ck_app_grant CHECK (grant_date IS NULL OR grant_date >= filing_date)
);

CREATE TABLE application_inventors (
    application_id  INT NOT NULL,
    inventor_id     INT NOT NULL,
    sequence_no     INT NOT NULL,
    CONSTRAINT pk_app_inventors PRIMARY KEY (application_id, inventor_id),
    CONSTRAINT fk_ai_app FOREIGN KEY (application_id) REFERENCES applications (application_id),
    CONSTRAINT fk_ai_inv FOREIGN KEY (inventor_id) REFERENCES inventors (inventor_id)
);

CREATE TABLE claims (
    claim_id        INT NOT NULL PRIMARY KEY,
    application_id  INT NOT NULL,
    claim_number    INT NOT NULL,
    claim_text      NVARCHAR(2000) NOT NULL,
    is_independent  BIT NOT NULL,
    CONSTRAINT uq_claim UNIQUE (application_id, claim_number),
    CONSTRAINT fk_claim_app FOREIGN KEY (application_id) REFERENCES applications (application_id)
);

CREATE TABLE office_actions (
    action_id        INT NOT NULL PRIMARY KEY,
    application_id   INT NOT NULL,
    mailed_on        DATE NOT NULL,
    response_due_on  DATE NOT NULL,
    action_type      VARCHAR(30) NOT NULL,
    CONSTRAINT fk_oa_app FOREIGN KEY (application_id) REFERENCES applications (application_id),
    CONSTRAINT ck_oa_type CHECK (action_type IN ('non_final', 'final', 'restriction', 'allowance')),
    CONSTRAINT ck_oa_due CHECK (response_due_on >= mailed_on)
);

CREATE TABLE fees (
    fee_id          INT NOT NULL PRIMARY KEY,
    application_id  INT NOT NULL,
    fee_type        VARCHAR(30) NOT NULL,
    amount          DECIMAL(10, 2) NOT NULL,
    paid_on         DATE NULL,
    CONSTRAINT fk_fee_app FOREIGN KEY (application_id) REFERENCES applications (application_id),
    CONSTRAINT ck_fee_amount CHECK (amount >= 0)
);
