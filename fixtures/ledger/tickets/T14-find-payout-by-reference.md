---
id: T14
title: Find a payout by its reference
kind_of_change: cross-cutting
split: dev
reporter: support agent, Fenwick
---

## Plain

Sellers write to us with the reference from their bank statement, for example LK 0482 7713. The runbook says to find the payout in the list by that reference, but there is nowhere to type it, so I click through page after page and use the browser's own search. For something from February that is more than ten pages. A search box next to the status filter would do. Sometimes they send only the last few digits.

## Developer

`GET /api/payouts` can filter by status and account only. Add a `q` that matches any part of the reference, ignoring spaces and case, and that works together with the status filter and paging. The payouts page gets a search field for it, debounced like the one on the accounts page, with a placeholder in both languages. Add the parameter to the API docs.
