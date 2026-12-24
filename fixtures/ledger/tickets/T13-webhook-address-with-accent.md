---
id: T13
title: One webhook address stops all the others
kind_of_change: one-file
split: dev
reporter: operations, Oluwaseun
---

## Plain

Since Thursday afternoon the push-webhooks job has failed on every run. The note says "'ascii' codec can't encode character", nothing more. That is about when I added an endpoint for Dílna U Jeřábu, and their address ends in /příjem. It would be fair if that one did not work, but nobody else gets their messages properly either. One seller even wrote that they have received the same payout message more than two hundred times. I have removed the endpoint for now.

## Developer

A URL with non-ASCII characters passes `validate_subscription`, but `urllib` raises `UnicodeEncodeError` on it, which `post_json` does not catch. The exception ends the job and rolls back the whole run, so deliveries that did go out are still pending and are sent again five minutes later. Whatever goes wrong with one address has to count as a failed attempt of that delivery only. Encoding such a path properly so that it works would be even better.
