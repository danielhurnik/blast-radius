CREATE TABLE transfers (
    id           TEXT PRIMARY KEY,
    from_account TEXT NOT NULL REFERENCES accounts(id),
    to_account   TEXT NOT NULL REFERENCES accounts(id),
    amount       INTEGER NOT NULL,
    fee          INTEGER NOT NULL DEFAULT 0,
    currency     TEXT NOT NULL,
    fee_plan     TEXT,
    memo         TEXT NOT NULL DEFAULT '',
    entry_id     TEXT NOT NULL REFERENCES journal_entries(id),
    status       TEXT NOT NULL DEFAULT 'posted'
                 CHECK (status IN ('posted', 'reversed')),
    created_by   TEXT NOT NULL,
    created_at   TEXT NOT NULL
);

CREATE TABLE holds (
    id         TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    amount     INTEGER NOT NULL,
    reason     TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'active'
               CHECK (status IN ('active', 'released', 'captured', 'expired')),
    expires_on TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    closed_at  TEXT
);

CREATE INDEX holds_account ON holds (account_id, status);

-- flat, min_fee and max_fee are minor units of the currency the amount is in; 100 bps = 1 %
CREATE TABLE fee_plans (
    code       TEXT PRIMARY KEY,
    label      TEXT NOT NULL,
    flat       INTEGER NOT NULL DEFAULT 0,
    bps        INTEGER NOT NULL DEFAULT 0,
    min_fee    INTEGER NOT NULL DEFAULT 0,
    max_fee    INTEGER,
    active     INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);

INSERT INTO fee_plans (code, label, flat, bps, min_fee, max_fee, updated_at) VALUES
    ('standard', 'Standard marketplace fee',  30, 250, 50, NULL, '2025-01-06T08:00:00Z'),
    ('reduced',  'Reduced fee for charities', 30, 150,  0, NULL, '2025-01-06T08:00:00Z'),
    ('payout',   'Bank payout',               25,   0,  0, NULL, '2025-01-06T08:00:00Z');
