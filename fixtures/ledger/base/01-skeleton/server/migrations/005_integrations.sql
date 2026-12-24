CREATE TABLE webhook_endpoints (
    id         TEXT PRIMARY KEY,
    account_id TEXT REFERENCES accounts(id),  -- NULL listens to all accounts
    url        TEXT NOT NULL,
    secret     TEXT NOT NULL,
    events     TEXT NOT NULL,  -- comma-separated
    active     INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at TEXT NOT NULL
);

CREATE TABLE webhook_deliveries (
    id              TEXT PRIMARY KEY,
    endpoint_id     TEXT NOT NULL REFERENCES webhook_endpoints(id),
    event           TEXT NOT NULL,
    payload         TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'delivered', 'failed')),
    attempts        INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TEXT,
    response_code   INTEGER,
    created_at      TEXT NOT NULL
);

CREATE INDEX webhook_deliveries_due ON webhook_deliveries (status, next_attempt_at);

CREATE TABLE bank_files (
    id            TEXT PRIMARY KEY,
    filename      TEXT NOT NULL,
    line_count    INTEGER NOT NULL,
    matched_count INTEGER NOT NULL DEFAULT 0,
    uploaded_by   TEXT NOT NULL,
    created_at    TEXT NOT NULL
);

CREATE TABLE bank_lines (
    id           INTEGER PRIMARY KEY,
    file_id      TEXT NOT NULL REFERENCES bank_files(id),
    line_no      INTEGER NOT NULL,
    booked_on    TEXT NOT NULL,
    amount       INTEGER NOT NULL,
    currency     TEXT NOT NULL,
    reference    TEXT NOT NULL DEFAULT '',
    counterparty TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'unmatched'
                 CHECK (status IN ('matched', 'mismatch', 'suggested', 'unmatched', 'ignored')),
    payout_id    TEXT REFERENCES payouts(id)
);

CREATE INDEX bank_lines_file ON bank_lines (file_id);

CREATE TABLE job_runs (
    id          INTEGER PRIMARY KEY,
    job         TEXT NOT NULL,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    status      TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'ok', 'failed')),
    note        TEXT NOT NULL DEFAULT ''
);

CREATE INDEX job_runs_job ON job_runs (job, started_at);
