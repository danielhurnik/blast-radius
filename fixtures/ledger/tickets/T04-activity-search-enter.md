---
id: T04
title: Pressing Enter does nothing in the activity log
kind_of_change: one-file
split: held-out
reporter: approver, Imogen
---

## Plain

In the activity log I type a colleague's e-mail address into the search box, press Enter, and nothing happens. The list stays as it was. I thought the search was broken for weeks, until I noticed that it does work once I click somewhere else on the page. I use Firefox, if that matters.

## Developer

The actor filter on the activity page is only applied on blur. Enter should apply it too, without sending the request twice when the field loses focus afterwards.
