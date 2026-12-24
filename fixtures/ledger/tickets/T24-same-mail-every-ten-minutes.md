---
id: T24
title: The same mail arrives every ten minutes
kind_of_change: one-file
split: held-out
reporter: support agent, Radka
---

## Plain

Since Tuesday 23 June I have been getting the same e-mail about expired holds every ten minutes, day and night. I have more than four hundred of them. Imogen gets hers over and over too, but Tomáš says he has had no mail from the ledger at all since that day. If I mark the notification as read in the console, it stops. One mail would be enough.

## Developer

`send_mail` only handles refused recipients. When the mail server rejects a message for another reason, the exception ends the job and the transaction is rolled back, including `mailed_at` for the mails that had already gone out, so the next run starts from the top and stops at the same message again. A rejected message should be logged and skipped like a refused recipient. If the connection breaks half-way, what was sent has to stay marked as sent.
