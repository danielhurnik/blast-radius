---
id: T17
title: A frozen seller was paid out anyway
kind_of_change: one-file
split: held-out
reporter: approver, Imogen
---

## Plain

On Thursday after lunch I approved a payout of 1,900 € for a seller. The same evening we froze the account because three buyers had reported the same fake product. On Friday 29 May the payout was in the morning batch all the same, and it went to the bank with the others. I had assumed that a frozen account gets no money until we unfreeze it. The payout should simply wait, and go out with the next batch if everything turns out to be fine.

## Developer

`payout_store.waiting` picks every approved payout that has no batch and does not look at the account. Freezing is checked when the payout is booked, at approval, and never again. Payouts of frozen accounts should be left out when a batch is built, by the job or by hand, and be picked up again once the account is open. Batches that already exist are not affected.
