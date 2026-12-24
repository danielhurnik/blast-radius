-- A positive posting is a credit, a negative one a debit. All amounts are minor units.

CREATE TABLE accounts (
    id           TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    kind         TEXT NOT NULL
                 CHECK (kind IN ('seller', 'buyer', 'cash', 'fees', 'clearing', 'fx')),
    currency     TEXT NOT NULL,
    owner_email  TEXT,
    merchant_ref TEXT,
    status       TEXT NOT NULL DEFAULT 'open'
                 CHECK (status IN ('open', 'frozen', 'closed')),
    created_at   TEXT NOT NULL
);

CREATE TABLE journal_entries (
    id         TEXT PRIMARY KEY,
    entry_date TEXT NOT NULL,
    kind       TEXT NOT NULL
               CHECK (kind IN ('manual', 'transfer', 'payout', 'reversal')),
    memo       TEXT NOT NULL DEFAULT '',
    ref        TEXT,  -- the transfer, hold, payout or reversed entry behind this one
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX journal_entries_date ON journal_entries (entry_date);

CREATE TABLE postings (
    id         INTEGER PRIMARY KEY,
    entry_id   TEXT NOT NULL REFERENCES journal_entries(id),
    account_id TEXT NOT NULL REFERENCES accounts(id),
    amount     INTEGER NOT NULL CHECK (amount <> 0),
    currency   TEXT NOT NULL
);

CREATE INDEX postings_account ON postings (account_id);
CREATE INDEX postings_entry ON postings (entry_id);
