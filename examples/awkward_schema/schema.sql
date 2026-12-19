-- A deliberately awkward fictional schema. It exists to exercise the schema reader and the
-- compatibility report: nothing here describes a real system.
CREATE SCHEMA billing
GO
CREATE SCHEMA hr
GO
CREATE TABLE hr.employees (
    employee_id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    badge UNIQUEIDENTIFIER NOT NULL DEFAULT NEWID(),
    full_name NVARCHAR(120) NOT NULL,
    manager_id INT NULL,
    hired_on DATE NOT NULL,
    left_on DATE NULL,
    tenure_days AS DATEDIFF(day, hired_on, ISNULL(left_on, GETDATE())),
    org_path HIERARCHYID NULL,
    home GEOGRAPHY NULL,
    version_stamp ROWVERSION NOT NULL,
    CONSTRAINT fk_emp_manager FOREIGN KEY (manager_id) REFERENCES hr.employees (employee_id),
    CONSTRAINT ck_emp_dates CHECK (left_on IS NULL OR left_on >= hired_on),
    CONSTRAINT ck_emp_tenure CHECK (DATEDIFF(day, hired_on, left_on) >= 0)
);
CREATE TABLE billing.accounts (
    account_id INT NOT NULL PRIMARY KEY,
    owner_id INT NOT NULL,
    balance MONEY NOT NULL,
    opened DATETIMEOFFSET NOT NULL,
    meta XML NULL,
    blob VARBINARY(MAX) NULL,
    anything SQL_VARIANT NULL,
    CONSTRAINT fk_acct_owner FOREIGN KEY (owner_id) REFERENCES hr.employees (employee_id)
);
CREATE TABLE billing.postings (
    posting_id BIGINT NOT NULL PRIMARY KEY,
    account_id INT NOT NULL,
    reversal_of BIGINT NULL,
    amount DECIMAL(14, 2) NOT NULL,
    FOREIGN KEY (account_id) REFERENCES billing.accounts (account_id),
    FOREIGN KEY (reversal_of) REFERENCES billing.postings (posting_id)
);
-- a cycle between two tables, with no names on the keys
CREATE TABLE billing.cycle_a (a_id INT NOT NULL PRIMARY KEY, b_id INT NULL,
    FOREIGN KEY (b_id) REFERENCES billing.cycle_b (b_id));
CREATE TABLE billing.cycle_b (b_id INT NOT NULL PRIMARY KEY, a_id INT NULL,
    FOREIGN KEY (a_id) REFERENCES billing.cycle_a (a_id));
-- a text key that needs a generator
CREATE TABLE billing.codes (code VARCHAR(8) NOT NULL PRIMARY KEY, label NVARCHAR(40) NOT NULL);
GO
CREATE UNIQUE INDEX ux_badge ON hr.employees (badge) WHERE left_on IS NULL;
CREATE VIEW billing.v_open AS SELECT account_id FROM billing.accounts;
GO
CREATE TRIGGER billing.trg_post ON billing.postings AFTER INSERT AS BEGIN SELECT 1 END;
GO
