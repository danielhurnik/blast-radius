---
id: T01
title: Yen batches show the wrong total
kind_of_change: one-file
split: dev
reporter: approver, Imogen
---

## Plain

On Thursday I built a payout batch by hand for the sellers we pay in yen. The list of batches says its total is 160.95 JPY. When I click on it, the one payout inside is ¥16,095, which is right, and so is the file for the bank. The EUR and CZK batches from the same morning look fine. I nearly didn't send it because I thought something had gone missing.

## Developer

The total column on the batches page still goes through `fmtAmt`, which divides by 100 whatever the currency is, so JPY comes out a hundred times too small. The payouts below it use `Amount` and are right. The total should be shown the same way.
