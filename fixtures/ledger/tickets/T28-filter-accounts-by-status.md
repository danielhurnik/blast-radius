---
id: T28
title: Show only the frozen accounts
kind_of_change: one-file
split: held-out
reporter: approver, Imogen
---

## Plain

Every Monday I go over the accounts that are frozen and decide which can be opened again. There is no way to list them. I can pick sellers or buyers and search by name, but the status is only a column, so I leaf through all the pages and look for the word Frozen. Last week I missed one, and the seller waited nine days for no reason. The payouts have a filter like that at the top, and I would like the same here.

## Developer

`GET /api/accounts` already filters by `status` and the API client passes it on, but the accounts page has no control for it. Add a select next to the one for the kind of account, with the existing status labels, and go back to the first page when it changes.
