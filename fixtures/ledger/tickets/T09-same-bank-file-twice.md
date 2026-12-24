---
id: T09
title: Uploading the same bank file twice makes a mess
kind_of_change: cross-cutting
split: held-out
reporter: finance, Tomáš
---

## Plain

On Monday I uploaded the bank file for 30 April, and my colleague uploaded it again after lunch because she did not know. The second time, all 38 lines that had matched in the morning came up as "Does not agree", everybody got a notification about open lines, and we spent an hour finding out that nothing was wrong. Then we had to ignore the lines one by one. If the file is already there, please just say so and do not import it. The name of the file does not help, the bank calls every one of them vypis.csv.

## Developer

`recon.import_file` accepts a file it has already seen, and since the payouts are paid by then every reference turns into a mismatch. Keep a hash of the content with each bank file and refuse a second upload with a conflict and its own error code, say `duplicate_file`. The console needs a message for that code in both languages. Files imported before the change have no hash and can stay that way.
