---
id: T16
title: The message about expired holds does not say whose they were
kind_of_change: contract
split: dev
reporter: support agent, Radka
---

## Plain

In the morning I get a notification like "Holds released: 3." and that is all. I then have to guess which accounts it was, because I need to tell the sellers that their money is free again. Today I went through eleven accounts to find three. Could the message list the shops and the amounts? A dozen is about the most we ever have in one night.

## Developer

`holds.expire_due` returns only a count, so the nightly job has nothing else to put into the `holds_expired` notification. It should return the holds it expired, together with the account names, and the job should list name and amount for each of them in both languages. The note in `job_runs` can stay as it is.
