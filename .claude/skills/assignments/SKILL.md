---
description: Lists the assignments not submitted yet, ordered by urgency. Use it when the user asks what they have to hand in, what is due or what is overdue.
argument-hint: "[course]"
allowed-tools: mcp__campus__list_assignments mcp__campus__assignment_details
---

Requested course (empty = all): $ARGUMENTS

1. Call `mcp__campus__list_assignments` with that course.
2. For the ones due in the next 7 days and the overdue ones, look at
   `mcp__campus__assignment_details`: the due date and the cut-off date can differ, and an
   overdue one without a cut-off may still accept submissions.
3. Answer with dates as weekday, day and time, in this order and without empty groups:
   - **Next 7 days**: what each one asks for, in one sentence.
   - **Overdue but maybe still accepting submissions**.
   - **Later** and **no date**, one line per assignment.
   - **Overdue and closed**: names only.
   - Other campus dates, if any falls in the next 7 days.
4. End by reminding that this is the data of the last synchronisation and `/sync` updates it.

Do not call `sync_campus`. The status "not submitted" is the one from the last synchronisation:
do not state that they have not submitted something since. Answer in the user's language.
