---
id: T18
title: Nobody is told when a nightly job fails
kind_of_change: indirect
split: held-out
reporter: operations, Oluwaseun
---

## Plain

On 1 June the job that closes the statements failed at half past four in the morning our time, with "database is locked". I found out on the 4th, when Tomáš asked why May was still open. The failure was recorded, but you have to go and look for it on the server. I would like a notification, the same kind the approvers get for payouts. One when it starts failing is enough. The webhook job runs every five minutes, and I don't want three hundred messages overnight.

## Developer

`registry.run` stores `failed` and the exception text in `job_runs` and logs it, but tells no one. Send a new notification to admins, in both languages, with the job's name and the error. Only send it when the previous finished run of that job did not fail as well.
