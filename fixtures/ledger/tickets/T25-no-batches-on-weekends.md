---
id: T25
title: No payout batches on Saturdays and Sundays
kind_of_change: indirect
split: held-out
reporter: approver, Imogen
---

## Plain

A batch is prepared every morning, on weekends too. The bank does not process anything until Monday, and nobody is here to send them. On Monday 6 July I had a small Saturday batch and another from Monday, in EUR and in CZK, because I had approved a few more payouts from home on Sunday. That was four files to download and upload instead of two. I would like the weekend ones not to be made at all and everything to go into Monday's. If we really need one on a Saturday, I can still build it by hand. Public holidays we can live with.

## Developer

`build-payout-batches` runs daily whatever the weekday. Add a setting under `payouts` that lists the weekdays on which the job builds batches, Monday to Friday by default, and let the job do nothing but leave a note on the others. The day passed to the job decides, not the clock, so that a rerun with `--day` behaves the same. Building a batch from the console stays possible on any day.
