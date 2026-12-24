---
id: T11
title: The reason from the last failed payout is still in the box
kind_of_change: one-file
split: held-out
reporter: approver, Imogen
---

## Plain

I started to mark a payout as failed, typed "account closed", then saw I had picked the wrong one and pressed Cancel. When I opened the right one, "account closed" was already filled in, although the bank had said "name does not match". I didn't look closely and confirmed it, and now the wrong reason is in the record. The box should be empty every time I open it.

## Developer

On the payouts page the reason is only cleared after a successful failure, not when the dialog is dismissed, so it leaks into the next payout. Reset it whenever the dialog opens or closes. An error from the previous attempt would ideally not be carried over either.
