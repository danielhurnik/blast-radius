# Payout runbook

For whoever is on payouts today. Ask Imogen Tarrow about approvals and Tomáš Vlnovský about bank files.

## Every morning

1. **Rates.** Fees and rates > enter today's rates. A payout uses the latest rate on or before the day it
   is requested; when there is none at all, it is refused.
2. **Approvals.** Payouts > filter "Requested" > compare name and bank account with the seller's record
   and approve. What is approved after 06:00 UTC waits for the next batch, unless you build one by
   hand. The job builds none on Saturdays and Sundays, so payouts from the weekend go out on Monday.
3. **Batches.** Payout batches > open today's batch > Download bank file > upload it to the bank > only
   then "Mark as sent". There is one batch per currency. EUR, CZK and GBP are built automatically, use
   "Build batch" for the rest.
4. **Yesterday's bank file.** Reconciliation > Upload bank file. Lines with our reference are matched and
   their payouts become paid. A payout marked "Overdue" was sent more than three days ago and is still
   not paid; ask the bank about it.

## Large payouts

A payout that reaches the limit cannot be approved by the person who requested it. The console then
says that somebody else has to. What counts is the amount in the currency of the seller's account:

| Account in | Limit |
|---|---|
| EUR | 5,000 |
| CZK | 125,000 |
| GBP | 4,300 |
| USD | 5,400 |
| JPY | 850,000 |

In a currency without a limit every payout needs a second person. The limits are in the config, in
minor units under `payouts.approval_limit`; please do not raise one to get a single payout through.

## A payout came back

1. Find it in Payouts by its reference, `LK` and eight digits.
2. "Mark as failed" and copy the bank's reason. The seller has the full amount back at once, fee included.
3. Correct the bank account with the seller and request a new payout. A failed one cannot be reused.

If a payout fails before its batch is sent, download the bank file again. The failed one is left out.

## A line does not match

| Status | What it means | What to do |
|---|---|---|
| Suggested | No reference, but exactly one sent payout has this amount | Check the name, then Match |
| Does not agree | Our reference, but amount, currency or status differ | Ask the bank before matching |
| Unmatched | We do not know this payment | Look for the payout and Match by its reference, or Ignore |

Incoming money and bank charges are always unmatched. Ignore them here; deposits are booked separately.

## Running a job again

Jobs run by themselves, but one can be started by hand on the server, from `server/`:

```sh
python3 -m larkspur.cli --env production run-job build-payout-batches
python3 -m larkspur.cli --env production run-job close-statements --day 2025-04-01
```

It prints `ok` or `failed` and a short note. Both are safe to repeat: payouts already in a batch and
months already closed are left alone. `build-payout-batches` does nothing for a Saturday or a Sunday.
`close-statements` does something only for the first day of a month and closes the month before it.
