---
description: Synchronises the campus and counts what is new.
disable-model-invocation: true
allowed-tools: mcp__campus__sync_campus
---

1. Call `mcp__campus__sync_campus`. The first time it can take several minutes.
   Do not start it twice.
2. Call `mcp__campus__list_changes` **without** `mark_seen`.
3. Answer in a few lines: how many changes there are and which, grouped by course; what was
   downloaded; and the errors, as the tool returns them.

- Do not mark anything as seen and do not read the materials yet: `/whats-new` does that.
- If the campus asks to go slower, say how long to wait and do not try again by yourself.
- If the token has expired, tell the user to run `uv run setup_campus.py` in their terminal.
  Never ask for credentials in the chat.
- Answer in the user's language.
