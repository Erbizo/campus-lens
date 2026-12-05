---
description: Quick list of the assignments not submitted yet that are due in the next 5 days. Use it when the user asks what they have to do these days; the assignments skill shows them all.
allowed-tools: mcp__campus__list_assignments Bash(date *)
---

It is now: !`date '+%A %Y-%m-%d %H:%M'`

1. Call `mcp__campus__list_assignments` without arguments.
2. Keep only the assignments due between now and 23:59 of the fifth day from today. No overdue
   ones, no undated ones, no other campus dates.
3. Answer with a table ordered by date: when it is due (weekday, date and time), assignment and
   course with a short name. If there are none, say so and say which one is due next.
4. End with one line: this is the data of the last synchronisation and `/sync` updates it.

Do not read the descriptions or call `sync_campus`: it has to be quick. Answer in the user's
language.
