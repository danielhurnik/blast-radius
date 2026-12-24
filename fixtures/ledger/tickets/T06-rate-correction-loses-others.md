---
id: T06
title: Correcting one exchange rate loses the others of that day
kind_of_change: one-file
split: dev
reporter: finance, Tomáš
---

## Plain

On 21 April I entered all four rates in the morning. An hour later I saw a typo in the dollar rate, so I typed the correct one for the same day and saved it. After that the table showed the koruna, pound and yen with the rates from the 20th again. Before I noticed, a payout in korunas had already been requested at the old rate. I expected that only the dollar would change.

## Developer

`fx.save_rates` deletes every rate of the day before it inserts what it was given, and the console sends only the currencies that were filled in. Saving should replace just the currencies in the request and leave the rest of that day alone. The same goes for `import-rates`, which uses the same function.
