---
id: T02
title: Let us extend a hold instead of releasing it and placing it again
kind_of_change: cross-cutting
split: dev
reporter: support agent, Radka
---

## Plain

We are holding 240 € of Kiln & Thistle's balance because of a complaint about a broken delivery, and the hold runs out this Friday. The buyer has asked for another week to send photos. The only thing I can do is release the hold and place a new one, and in between the seller could take the money out. I also lose the original date and reason, so it looks as if the case started today. Could there be a button to extend a hold by some days? A month from today is plenty, as with new ones.

## Developer

Holds need an extend action next to release: clerk role, active holds only, a number of days added to the current `expires_on`. The new date may not be further away than `holds.max_days` from today. It should leave its own record in the activity log with the old and the new date. In the console it is a button on the account page that asks for the days, in both languages.
