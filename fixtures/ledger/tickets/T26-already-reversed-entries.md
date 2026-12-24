---
id: T26
title: Reversed entries still offer the Reverse button
kind_of_change: contract
split: held-out
reporter: approver, Imogen
---

## Plain

In the journal I can't tell whether a manual entry has already been reversed. The button is still there, and when I press it and confirm, I get "This is not possible in the current state. Reload the page and check." Reloading changes nothing. On Tuesday Tomáš and I both tried to correct the same deposit of 750 €, and it took us a while to see that he had already done it. The entry should say that it was reversed, and by which other entry.

## Developer

Journal entries in the API should have a `reversed_by` with the id of the reversing entry, or null, in the list as well as for a single entry. The list must not run a query per row for it. The journal page hides the button when it is set and shows the short id of the reversal instead.
