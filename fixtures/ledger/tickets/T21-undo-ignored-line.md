---
id: T21
title: A line ignored by mistake cannot be matched any more
kind_of_change: one-file
split: held-out
reporter: finance, Tomáš
---

## Plain

I clicked Ignore on the wrong line, the one above the bank charge. It was a real payout of 412.60 €, and now both buttons are gone and the line says Ignored. The payout is still shown as sent and I have no way to close it. Uploading the file again would not be right either. I would like to be able to match a line even after it was ignored.

## Developer

The reconciliation page hides all actions for ignored lines, although the match route only refuses lines that are already matched. Show Match for ignored lines as well. Ignore can stay hidden for them.
