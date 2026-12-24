-- rate is what one EUR costs in the quote currency, kept as the text it arrived as
CREATE TABLE fx_rates (
    day   TEXT NOT NULL,
    quote TEXT NOT NULL,
    rate  TEXT NOT NULL,
    PRIMARY KEY (day, quote)
);

CREATE TABLE payout_batches (
    id           TEXT PRIMARY KEY,
    run_date     TEXT NOT NULL,
    currency     TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'open'
                 CHECK (status IN ('open', 'sent', 'settled')),
    payout_count INTEGER NOT NULL,
    total        INTEGER NOT NULL,
    created_by   TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    sent_at      TEXT
);

-- amount and fee are in currency, margin and payout_amount in target_currency
CREATE TABLE payouts (
    id              TEXT PRIMARY KEY,
    account_id      TEXT NOT NULL REFERENCES accounts(id),
    amount          INTEGER NOT NULL,
    currency        TEXT NOT NULL,
    fee             INTEGER NOT NULL,
    target_currency TEXT NOT NULL,
    rate            TEXT,
    margin          INTEGER NOT NULL DEFAULT 0,
    payout_amount   INTEGER NOT NULL,
    beneficiary     TEXT NOT NULL,
    bank_account    TEXT NOT NULL,
    reference       TEXT NOT NULL UNIQUE,
    status          TEXT NOT NULL DEFAULT 'requested'
                    CHECK (status IN
                        ('requested', 'approved', 'sent', 'paid', 'failed', 'cancelled')),
    failure_reason  TEXT,
    batch_id        TEXT REFERENCES payout_batches(id),
    entry_id        TEXT REFERENCES journal_entries(id),
    created_by      TEXT NOT NULL,
    approved_by     TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE INDEX payouts_status ON payouts (status);
CREATE INDEX payouts_account ON payouts (account_id);

CREATE TABLE statements (
    id         TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    period     TEXT NOT NULL,
    opening    INTEGER NOT NULL,
    closing    INTEGER NOT NULL,
    credits    INTEGER NOT NULL,
    debits     INTEGER NOT NULL,
    fees       INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (account_id, period)
);
