# Architecture

One Python process, one SQLite database, one console in the browser. No framework and no queue: jobs
are started by cron and what has to be sent later waits in a table.

## Layers of the server

| Layer | Does |
|---|---|
| `app.py`, `cli.py` | Entry points. The route table is in `app.py` |
| `handlers/`, `jobs/` | Read the request or the schedule, call services, build the answer |
| `web/` | Requests and answers, the router, sessions and roles |
| `services/` | The rules: who may be charged, what gets booked, what is recorded |
| `store/` | SQL for one area, plain dicts in and out |
| `validate.py` | Checks the fields of a request, for handlers and services alike |
| `db.py`, `money.py`, `util.py` | Connection, amounts, dates and ids |

Imports go downwards. Handlers and services never commit: the app commits once after a successful
request and rolls back after any error, so a payout, its journal entry and its log record appear
together or not at all. Jobs and commands do the same with `db.transaction`.

A few modules skip the store and have their SQL inline (fees, rates, activity, notifications,
reconciliation). Simple lists go from the handler straight to the store.

## Signs

Amounts are whole numbers of minor units, cents for EUR and yen for JPY. A posting is positive when
it is a credit and negative when it is a debit, and the postings of an entry add up to zero in every
currency. A seller's balance is the plain sum of the seller's postings. Bank accounts (`cash`) are the
other way round, so their balance is shown with the sign turned.

A buyer pays 50.00 EUR to a seller on the standard plan, 0.30 EUR and 2.5 %:

| Account | Amount |
|---|---|
| Buyer | -5000 |
| Kiln & Thistle | +4845 |
| Fees EUR | +155 |

Every account has one currency. The accounts of the marketplace itself (`sys_fees_eur`,
`sys_clearing_czk` and so on) are created when they are first needed.

## Life of a payout

```
requested > approved > sent > paid
    |           |        |
cancelled       +------> failed
```

1. **requested**: fee, rate and margin are fixed. Nothing is booked or reserved yet.
2. **approved**: the balance is checked again and the money leaves the seller for clearing. A large
   payout needs somebody other than the person who requested it.
3. **sent**: the batch with the payout was uploaded to the bank.
4. **paid**: a line of the bank file carries the payout's reference and amount. Clearing goes back to
   zero.
5. **failed**: the bank refused it. The entry from step 2 is reversed and the seller has the money again.

A batch holds payouts in one target currency and is `settled` when none of its payouts is still `sent`.

## Jobs

`jobs/registry.py` knows the jobs by name and `jobs.schedule` in the config says when they run, in UTC.
Each run leaves a row in `job_runs` with its result. A failed job does not stop the others. Admins get
a notification when a job starts to fail, and the next one only after it has worked in between.

| Job | When | Does |
|---|---|---|
| `expire-holds` | 01:00 | Frees holds past their last day |
| `close-statements` | 02:30 | On the 1st, stores the totals of the previous month |
| `prune-sessions` | 03:00 | Deletes expired sessions |
| `build-payout-batches` | 06:00 | From Monday to Friday, puts approved payouts into batches |
| `push-webhooks` | every 5 minutes | Sends queued webhooks, retries later if needed |
| `send-mail` | every 10 minutes | Mails unread notifications where mail is on |

## Rounding

Percentages and exchange rates give fractions of a cent. The server turns them into whole minor units
in one place, `round_minor` in `money.py`. Fees, conversion, the conversion margin and the average sale
on a statement all go through it. Please do not round anywhere else.

An exact half goes up, so 14072.5 becomes 14073, and away from zero when the amount is negative.
`round_minor` takes a numerator and a denominator, both integers. Do not divide or multiply by a float
before calling it: the result may lie just beside the half it should be.

## Console

Pages load data with `useApi`, change it with `useAction` and call the functions in `src/api/`. Error
codes and statuses are translated by key in `src/i18n/`; the server's messages are English only.
