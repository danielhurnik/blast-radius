---
id: T23
title: Show when each user last signed in
kind_of_change: cross-cutting
split: held-out
reporter: operations, Oluwaseun
---

## Plain

Twice a year I go through the list of users and deactivate those who no longer need access. The list does not tell me who still uses it. I end up searching the activity log for each of our 26 people, one at a time. A column with the date of the last sign-in would settle it in a minute. Two of the accounts were created for auditors who, I think, never signed in at all, and I would like to see that too.

## Developer

Add a `last_sign_in_at` to users, set on every successful sign-in and included in the user payload. A migration should add the column and fill it from the `user.signed_in` records in the activity log. The users page gets a column for it that says "never" when it is empty, in both languages.
