---
id: T08
title: Account search does not find names typed without accents
kind_of_change: one-file
split: held-out
reporter: support agent, Radka
---

## Plain

When a seller calls, I type the name as I hear it, quickly and without háčky. "jerabu" finds nothing, although we have Dílna U Jeřábu. Even "žofie" with a small ž finds nothing, only "Žofie" does. Sellers also write their own names without accents in e-mails, and I copy them from there. I would expect the search not to care about accents or capital letters.

## Developer

`store.accounts.find` relies on SQLite's `LIKE`, which ignores case for ASCII letters only and knows nothing about accents. Name, e-mail and seller id should be compared folded and case-insensitively on both sides. Paging and totals have to stay correct.
