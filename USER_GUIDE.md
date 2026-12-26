# User guide

**English** · [Español](USER_GUIDE.es.md)

What you can ask, what each command does, and how it works inside. To install it, see the
[README](README.md).

## In a minute

| I want to… | I type |
|---|---|
| Choose which courses to follow | `/courses` |
| Get the latest from the campus | `/sync` |
| Know what is new | `/whats-new` |
| See what is due in 5 days | `/due-soon` |
| See all my assignments | `/assignments` |
| See my grades and feedback | `/grades` |
| Know how many more hours I can miss | `/attendance` |
| Find something in my notes | "Where do my notes explain cell division?" |
| Change campus | `uv run setup_campus.py` in a terminal |
| Update campus-lens | "Is there a new version?" |

The commands work in any Claude Code chat opened in the project folder. You can also ask in your own
words and in your own language: Claude uses the same tools.

## What MCP is

MCP is the standard way to give tools to Claude. The `campus` server is a Python program Claude Code
starts by itself. There are three pieces:

1. **The `campus/` library**: talks to Moodle, keeps the data in SQLite and turns the materials into
   text.
2. **The MCP server `mcp_server/campus_server.py`**: offers the library to Claude as fourteen tools.
3. **The skills in `.claude/skills/`**: instructions that tell Claude which tools to use and in what
   order. They are the `/` commands.

Only `/sync` and `/courses` connect to the campus. Everything else reads what is already on your
computer.

## Commands (skills)

| Command | What it does | Can Claude start it alone? |
|---|---|---|
| `/courses [what you want]` | Shows your courses with checkboxes to mark the ones you follow. In the desktop app, press the button and send the message it writes. You can also say it: `/courses add biology and drop history`. It deletes nothing you already downloaded | Yes |
| `/sync` | Connects to the campus, downloads what is new, turns it into text and counts the changes. Does not mark them as seen | No |
| `/whats-new [course]` | Reads the changes and the new materials and summarises them. At the end it asks whether to mark them as seen | Yes |
| `/due-soon` | Table of the assignments not submitted from today to 5 days ahead. Does not open the descriptions: it is the quick one | Yes |
| `/assignments [course]` | Every assignment not submitted, by urgency, with what the close ones ask for and whether the overdue ones still accept submissions | Yes |
| `/grades [course]` | Your grades, newest first, and what the teacher says in the feedback | Yes |
| `/attendance [course]` | Attendance % and hours of absence left. The first time it asks you for the module's total hours, the % required and the hours you have missed | Yes |

`[course]` is optional and part of the name is enough: `/assignments biology`.

**It never submits anything on the campus.** You do that.

## Add your own commands

A skill is a text file with instructions, so you can add as many as you want: to make notes, flashcards,
practice exams, a study plan… The easiest way is to ask Claude in the chat:

> Create a skill called `study-notes` in this project that makes notes about a topic from my course
> materials, citing the file and the page.

Or write it yourself in `.claude/skills/study-notes/SKILL.md`. The folder name is the command:

```markdown
---
description: Makes study notes about a topic from the course materials. Use it when the user asks for notes or a summary to study.
argument-hint: "<topic>"
allowed-tools: mcp__campus__search_materials mcp__campus__read_material
---

Topic: $ARGUMENTS

1. Find the topic with `mcp__campus__search_materials`, trying several words, and read the pages
   with `mcp__campus__read_material`.
2. Write the notes: main ideas, definitions, one example and five questions to review. Cite the
   file and the page of each part. If something is not in the materials, say so.
3. Save them in the `notes` folder of the active campus, inside `campuses/`, as `<topic>.md`.
```

Then type `/study-notes photosynthesis`. If the command does not appear, open a new chat.

- Save what they create inside `campuses/`: git ignores that folder, so your notes and your teachers'
  materials are not uploaded by accident.
- Do not edit the `text/` folder: it is generated again.
- Your skills have the same limits: they cannot submit anything on the campus either.

## Tools of the `campus` server

This is what Claude uses underneath. You do not need to type them.

| Tool | What it does | Uses the internet? |
|---|---|---|
| `list_courses` | Your courses, with their id and whether you follow them | **Yes** |
| `follow_courses` | Changes which courses you follow (only on your computer) | No |
| `sync_campus` | Synchronises the courses you follow and turns what is new into text. Never two at once | **Yes** |
| `list_changes` | Changes you have not seen. With `mark_seen` it marks them as seen | No |
| `list_assignments` | Assignments by date, with id and status, and other campus dates | No |
| `assignment_details` | Dates, status, description and attachments of one assignment | No |
| `search_materials` | Looks for words in materials and descriptions, and gives file and page. At most 20 results, course materials first | No |
| `read_material` | Reads a material as text, in pieces if it is long. Only `.md` files of the active campus | No |
| `list_grades` | Your grades by course, with the teacher's feedback | No |
| `attendance_status` | Attendance % and hours you can still miss, by course | No |
| `set_attendance` | Saves the hours you give it for one course (only on your computer) | No |
| `check_update` | Says whether there is a new version of campus-lens and what it brings | GitHub only |
| `install_update` | Installs it. Claude Code always asks you for permission | GitHub only |
| `skip_update` | Stops offering you that version, until the next one | No |

**Searching well:** the search is literal. All the words must be on the same page. It ignores accents
and capitals, but it does not understand synonyms. If nothing comes up, try fewer words or the term in
another language.

## Synchronising and disk space

**How often does it synchronise by itself?** Never. It only connects to the campus when you type
`/sync` (or the terminal command). Until then you see the data of the last time.

