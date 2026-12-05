# User guide

**English** · [Español](USER_GUIDE.es.md)

What you can ask, what each command does, and how it works inside. To install it, see the
[README](README.md).

## In a minute

| I want to… | I type |
|---|---|
| Get the latest from the campus | `/sync` |
| Know what is new | `/whats-new` |
| See what is due in 5 days | `/due-soon` |
| See all my assignments | `/assignments` |
| Find something in my notes | "Where do my notes explain cell division?" |
| Change campus | `uv run setup_campus.py` in a terminal |

The commands work in any Claude Code chat opened in the project folder. You can also ask in your own
words and in your own language: Claude uses the same tools.

## What MCP is

MCP is the standard way to give tools to Claude. The `campus` server is a Python program Claude Code
starts by itself. There are three pieces:

1. **The `campus/` library**: talks to Moodle, keeps the data in SQLite and turns the materials into
   text.
2. **The MCP server `mcp_server/campus_server.py`**: offers the library to Claude as six tools.
3. **The skills in `.claude/skills/`**: instructions that tell Claude which tools to use and in what
   order. They are the `/` commands.

Only `/sync` connects to the campus. Everything else reads what is already on your computer.

## Commands (skills)

| Command | What it does | Can Claude start it alone? |
|---|---|---|
| `/sync` | Connects to the campus, downloads what is new, turns it into text and counts the changes. Does not mark them as seen | No |
| `/whats-new [course]` | Reads the changes and the new materials and summarises them. At the end it asks whether to mark them as seen | Yes |
| `/due-soon` | Table of the assignments not submitted from today to 5 days ahead. Does not open the descriptions: it is the quick one | Yes |
| `/assignments [course]` | Every assignment not submitted, by urgency, with what the close ones ask for and whether the overdue ones still accept submissions | Yes |

`[course]` is optional and part of the name is enough: `/assignments biology`.

**It never submits anything on the campus.** You do that.

## Tools of the `campus` server

This is what Claude uses underneath. You do not need to type them.

| Tool | What it does | Uses the internet? |
|---|---|---|
| `sync_campus` | Synchronises the courses you follow and turns what is new into text. Never two at once | **Yes** |
| `list_changes` | Changes you have not seen. With `mark_seen` it marks them as seen | No |
| `list_assignments` | Assignments by date, with id and status, and other campus dates | No |
| `assignment_details` | Dates, status, description and attachments of one assignment | No |
| `search_materials` | Looks for words in materials and descriptions, and gives file and page. At most 20 results, course materials first | No |
| `read_material` | Reads a material as text, in pieces if it is long. Only `.md` files of the active campus | No |

**Searching well:** the search is literal. All the words must be on the same page. It ignores accents
and capitals, but it does not understand synonyms. If nothing comes up, try fewer words or the term in
another language.

## Several campuses

Each campus keeps its data in its own folder, `campuses/<campus>/`. Only one is active at a time:

- `uv run setup_campus.py` lists the campuses you have set up. Type a number to switch, or a new
  address to add one.
- The CLI and Claude always work with the active campus. No restart is needed after switching.
- Each campus has its own token in the keyring: switching does not ask for your password again
  unless that token has expired.

## Terminal commands

They do the same without Claude. From the project folder:

| Command | What for |
|---|---|
| `uv run setup_campus.py` | Choose or add a campus and log in. Use it when the token expires |
| `uv run -m campus.command_line courses` | See your courses and which ones you follow |
| `uv run -m campus.command_line courses --follow ID ID` | Choose the courses to synchronise. List all the ones you want |
| `uv run -m campus.command_line sync` | Synchronise |
| `uv run -m campus.command_line changes` | See the changes (`--mark-seen` marks them as seen) |
| `uv run -m campus.command_line assignments` | See assignments and dates |
| `uv run -m campus.command_line extract --all` | Redo all the texts |
| `uv run pytest` | Run the tests |

## Where everything is

| Folder | Content | In git? |
|---|---|---|
| `config.toml` | Your campuses and the active one | No |
| `campuses/<campus>/files/` | Original campus files, by course, in `Assignments` and `Materials` | No |
| `campuses/<campus>/text/` | The same in Markdown, to search and read | No |
| `campuses/<campus>/state.db` | Database with courses, assignments, dates and changes | No |
| `campus/`, `mcp_server/`, `.claude/skills/`, `tests/` | The code | Yes |

Turned into text: PDF, DOCX, PPTX, ODT, TXT, MD, HTML, code files and ZIP. If a document has almost no
text, its `.md` says `OPEN THE ORIGINAL`.

## Security

- The password is not stored. The token is in the system keyring, not in a file.
- The Moodle client only accepts six functions, all of them read-only. There is no function to submit.
- Participants, forums and messages are not synchronised.
- The browser and desktop control are blocked for Claude in this project.
- It waits 1 second between requests and identifies itself as `campus-lens/0.1 personal use`.

## Limitations

- Dates and statuses are those of the **last synchronisation**.
- "0 changes" does not mean everything stays the same: submitting an assignment is not a change.
- The status of assignments that were due more than 30 days ago is only checked again if they are
  still not submitted and have not closed.
- Scanned PDFs and images cannot be searched.

## If something fails

| Problem | Solution |
|---|---|
| "No campus is configured yet" | `uv run setup_campus.py` in your terminal |
| "The token has expired" or "There is no saved token" | `uv run setup_campus.py` in your terminal. Never type your password in the chat |
| "The campus has access through the mobile API turned off" or "…that is SSO" | That campus cannot be used with this tool |
| "The campus redirects to…" | Type the address it shows |
| "A synchronisation is already running" | Wait for it to finish |
| "Could not connect" | Check your connection and whether the campus opens in the browser |
| The `/` commands do not appear | Open the chat in the project folder |
| The `campus` server does not appear | Open a new chat in the project folder and accept the server if asked |
| A course is missing | `uv run -m campus.command_line courses --follow …` with the ids of all of them, then `/sync` |
