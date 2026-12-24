---
id: T12
title: Matching a bank line asks for an id I cannot find anywhere
kind_of_change: contract
split: held-out
reporter: finance, Tomáš
---

## Plain

When a line in the bank file does not match by itself, I press Match and it asks for the "payout id". What I have is the reference, LK and eight digits, it is in the payout list and in the bank's papers. The id with po_ at the beginning is not shown in the payout list, so I dig it out of the activity log. For suggested lines the box is filled in, but with that same code, so I cannot check whether the suggestion makes sense. Please let me type the reference, and show me the reference.

## Developer

`POST /api/recon/lines/{id}/match` should take the payout's `reference` instead of `payout_id`, normalised like the ones from bank files so that spaces and lower case do no harm. Bank lines should carry the reference of the payout they point to, because the dialog has only `payout_id` to prefill for suggested lines. An unknown reference is an error on that field. We are the only user of this route, so the old parameter can go.