**How long does it take?** The first time, several minutes: it downloads every file one by one. After
that it only downloads what is new. Following only this year's courses is what saves the most time.

**What happens if there is no disk space?** It always leaves 500 MB free. The files that do not fit are
not downloaded, and it tells you how many. Dates, assignments and grades are updated anyway, because they
take almost nothing. Free some space and type `/sync` again: it only downloads what is missing.

Files over 50 MB are never downloaded.

## New versions

When you open a chat, new or old, and at most once a day, campus-lens asks GitHub whether there is a new
version. If there is, Claude tells you what it brings and lets you choose:

- **Install it now**: Claude Code asks for permission, downloads it and installs it. You can go on in the
  same chat, and the other open ones start using it too. Only if it needs new libraries will it tell you
  to open a new chat.
- **Not now**: nothing changes. It asks again another day.
- **Do not ask until the next version**: it does not offer you that one again. If you change your mind, ask
  Claude to update campus-lens.

Your courses, downloads, settings and own skills are kept. If you had edited the project's own files, it
depends on how you installed it:

- **With `git clone`**: if your changes clash with the new version, nothing is installed and it tells you.
- **From a ZIP**: they are replaced, and the previous ones stay in `previous_versions/<version>.zip`.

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
| `uv run -m campus.command_line grades` | See your grades and the feedback |
| `uv run -m campus.command_line attendance` | See attendance by course |
| `uv run -m campus.command_line attendance --course ID --hours 160 --required 80 --missed 6` | Save a course's attendance data |
| `uv run -m campus.command_line functions` | See which Moodle functions your campus allows |
| `uv run -m campus.command_line report` | See what your campus uses, only in counts: no names, no grades. Handy to suggest improvements |
| `uv run -m campus.command_line extract --all` | Redo all the texts |
| `uv run -m campus.command_line update` | Look for a new version and install it if you agree |
| `uv run pytest` | Run the tests |

## Where everything is

| Folder | Content | In git? |
|---|---|---|
| `config.toml` | Your campuses and the active one | No |
| `campuses/<campus>/files/` | Original campus files, by course, in `Assignments` and `Materials` | No |
| `campuses/<campus>/text/` | The same in Markdown, to search and read | No |
| `campuses/<campus>/state.db` | Database with courses, assignments, dates, grades, attendance and changes | No |
| `previous_versions/` | Files replaced by an update, if you installed it from a ZIP | No |
| `campus/`, `mcp_server/`, `.claude/skills/`, `tests/` | The code | Yes |

Turned into text: PDF, DOCX, PPTX, ODT, TXT, MD, HTML, code files and ZIP. If a document has almost no
text, its `.md` says `OPEN THE ORIGINAL`.

## Security

- The password is not stored. The token is in the system keyring, not in a file.
- The Moodle client only accepts seven functions, all of them read-only. There is no function to submit.
- Participants, forums and messages are not synchronised.
- The browser and desktop control are blocked for Claude in this project.
- It makes one request at a time, 5 per second at most, and identifies itself as
  `campus-lens/0.1 personal use`.
- Looking for a new version sends GitHub nothing about you or your campus.

## Limitations

- Dates and statuses are those of the **last synchronisation**.
- "0 changes" does not mean everything stays the same: submitting an assignment is not a change.
- The status of assignments that were due more than 30 days ago is only checked again if they are
  still not submitted and have not closed.
- Scanned PDFs and images cannot be searched.
- Grades only appear once the teacher releases them, and only if the course shows the grade report.
- Attendance is calculated from the hours you type in: standard Moodle does not record absences. The
  % is counted over all the hours of the module.

## If something fails

| Problem | Solution |
|---|---|
| "No campus is configured yet" | `uv run setup_campus.py` in your terminal |
| "The token has expired" or "There is no saved token" | `uv run setup_campus.py` in your terminal. Never type your password in the chat |
| "The campus has access through the mobile API turned off" | That campus cannot be used with this tool |
| "Moodle returned an error: … [invalidlogin]" | If you log in on the website with a button, run `uv run setup_campus.py` again and choose that button. Do not keep trying passwords |
| "The link is…" when logging in with the browser | Run `uv run setup_campus.py` again and copy the whole link from the new page |
| "The campus says its address is…" | Type the address it shows |
| "The campus redirects to…" | Type the address it shows |
| "The campus did not return JSON" | Type the address of the campus home page, without `/login` or `/my` |
| "Disk space: … files were not downloaded" or "No space left on device" | Free some space and type `/sync` again |
| "No such file or directory", "WinError 3" or "WinError 206" when synchronising on Windows | The path is too long. Move the `campus-lens` folder somewhere shorter, such as `C:\campus-lens` |
| "Permission denied", "WinError 5" or "WinError 32" with a file | Close it in the other program and type `/sync` again |
| "A synchronisation is already running" | Wait for it to finish |
| "The campus asks to go slower" | Wait as long as it says and type `/sync` again: it goes on from where it was |
| "Could not connect" | Check your connection and whether the campus opens in the browser |
| "Git could not update this copy" | You have edited the project's own files. Ask Claude to help you keep your changes, or install it again in another folder |
| "Could not save the update" | Free some space or close the file it names, and install it again |
| "This chat keeps the previous version of campus-lens" | Open a new chat to use the new one |
| The `campus` server does not appear after an update | Close every Claude Code chat, run `uv sync` in the project folder and open a new one |
| The `/` commands do not appear | Open the chat in the project folder |
| The `campus` server does not appear | Open a new chat in the project folder and accept the server if asked |
| A course is missing | `/courses` to follow it, then `/sync` |
