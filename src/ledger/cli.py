"""Typer command wiring. Logic lives in the other modules."""

from __future__ import annotations

import functools
import pydoc
import sys
from itertools import islice
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from . import __version__, config, logstore, notify, track
from .dates import today_local
from .errors import LedgerError
from .paths import display_path, global_home, resolve_data_root

CONTEXT = {"help_option_names": ["-h", "--help"]}
PAGER_LINE_THRESHOLD = 40
RECENT_RUNS = 5

app = typer.Typer(
    name="ledger",
    help="Local-first log of personal work, kept the way Git keeps code.",
    no_args_is_help=True,
    add_completion=False,
    context_settings=CONTEXT,
)
track_app = typer.Typer(
    help="Track deadlines and applications.", no_args_is_help=True, context_settings=CONTEXT
)
log_app = typer.Typer(help="Record and inspect agent runs.", context_settings=CONTEXT)
branch_app = typer.Typer(help="List, create, and switch branches.", context_settings=CONTEXT)
app.add_typer(track_app, name="track")
app.add_typer(log_app, name="log")
log_app.add_typer(branch_app, name="branch")


def _guard(fn):
    """Turn LedgerError into a one-line message and exit status 1."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except LedgerError as exc:
            typer.echo(f"ledger: error: {exc}", err=True)
            raise typer.Exit(code=1) from None

    return wrapper


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"ledger {__version__}")
        raise typer.Exit()


@app.callback()
def _main(
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        callback=_version_callback,
        is_eager=True,
        help="Show the version and exit.",
    ),
) -> None:
    """Local-first log of personal work."""


# ---------------------------------------------------------------- helpers


def _first_line(text: str, limit: int = 60) -> str:
    line = text.strip().splitlines()[0] if text.strip() else ""
    return line if len(line) <= limit else line[: limit - 3] + "..."


def _print_items(items: list[dict]) -> None:
    if not items:
        typer.echo("No items.")
        return
    table = Table(show_header=True, header_style="bold")
    table.add_column("id", justify="right", no_wrap=True)
    table.add_column("due", no_wrap=True)
    table.add_column("kind", no_wrap=True)
    table.add_column("status", no_wrap=True)
    table.add_column("title", overflow="fold")
    for item in items:
        table.add_row(
            str(item["id"]),
            item["due"] or "-",
            item["kind"],
            item["status"],
            escape(item["title"]),
        )
    Console().print(table)


def _print_nudges(nudges: list[tuple[int, dict]], lead_days: int) -> None:
    if not nudges:
        typer.echo(f"No open items due within {lead_days} day(s).")
        return
    for delta, item in nudges:
        typer.echo(f"  #{item['id']}  {item['due']}  {track.describe_nudge(delta)}  {item['title']}")


def _notify_nudges(nudges: list[tuple[int, dict]]) -> None:
    """Fire a macOS notification. Failures are ignored; the text was already printed."""
    if not nudges:
        return
    title, message = track.notification_text(nudges)
    notify.notify(title, message)


def _read_text_file(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise LedgerError(f"cannot read {path}: {exc}") from None


def _combine(text: Optional[str], path: Optional[str]) -> Optional[str]:
    """Join --X TEXT and --X-file PATH values. Returns None when both are empty."""
    parts: list[str] = []
    if text is not None:
        parts.append(text)
    if path is not None:
        parts.append(_read_text_file(path))
    if not parts:
        return None
    value = parts[0] if len(parts) == 1 else "\n".join(p.rstrip("\n") for p in parts)
    return value if value.strip() else None


def _output_value(output: Optional[str], output_file: Optional[str]) -> Optional[str]:
    if output is None and output_file is None:
        if sys.stdin is not None and not sys.stdin.isatty():
            value = sys.stdin.read()
            return value if value.strip() else None
        return None
    return _combine(output, output_file)


def _emit(text: str) -> None:
    """Print through a pager only when attached to a terminal and the text is long."""
    if sys.stdout.isatty() and text.count("\n") > PAGER_LINE_THRESHOLD:
        pydoc.pager(text)
    else:
        typer.echo(text, nl=False)


# ---------------------------------------------------------------- init and status


@app.command()
@_guard
def init(
    global_: bool = typer.Option(
        False, "--global", help="Create the home ledger (~/.ledger or $LEDGER_HOME)."
    ),
) -> None:
    """Create a ledger in the current directory, or the home ledger with --global."""
    root = global_home() if global_ else Path.cwd() / ".ledger"
    if root.exists():
        typer.echo(f"Ledger already exists at {display_path(root)}")
        return
    config.init_layout(root)
    typer.echo(f"Initialized ledger at {display_path(root)}")


@app.command()
@_guard
def status() -> None:
    """Show the data root, branch, recent runs, open items and nudges."""
    root = resolve_data_root()
    cfg = config.load(root)
    branch = logstore.current_branch(root)
    tip = logstore.read_ref(root, branch)
    typer.echo(f"Data root: {display_path(root)}")
    typer.echo(f"Branch:    {branch}")
    typer.echo(f"Tip:       {tip[:12] if tip else '(no runs yet)'}")
    typer.echo("")
    typer.echo("Recent runs:")
    recent = list(islice(logstore.iter_history(root, tip), RECENT_RUNS))
    if not recent:
        typer.echo("  (none)")
    for digest, run in recent:
        typer.echo(f"  {digest[:12]}  {run['timestamp']}  {_first_line(run['prompt'])}")
    typer.echo("")
    typer.echo("Open items:")
    open_items = [i for i in track.list_items(root) if i["status"] == "open"]
    if not open_items:
        typer.echo("  (none)")
    for item in open_items[:RECENT_RUNS]:
        typer.echo(f"  #{item['id']}  {item['due'] or '-'}  {item['title']}")
    typer.echo("")
    lead = cfg["nudge_lead_days"]
    nudges = track.nudges(track.load(root)["items"], today_local(), lead)
    typer.echo("Nudges:")
    _print_nudges(nudges, lead)
    if nudges and cfg["notify"]:
        _notify_nudges(nudges)


# ---------------------------------------------------------------- track


@track_app.command("add")
@_guard
def track_add(
    title: str = typer.Argument(..., help="Item title."),
    due: Optional[str] = typer.Option(None, "--due", help="Due date, YYYY-MM-DD."),
    kind: str = typer.Option("deadline", "--kind", help="deadline or application."),
    notes: str = typer.Option("", "--notes", help="Free-form notes."),
) -> None:
    """Add a track item."""
    root = resolve_data_root()
    item = track.add(root, title, due=due, kind=kind, notes=notes)
    typer.echo(f"Added #{item['id']}: {item['title']}")


@track_app.command("list")
@_guard
def track_list(
    status: Optional[str] = typer.Option(
        None, "--status", help="open, submitted, done or dropped. Default hides done and dropped."
    ),
    kind: Optional[str] = typer.Option(None, "--kind", help="deadline or application."),
) -> None:
    """List open items sorted by due date."""
    root = resolve_data_root()
    _print_items(track.list_items(root, status=status, kind=kind))


@track_app.command("timeline")
@_guard
def track_timeline() -> None:
    """List every item, including done and dropped, in due-date order."""
    root = resolve_data_root()
    _print_items(track.timeline(root))


@track_app.command("update")
@_guard
def track_update(
    item_id: int = typer.Argument(..., metavar="ID", help="Item id."),
    status: Optional[str] = typer.Option(None, "--status"),
    due: Optional[str] = typer.Option(None, "--due", help="YYYY-MM-DD."),
    title: Optional[str] = typer.Option(None, "--title"),
    notes: Optional[str] = typer.Option(None, "--notes"),
    kind: Optional[str] = typer.Option(None, "--kind"),
) -> None:
    """Change fields on an item."""
    root = resolve_data_root()
    item = track.update(
        root, item_id, status=status, due=due, title=title, notes=notes, kind=kind
    )
    typer.echo(f"Updated #{item['id']}: {item['title']} [{item['status']}]")


@track_app.command("done")
@_guard
def track_done(item_id: int = typer.Argument(..., metavar="ID", help="Item id.")) -> None:
    """Mark an item done."""
    root = resolve_data_root()
    item = track.mark_done(root, item_id)
    typer.echo(f"Done #{item['id']}: {item['title']}")


@track_app.command("remove")
@_guard
def track_remove(item_id: int = typer.Argument(..., metavar="ID", help="Item id.")) -> None:
    """Delete an item."""
    root = resolve_data_root()
    item = track.remove(root, item_id)
    typer.echo(f"Removed #{item['id']}: {item['title']}")


@track_app.command("nudge")
@_guard
def track_nudge(
    lead_days: Optional[int] = typer.Option(
        None, "--lead-days", help="Days ahead to include. Default: nudge_lead_days in config."
    ),
    no_notify: bool = typer.Option(False, "--no-notify", help="Do not show a notification."),
) -> None:
    """Show open items due soon or overdue."""
    root = resolve_data_root()
    cfg = config.load(root)
    lead = cfg["nudge_lead_days"] if lead_days is None else lead_days
    if lead < 0:
        raise LedgerError("--lead-days must be zero or more")
    nudges = track.nudges(track.load(root)["items"], today_local(), lead)
    _print_nudges(nudges, lead)
    if nudges and cfg["notify"] and not no_notify:
        _notify_nudges(nudges)


# ---------------------------------------------------------------- log


@log_app.callback(invoke_without_command=True)
@_guard
def _log_group(ctx: typer.Context) -> None:
    if ctx.invoked_subcommand is None:
        _log_list()


def _log_list() -> None:
    root = resolve_data_root()
    branch = logstore.current_branch(root)
    tip = logstore.read_ref(root, branch)
    runs = list(logstore.iter_history(root, tip))
    if not runs:
        typer.echo(f"No runs on branch {branch} yet.")
        return
    typer.echo(f"{'':<4}  {'hash':<12}  {'timestamp':<20}  {'parent':<12}  {'files':>5}  prompt")
    for digest, run in runs:
        marker = "HEAD" if digest == tip else ""
        parent = run["parent"][:12] if run["parent"] else "-"
        typer.echo(
            f"{marker:<4}  {digest[:12]:<12}  {run['timestamp']:<20}  {parent:<12}  "
            f"{len(run['files']):>5}  {_first_line(run['prompt'])}"
        )


@log_app.command("record")
@_guard
def log_record(
    prompt: Optional[str] = typer.Option(None, "--prompt", help="Prompt text."),
    prompt_file: Optional[str] = typer.Option(None, "--prompt-file", help="Read prompt from a file."),
    output: Optional[str] = typer.Option(None, "--output", help="Output text."),
    output_file: Optional[str] = typer.Option(None, "--output-file", help="Read output from a file."),
    files: Optional[list[str]] = typer.Option(
        None,
        "--files",
        help="Files to snapshot: --files PATH [PATH ...]. Default: git changes vs HEAD.",
    ),
    extra: Optional[list[str]] = typer.Argument(
        None, metavar="[PATH]...", help="More paths for --files."
    ),
) -> None:
    """Record a run on the current branch. Output is read from stdin when not given."""
    root = resolve_data_root()
    if extra and files is None:
        raise LedgerError(
            f"unexpected argument(s): {' '.join(extra)}. File paths need --files."
        )
    prompt_value = _combine(prompt, prompt_file)
    if prompt_value is None:
        raise LedgerError("a prompt is required: use --prompt or --prompt-file")
    output_value = _output_value(output, output_file)
    if output_value is None:
        raise LedgerError(
            "an output is required: use --output, --output-file, or pipe it on stdin"
        )
    explicit = None
    if files is not None:
        explicit = list(files) + list(extra or [])
    cwd = Path.cwd()
    paths = logstore.collect_paths(explicit, cwd)
    digest, warnings = logstore.record_run(root, prompt_value, output_value, paths, cwd)
    for warning in warnings:
        typer.echo(f"warning: {warning}", err=True)
    branch = logstore.current_branch(root)
    typer.echo(f"Recorded {digest[:12]} on {branch}")
    typer.echo(digest)


@log_app.command("list")
@_guard
def log_list() -> None:
    """List runs on the current branch, newest first."""
    _log_list()


@log_app.command("show")
@_guard
def log_show(
    prefix: str = typer.Argument(..., metavar="HASH", help="Full hash or unique prefix."),
) -> None:
    """Show one run."""
    root = resolve_data_root()
    digest = logstore.resolve_run(root, prefix)
    run = logstore.load_run(root, digest)
    branches = logstore.branches_at(root, digest)
    lines = [
        f"Run:       {digest}",
        f"Parent:    {run['parent'] or '(none)'}",
        f"Date:      {run['timestamp']}",
        f"Branches:  {', '.join(branches) if branches else '(none)'}",
        f"Files:     {len(run['files'])}",
    ]
    for entry in run["files"]:
        lines.append(f"  {entry['path']}  {entry['hash'][:12]}")
    lines += ["", "Prompt:", run["prompt"], "", "Output:", run["output"]]
    _emit("\n".join(lines) + "\n")


@log_app.command("diff")
@_guard
def log_diff(
    first: str = typer.Argument(..., metavar="A", help="Older run (hash or prefix)."),
    second: str = typer.Argument(..., metavar="B", help="Newer run (hash or prefix)."),
) -> None:
    """Show diffs of prompt, output and file contents between two runs."""
    root = resolve_data_root()
    a = logstore.resolve_run(root, first)
    b = logstore.resolve_run(root, second)
    text = logstore.diff_runs(root, a, b)
    if not text:
        typer.echo("No differences.")
        return
    _emit(text)


@branch_app.callback(invoke_without_command=True)
@_guard
def _branch_group(ctx: typer.Context) -> None:
    if ctx.invoked_subcommand is None:
        _branch_list()


def _branch_list() -> None:
    root = resolve_data_root()
    current = logstore.current_branch(root)
    for name in logstore.list_branches(root):
        marker = "*" if name == current else " "
        tip = logstore.read_ref(root, name)
        typer.echo(f"{marker} {name}  {tip[:12] if tip else '(no runs)'}")


@branch_app.command("list")
@_guard
def branch_list() -> None:
    """List branches. The current branch is marked with *."""
    _branch_list()


@branch_app.command("create")
@_guard
def branch_create(name: str = typer.Argument(..., help="New branch name.")) -> None:
    """Create a branch at the current tip."""
    root = resolve_data_root()
    logstore.create_branch(root, name)
    typer.echo(f"Created branch {name}")


@branch_app.command("switch")
@_guard
def branch_switch(name: str = typer.Argument(..., help="Branch to switch to.")) -> None:
    """Make another branch current. New runs go to it."""
    root = resolve_data_root()
    logstore.switch_branch(root, name)
    typer.echo(f"Switched to branch {name}")


# ---------------------------------------------------------------- stubs


@app.command()
def spend() -> None:
    """Credit totals and budget warnings (coming in v0.2)."""
    typer.echo(
        "ledger spend is coming in v0.2. It will total AI and Kiro credit use "
        "from logged runs and warn when a budget is exceeded."
    )


@app.command()
def ship() -> None:
    """Drafts and a proof-of-work page from the week's work (coming in v0.2)."""
    typer.echo(
        "ledger ship is coming in v0.2. It will turn the week's work into "
        "LinkedIn and X drafts and a static proof-of-work page."
    )


def main() -> None:
    app()


if __name__ == "__main__":
    main()
