---
id: T20
title: The limit for a second approval makes no sense in korunas
kind_of_change: cross-cutting
split: held-out
reporter: approver, Imogen
---

## Plain

A payout of 5,000 or more has to be approved by someone other than the person who requested it. For euros that is fine. For our Czech sellers it means 5 000 Kč, about 200 €, so nearly every one of their payouts needs two of us. For yen it comes out at ¥500,000, which nobody ever chose either. Tomáš and I have now agreed on 5,000 €, 125 000 Kč, £4,300, $5,400 and ¥850,000. The smallest possible payout has the same oddity, but nobody minds that one.

## Developer

`payouts.approval_limit` is a single number of minor units compared with the amount in whatever currency the account has. Turn it into one limit per currency in the config, with the figures finance gave us, and mind that JPY has no decimals. Staging overrides the setting with a low value and has to follow the new shape. If a currency has no limit configured, a second person should always be required. The runbook explains the limit and needs updating.
