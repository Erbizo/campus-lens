---
description: Calculates the user's attendance percentage and how many more hours they can miss in each course. Use it when they ask about absences, attendance or how much they can still miss.
argument-hint: "[course]"
allowed-tools: mcp__campus__attendance_status mcp__campus__set_attendance
---

Requested course (empty = all): $ARGUMENTS

1. Call `mcp__campus__attendance_status` with that course.
2. For a course with no data, ask the user for its total hours, the attendance required (%) and
   the hours missed so far. Do not invent them. Save them with `mcp__campus__set_attendance`.
3. If the user tells you new absences ("I missed 2 more hours in X"), add them to what was saved
   and call `mcp__campus__set_attendance` with the new total.
4. Answer by course: attendance %, hours missed of the allowed ones and hours left. Warn clearly
   about any course with 4 hours or fewer left, or already over the limit.
5. Explain once that the percentage is counted over all the hours of the module, and that the
   data is what the user typed in: the campus does not record it.

Answer in the user's language.
