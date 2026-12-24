---
id: T19
title: Amounts in the downloaded statement are not numbers in Excel
kind_of_change: contract
split: held-out
reporter: finance, Tomáš
---

## Plain

When I open a downloaded statement in my Czech Excel, the amounts are text like 1234.50, and some of the small ones even turn into dates. The sum at the bottom is zero until I replace every point with a comma. I do this for about forty sellers each month. The semicolons between the columns are fine. Please do not touch the file for the bank, that one must keep the point.

## Developer

`statements.format_amount` always writes a decimal point, and both the statement CSV and the bank file from `batches.export_csv` use it. Make the decimal mark something the caller has to pass, take it for statements from a new setting next to `statements.csv_delimiter`, with a comma as the default, and keep the point for the bank.
