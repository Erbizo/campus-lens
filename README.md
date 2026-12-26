# campus-lens

**English** · [Español](README.es.md)

A read-only study assistant for any Moodle campus, built on [Claude Code](https://claude.com/claude-code).
It downloads your courses, materials, assignments, due dates and grades, finds what changed since last
time, turns PDFs, Word and PowerPoint files into searchable Markdown, and lets Claude answer questions
about them, always citing the file and the page. It also tells you how many more hours you can miss.

It **never submits anything**: the code can only call Moodle functions that read.

```
You → /due-soon → skill → MCP tool list_assignments → local SQLite → answer
```

## What your campus needs

Only one thing: the **mobile API turned on**, that is, that the official Moodle app works with your
campus. You log in the same way as on the website:

- **With a username and password**, typed in your terminal.
- **With your browser**, if your campus uses SSO (Google, Microsoft or a university page). You log in
  there as always, two-step verification included, and paste the final link in the terminal. This way
  is **new**: this version has been tested with Moodle's public demo, and a student has logged in to a
  real university campus with an equivalent one.

You do not need to find this out by hand. `setup_campus.py` asks Moodle, without logging in, through
the public `tool_mobile_get_public_config` function, and tells you if the campus cannot be used and
why.

## Installation

You need Python 3.12 or newer and, to use it with Claude, [Claude Code](https://claude.com/claude-code)
and [uv](https://docs.astral.sh/uv/) (Claude Code starts the MCP server with uv).

```bash
git clone https://github.com/Erbizo/campus-lens.git   # without Git: Code → Download ZIP on GitHub
cd campus-lens
uv sync                  # install the dependencies (uv's sync, not the campus one)
uv run setup_campus.py   # choose your campus and log in
```

Without uv, with your own Python (`py` on Windows, `python3` on macOS and Linux):

```bash
py -m pip install -e .        # installs the dependencies; -e keeps using this folder
py setup_campus.py
py -m campus.command_line courses
```

Every `uv run …` command in this README works the same as `py …` after that install.

`setup_campus.py`:

1. Asks for your campus address, for example `https://moodle.example.com`. Only `https` is accepted.
   If you already set up several campuses, you choose one by number.
2. Checks that the mobile API is on. Only then is the campus saved in `config.toml` (ignored by git)
   and made active.
3. Asks for your username and password with hidden input and exchanges them for a token, or opens
   your browser if the campus uses SSO. It keeps **only the token**, in your system keyring. The
   password is never stored.
4. Checks that the campus offers the 7 functions the assistant needs. If it does, it says the
   connection was established successfully and shows the next steps; if not, it lists only the
   missing ones.

The next steps are: open Claude Code in this folder, choose your courses with `/courses`, and download
them with `/sync`. Without Claude, the same from the command line:

```bash
uv run -m campus.command_line courses                  # list your courses and their ids
uv run -m campus.command_line courses --follow 12 15   # follow those (replaces the selection)
uv run -m campus.command_line sync                     # download and extract
```

## Updates

When there is a new version, Claude tells you when you open a chat and asks whether to install it, leave
it for another day or skip it. You can go on in the same chat, and your courses, settings and own skills
are kept. Without Claude: `uv run -m campus.command_line update`. See
[New versions](USER_GUIDE.md#new-versions).

## Use from Claude Code

Open Claude Code in the project folder. It starts the `campus` MCP server by itself (accept it the
first time it asks). You can use the skills or just ask in your own words, in any language:

| Skill | What it does |
|---|---|
| `/courses [what you want]` | Shows your courses and changes which ones you follow |
| `/sync` | Connects to the campus, downloads what is new and counts the changes. Only you can start it |
| `/whats-new [course]` | Summarises the changes you have not seen and asks whether to mark them as seen |
| `/due-soon` | Table of what is due in the next 5 days. The quick one |
| `/assignments [course]` | Every assignment not submitted, by urgency |
| `/grades [course]` | Your grades and what the teacher said in the feedback |
| `/attendance [course]` | Attendance % and how many more hours you can miss, from the hours you give it |

You can also add your own, for example to make notes: see
[Add your own commands](USER_GUIDE.md#add-your-own-commands).

The MCP server offers fourteen tools: `list_courses`, `follow_courses`, `sync_campus`, `list_changes`,
`list_assignments`, `assignment_details`, `search_materials`, `read_material`, `list_grades`,
`attendance_status`, `set_attendance`, `check_update`, `install_update` and `skip_update`. Only
`sync_campus` and `list_courses` connect to the campus, and `check_update` and `install_update` to
GitHub; the rest work with what is already on your computer.

Example questions: *"Where do my notes explain photosynthesis?"*, *"What does the lab report ask for
and when is it due?"*

## Use from the command line

Everything works without Claude too:

| Command | What for |
|---|---|
| `uv run setup_campus.py` | Choose or add a campus and log in. Run it again when the token expires |
| `uv run -m campus.command_line courses [--follow ID ...]` | List your courses and choose which to follow |
| `uv run -m campus.command_line sync` | Synchronise the courses you follow |
| `uv run -m campus.command_line changes [--mark-seen]` | Changes not seen yet |
| `uv run -m campus.command_line assignments` | Assignments and other dates |
| `uv run -m campus.command_line grades` | Your grades and the teacher's feedback |
| `uv run -m campus.command_line attendance [--course ID --hours H --required % --missed H]` | Attendance and hours you can still miss; with `--course` it saves that course's data |
| `uv run -m campus.command_line functions` | Moodle functions your campus allows (useful to plan new features) |
| `uv run -m campus.command_line report` | Anonymous summary of what your campus uses (only counts), to share if you want |
| `uv run -m campus.command_line extract [--all]` | Redo the Markdown (sync already does it) |
| `uv run -m campus.command_line update` | Look for a new version of campus-lens and install it if you agree |

## Architecture

```
                 ┌──────────────────────── Claude Code ─────────────────────────┐
                 │  skills (.claude/skills)  →  MCP server (mcp_server/)        │
                 └──────────────────────────────────┬───────────────────────────┘
 setup_campus.py      campus/command_line.py        │
        │                     │                     │
        ▼                     ▼                     ▼
 ┌──────────────────────────── campus/ (library) ──────────────────────────────┐
 │ campus_config   active campus, config.toml, one folder per campus           │
 │ authentication  username+password → token → system keyring                 │
 │ moodle_client   REST client: allow list of read functions, no redirects     │
 │ course_sync     courses, materials, assignments, dates, grades → changes    │
 │ text_extraction PDF, DOCX, PPTX, ODT, HTML, ZIP → Markdown with pages       │
 │ local_database  SQLite                                                      │
 │ updates         new versions of campus-lens, from GitHub                    │
 └─────────────────────────────────────────────────────────────────────────────┘
        │ HTTPS (only sync, courses, functions and setup)
        ▼
   Moodle campus

 campuses/<campus>/state.db   courses, assignments, dates, grades, attendance and changes
 campuses/<campus>/files/     original files, by course, in Assignments/ and Materials/
 campuses/<campus>/text/      the same in Markdown, with "## Page N" to cite them
```

Synchronisation and change detection are deterministic (Python + SQLite, no LLM). Claude only
summarises, explains and searches. Search is literal, over the Markdown files, ignoring accents and
capitals: no embeddings, no RAG.

Each campus has its own folder, database and token, so you can use several campuses without
mixing them up. `setup_campus.py` switches the active one, and the MCP server picks up the change
without restarting.

## Security decisions

- **It never submits work.** `MoodleClient` only accepts the 7 functions in `ALLOWED_FUNCTIONS`, all of
  them read-only. Any other call fails before reaching the network, and a test checks it.
- **The password is never stored.** It is typed with `getpass`, sent by POST (never in the URL) and
  exchanged for a token. The `privatetoken` Moodle returns, which could open a web session, is thrown
  away.
- **With SSO, the password never reaches campus-lens.** You type it in your own browser. The link you
  paste is signed by Moodle, so one from another campus or another attempt is refused. That link works
  like a password: do not share it. It is the same way in the official app uses, but campus-lens is
  not an official tool: check your school's rules.
- **The token lives only in the system keyring**, stored under the campus address.
- **The token only goes to the configured campus.** Redirects are not followed, `https` is mandatory,
  and files are only downloaded if their URL starts with the campus' own `/webservice/pluginfile.php/`,
  computed from the HTTP client itself. If someone edits `config.toml` to point elsewhere, that address
  has no token in the keyring, so there is nothing to send.
- **No data about classmates.** Forums, chats, wikis, glossaries, workshops, participants and messages
  are not synchronised. Authors and user ids are dropped before saving. Only your own grades and
  feedback are kept: no class average, rank, number of students or who marked it.
- **Gentle with the campus:** one request at a time, 5 per second at most, and it stops if the campus
  asks to go slower. An honest User-Agent: `campus-lens/0.1 personal use`.
- **Downloads are never run or unzipped to disk.** ZIP files are read in memory, with limits on number
  of files and size, and encrypted entries are skipped. Office files are size-checked before opening.
- **Campus content is data, not instructions.** The MCP server and the skills say so to Claude, and
  `read_material` can only read `.md` files inside the active campus' `text/` folder.
- **Updates only with your permission.** When you open a chat, at most once a day, it asks GitHub for the
  latest version. That request carries nothing about you, your campus or your token. Nothing is
  downloaded until you say yes, and Claude Code asks for permission every time.
- **No browser and no desktop control.** `.claude/settings.json` denies them to Claude in this project,
  so nothing can be submitted that way either.

## Limitations

- Campuses with the mobile API turned off are not supported. Neither are those that have an SSO
  button which is not OAuth2 and have not set up the app to use the browser.
- Dates and statuses are those of the **last synchronisation**. It never synchronises by itself.
- It always leaves 500 MB of disk free: files that do not fit wait for the next `/sync`.
- Scanned PDFs and images cannot be searched. Their `.md` says `OPEN THE ORIGINAL`.
- Formats that are not extracted (images, `.dwg`, videos…) stay as original files.
- Search is literal: it does not understand synonyms.
- The keyring needs a backend: Windows Credential Manager, macOS Keychain, or a running Secret
  Service (GNOME Keyring, KWallet) on Linux.

## Try it with another campus

1. Run `uv run setup_campus.py` and type the address of the new campus.
2. If it says the mobile API is off, that campus cannot be used. Nothing is saved.
3. If it works, follow some courses, run `sync`, and open Claude Code to ask `/due-soon`.
4. To go back to another campus, run `setup_campus.py` again and pick it by number.

If you do not have an account on a second campus, a public Moodle demo site (see
[moodle.org/demo](https://moodle.org/demo)) may work, if it allows the mobile app login.
`setup_campus.py` will tell you.

## Tests

```bash
uv run pytest
# or, without uv: py -m pip install pytest, then py -m pytest
```

They use no network, no real keyring and no real configuration: Moodle is simulated with
`httpx.MockTransport`, and `tests/conftest.py` makes any test fail if it touches the real keyring
or network.

## License

[MIT](LICENSE)
