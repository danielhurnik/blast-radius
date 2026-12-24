---
id: T22
title: Czech notifications write amounts the English way
kind_of_change: contract
split: held-out
reporter: finance, Tomáš
---

## Plain

My notifications are in Czech, but the amounts in them are not. Today I got "Banka vrátila výplatu 5,000.00 €", and for a second I read it as five euros, because for us the comma is the decimal mark. On the pages of the console the same amount is written 5 000,00 €, which is correct. My English colleagues should keep what they have.

## Developer

The services format amounts with `money.format_amount` before they call `notify.send`, which only then finds out who the recipients are and in which language they read. `format_amount` needs to know the locale, and `send` should receive amounts together with their currency and format them for each user. All senders with an amount in the text have to follow. Czech uses a non-breaking space between thousands and a comma for decimals.
