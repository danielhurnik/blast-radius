---
id: T27
title: Make payouts that are stuck at the bank stand out
kind_of_change: cross-cutting
split: held-out
reporter: finance, Tomáš
---

## Plain

While preparing the závěrka for June I found a payout that we sent on 1 July and that was still "Sent" on the 13th. The bank had lost it, and the seller was the first to notice. Normally the money leaves within two days. I would like payouts that have been waiting for more than three days after sending to be marked in the list so that they catch my eye, in red or something similar. Weekends may count, that does not matter.

## Developer

Give payouts in the API an `overdue` flag: status `sent`, and sent more than a configurable number of days ago, three by default. While a payout is `sent`, its `updated_at` is the time it was sent. The payouts page shows an extra badge next to the status, with its own style and a label in both languages.
