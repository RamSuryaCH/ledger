"""Locate the data root and write files atomically."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from .errors import LedgerError

LEDGER_DIRNAME = ".ledger"


def global_home() -> Path:
    """Where `ledger init --global` creates the home ledger: $LEDGER_HOME if set, else ~/.ledger."""
    env = os.environ.get("LEDGER_HOME")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".ledger"


def find_project_root(start: Path | None = None) -> Path | None:
    """Return the nearest .ledger directory in start or any parent, or None."""
    current = Path(os.path.realpath(start or Path.cwd()))
    for directory in [current, *current.parents]:
        candidate = directory / LEDGER_DIRNAME
        if candidate.is_dir():
            return candidate
    return None


def resolve_data_root(start: Path | None = None) -> Path:
    """Project .ledger first, then $LEDGER_HOME if it exists, then ~/.ledger."""
    project = find_project_root(start)
    if project is not None:
        return project
    env = os.environ.get("LEDGER_HOME")
    if env and Path(env).expanduser().is_dir():
        return Path(env).expanduser()
    home = Path.home() / ".ledger"
    if home.is_dir():
        return home
    raise LedgerError(
        "no ledger found. Run `ledger init` in a project directory, "
        "or `ledger init --global` for a home ledger."
    )


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write data to a temp file in the same directory, then rename over path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def display_path(path: Path) -> str:
    """Return path with $HOME (or the current home) written as ~."""
    resolved = Path(path).expanduser()
    home = Path.home()
    try:
        relative = resolved.relative_to(home)
    except ValueError:
        return str(path)
    return "~" if str(relative) == "." else f"~/{relative.as_posix()}"

