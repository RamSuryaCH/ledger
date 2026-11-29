# Ledger

Ledger is a local command-line log of personal work. It keeps deadlines and
applications in one list, and it records each AI agent run as a commit-like
entry: the prompt, the output, and a snapshot of the files that changed. Runs
form a history with branches, and you can diff any two runs. Everything stays
on your machine. Ledger makes no network calls.

Off Campus code: PXKN2X

## Install

Requires Python 3.10 or newer. macOS is the primary target. Linux works too.

```sh
pipx install git+https://github.com/RamSuryaCH/ledger
```

From a clone, for development:

```sh
pip install -e .
```

## Quickstart

```sh
cd ~/grants
ledger init                                   # creates ./.ledger
ledger track add "Grant application" --due 2026-12-04 --kind application
ledger track add "Conference talk CFP" --due 2026-12-02
ledger track list                             # open items, soonest first
ledger track nudge --lead-days 3              # what is due in the next 3 days

ledger log record --prompt "Draft the budget table" \
                  --output-file answer.md --files budget.md
ledger log                                    # runs on the current branch
ledger log diff <older-hash> <newer-hash>     # prompt, output and file diffs
ledger log branch create try-shorter
ledger log branch switch try-shorter
ledger status                                 # location, tip, recent runs, nudges
```

## Demo

A recorded session of `init`, `track`, `log`, `diff`, `branch`, and `status`:

![Ledger v0.1 terminal demo](docs/demo.gif)

Plain transcript: [docs/demo.txt](docs/demo.txt). The script behind the recording is [docs/demo.sh](docs/demo.sh).

## Command reference

Track items (deadlines and applications):

| Command | Purpose |
| --- | --- |
| `ledger track add TITLE [--due YYYY-MM-DD] [--kind deadline\|application] [--notes TEXT]` | Add an item. Status starts as `open`. |
| `ledger track list [--status STATUS] [--kind KIND]` | List items sorted by due date, undated last. Hides `done` and `dropped` unless `--status` is given. |
| `ledger track timeline` | All items, including done and dropped, in due-date order. |
| `ledger track update ID [--status S] [--due D] [--title T] [--notes N] [--kind K]` | Change fields on an item. |
| `ledger track done ID` | Set status to `done`. |
| `ledger track remove ID` | Delete an item. |
| `ledger track nudge [--lead-days N] [--no-notify]` | Show open items that are overdue or due within N days. N defaults to `nudge_lead_days` in config. |

Statuses: `open`, `submitted`, `done`, `dropped`. Kinds: `deadline` (default),
`application`.

Runs:

| Command | Purpose |
| --- | --- |
| `ledger log record --prompt TEXT \| --prompt-file PATH` | Record a run. The prompt is required. |
| `  --output TEXT \| --output-file PATH` | Output. If neither is given and stdin is piped, stdin is the output. |
| `  --files PATH [PATH ...]` | Files to snapshot. Without this flag, Ledger snapshots the tracked files that differ from `HEAD` in a git repository. Untracked files are skipped. |
| `ledger log`, `ledger log list` | Runs on the current branch, newest first. The tip is marked `HEAD`. |
| `ledger log show HASH` | Full detail for one run, including the branches that point at it. Long output goes through a pager on a terminal. |
| `ledger log diff A B` | Unified diffs of the prompt, the output, and each file that differs. Added and removed files diff against `/dev/null`. |
| `ledger log branch`, `ledger log branch list` | List branches. The current one is marked `*`. |
| `ledger log branch create NAME` | Create a branch at the current tip. |
| `ledger log branch switch NAME` | Make a branch current. New runs go to it. |

Other:

| Command | Purpose |
| --- | --- |
| `ledger init [--global]` | Create `./.ledger`, or the home ledger with `--global`. |
| `ledger status` | Data root, branch and tip, last five runs, open items, and nudges. |
| `ledger --version` / `-V` | Print the version. |
| `ledger -h` | Help. |
| `ledger spend`, `ledger ship` | Stubs for v0.2. |

A hash argument accepts the full 64-character hash or any unique prefix of at
least 4 characters. An ambiguous or unknown prefix is an error.

Branch names may use letters, digits, `.`, `_`, `-` and `/`. They cannot start
with `-`, `.` or `/`, cannot end with `/` or `.`, and cannot contain `..` or
`//`.

Notifications: when `ledger track nudge` or `ledger status` finds nudges and
`notify` is true in config, Ledger shows a macOS notification through
`osascript`. On Linux, or when `osascript` is missing or fails, Ledger prints
the same text and continues.

## Data layout

Ledger finds its data in this order:

1. A `.ledger/` directory in the current directory or any parent directory.
   This is a project ledger. Create one with `ledger init`.
2. `$LEDGER_HOME` if it is set and exists. If it is set but missing, it is not used.
3. `~/.ledger/`, the home ledger. Create it with `ledger init --global`
   (which uses `$LEDGER_HOME` when set).

If none of these exists, commands exit with an error that says how to create one.

A ledger directory contains:

```
config.json        {"nudge_lead_days": 3, "notify": true}
track.json         {"items": [...], "next_id": N}
HEAD               name of the current branch, e.g. "main"
refs/heads/NAME    tip run hash for branch NAME, empty if the branch has no runs
objects/ab/cdef... content-addressed objects, zlib-compressed
```

Objects work like Git objects. Each object is stored under its SHA-256 hash,
computed over `type`, NUL, the byte length, a newline, and the body. There are
two types:

- `blob`: the raw bytes of a snapshotted file.
- `run`: compact JSON with sorted keys:
  `{"files":[{"hash":"...","path":"..."}],"output":"...","parent":"..." or null,"prompt":"...","timestamp":"2026-11-29T13:18:10Z"}`.

Runs point to their parent run. A branch ref holds the tip. Blobs are copies,
so editing a file after recording does not change what `show` or `diff`
report. Ledger has no packfiles and no garbage collection in v0.1.

File paths in a run are relative to the directory where `ledger log record`
ran. Git-detected paths are found relative to the repository root and then
stored relative to that same directory.

Data stays local. Keep `.ledger/` out of version control. The project
`.gitignore` already does this for this repository.

## Roadmap

- v0.2 `spend`: total AI and Kiro credit use from logged runs, with budget warnings.
- v0.2 `ship`: turn the week's work into LinkedIn and X drafts and a static proof-of-work page.

## Development

```sh
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest -q
```

The tests use temporary directories and set `HOME` and `LEDGER_HOME`, so they
do not touch your real ledger. They make no network calls.

## License

MIT. See [LICENSE](LICENSE).
