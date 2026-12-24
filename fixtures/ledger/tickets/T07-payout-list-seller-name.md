---
id: T07
title: Payouts of some sellers show a code instead of the name
kind_of_change: contract
split: held-out
reporter: finance, Tomáš
---

## Plain

In the list of payouts I see something like acc_5d1f0c9a7b32 where the shop's name should be. It is always our oldest sellers, for example Pebblewick Prints. The newer ones are fine. It started around the time we passed two hundred sellers. When I check payouts before approval I have to open the accounts in another window and compare the codes, which is slow and easy to get wrong.

## Developer

The payouts page finds the seller's name by loading `listAccounts` with a limit of 200, which is also the server's maximum page size, so sellers beyond the newest 200 fall back to the id. A payout from the API should carry `account_name` itself, the way postings do, and the page should show that. The seller list in the new payout form has the same limit but is a separate matter.
