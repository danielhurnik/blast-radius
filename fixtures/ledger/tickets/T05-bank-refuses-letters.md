---
id: T05
title: Bank refuses the payout file because of some names
kind_of_change: indirect
split: held-out
reporter: finance, Tomáš
---

## Plain

This morning the bank refused the whole EUR file with "invalid character in line 7". Line 7 was a payout to Łucja Strauß. Our own Czech names go through without trouble, they arrive without háčky and čárky, but the Ł and the ß were still in the file. I changed the line by hand to Lucja Strauss and the bank took it. Last month we had the same with a Danish seller, Sørensen. We are getting more sellers from abroad, so it will happen again.

## Developer

`util.fold` only drops combining marks after NFKD, and letters such as ł, ø, đ, æ and ß have no decomposition, so they pass through unchanged. The bank file is supposed to be plain ASCII. `fold` should turn these letters into their usual Latin spelling, in upper and lower case, and everything that relies on it gets the fix with it.
