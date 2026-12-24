# Product brief: Larkspur Ledger

This is the brief the demo repository was written from. It is kept here so anyone can check what its authors
were, and were not, told. Larkspur Ledger is fictional; the repository is synthetic and exists for demos, tests
and evals.

## The product

Larkspur Ledger is a double-entry ledger and payouts service for a small online marketplace, with a web console for
its finance team. Buyers pay the marketplace, the marketplace keeps a fee, and sellers are paid out to their bank
accounts, sometimes in another currency.

It covers accounts and balances, journal entries and postings, transfers, holds and releases, fee schedules, currency
conversion, payouts and payout batches, statements, reconciliation against bank files, webhooks to sellers' systems,
users and roles, an activity log, notifications and scheduled jobs.

## The code

- **Server** (`server/`): Python 3.12, standard library only. A small router with request handlers, services, a data
  layer over SQLite, background jobs, a config loader and a command line. It has its own unit tests.
- **Console** (`console/`): TypeScript and React. Pages, components, hooks, an API client, formatting helpers, English
  and Czech message files, and stylesheets. It is source code to be read, not built: no lockfile, no bundler output.
- **Around them**: SQL migrations, YAML config for a few environments, a handful of docs.

It should read like a real product that three or four people have worked on for a year. Some modules are well
documented, most are not. A few names are dated or terse, and a few names appear in more than one module. Money is
handled as integer minor units, and the helper that rounds amounts sits underneath fees, conversion, payouts,
statements and what the console shows.

Size: 110 to 140 tracked files, most between 20 and 120 lines. No vendored or generated files.

## The history

1. Six to eight commits that build the starting point in sensible slices.
2. 28 ticketed changes, one commit each.
3. Six to eight unticketed maintenance commits scattered between them: a typo, a config tweak, a small clean-up.

Four fictional authors with `example.com` addresses. Dates run over a few months. Server tests pass at every commit.

## The tickets

Each ticket is written first, in the words of the person who has the problem, and frozen before the change is
implemented. It exists in two versions:

- **plain**: what a support or finance colleague would write. No file names, no code names.
- **developer**: what an engineer on the team would write. Code names are allowed where they come naturally.

The changes are spread like this:

| Kind of change | Tickets |
|---|---|
| One file is enough | 11 |
| A contract changes (a signature, a return value, a field) and its callers must follow | 7 |
| Cross-cutting: server, console, config, SQL or styles together | 6 |
| Linked only by strings or indirection (a route and the URL that calls it, a config key, a message key, a registry), or an edit to a widely used helper after which no caller needs an edit | 4 |

One of the contract changes is about half-cent rounding: a seller notices payouts that are a cent short.

The files a ticket is expected to touch are whatever its commit edited. They are computed from the commit and never
edited by hand.
