"""Runs (the log), branches, and diffs, stored in the object store and refs."""

from __future__ import annotations

import difflib
import json
import os
import re
import subprocess
from collections.abc import Iterator
from pathlib import Path

from . import objects
from .dates import utc_now_iso
from .errors import LedgerError
from .paths import atomic_write_bytes

_BRANCH_RE = re.compile(r"[A-Za-z0-9._/-]+")


# ---------------------------------------------------------------- HEAD and refs


def current_branch(root: Path) -> str:
    head = root / "HEAD"
    if not head.is_file():
        raise LedgerError("HEAD file is missing; the ledger may be corrupt")
    name = head.read_text(encoding="utf-8").strip()
    validate_branch_name(name)
    return name


def validate_branch_name(name: str) -> None:
    ok = (
        bool(_BRANCH_RE.fullmatch(name))
        and not name.startswith(("/", ".", "-"))
        and not name.endswith(("/", "."))
        and ".." not in name
        and "//" not in name
        and not any(p.startswith(".") or p.endswith(".lock") for p in name.split("/"))
    )
    if not ok:
        raise LedgerError(
            f"invalid branch name {name!r}; use letters, digits, '.', '_', '-' and '/'"
        )


def _ref_path(root: Path, name: str) -> Path:
    return root / "refs" / "heads" / name


def branch_exists(root: Path, name: str) -> bool:
    return _ref_path(root, name).is_file()


def read_ref(root: Path, name: str) -> str | None:
    """Tip hash of a branch, or None when the branch has no runs yet."""
    path = _ref_path(root, name)
    if not path.is_file():
        return None
    return path.read_text(encoding="utf-8").strip() or None


def write_ref(root: Path, name: str, tip: str | None) -> None:
    atomic_write_bytes(_ref_path(root, name), (tip or "").encode("ascii"))


def list_branches(root: Path) -> list[str]:
    base = root / "refs" / "heads"
    if not base.is_dir():
        return []
    names = [
        p.relative_to(base).as_posix()
        for p in base.rglob("*")
        if p.is_file() and not p.name.startswith(".")
    ]
    return sorted(names)


def create_branch(root: Path, name: str) -> None:
    validate_branch_name(name)
    if branch_exists(root, name):
        raise LedgerError(f"branch {name!r} already exists")
    tip = read_ref(root, current_branch(root))
    try:
        write_ref(root, name, tip)
    except OSError as exc:
        raise LedgerError(f"cannot create branch {name!r}: {exc}") from None


def switch_branch(root: Path, name: str) -> None:
    validate_branch_name(name)
    if not branch_exists(root, name):
        raise LedgerError(f"no branch named {name!r}")
    atomic_write_bytes(root / "HEAD", (name + "\n").encode("ascii"))


# ---------------------------------------------------------------- runs


def canonical_json(obj: dict) -> bytes:
    """Compact, key-sorted JSON so the same run always hashes the same."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def load_run(root: Path, digest: str) -> dict:
    obj_type, body = objects.get_object(root, digest)
    if obj_type != "run":
        raise LedgerError(f"object {digest[:12]} is a {obj_type}, not a run")
    return json.loads(body.decode("utf-8"))


def resolve_run(root: Path, prefix: str) -> str:
    digest = objects.resolve_prefix(root, prefix)
    load_run(root, digest)  # Confirms the object is a run.
    return digest


def iter_history(root: Path, tip: str | None) -> Iterator[tuple[str, dict]]:
    """Walk parents from tip, newest first."""
    digest = tip
    while digest:
        run = load_run(root, digest)
        yield digest, run
        digest = run.get("parent")


def _git(cwd: Path, *args: str) -> bytes | None:
    """Run git and return stdout, or None if git is missing or the command fails."""
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    if result.returncode != 0:
        return None
    return result.stdout


def collect_paths(explicit: list[str] | None, cwd: Path) -> list[Path]:
    """Files to snapshot. Explicit paths are used as given, otherwise git changes vs HEAD."""
    if explicit is not None:
        return [Path(os.path.normpath(cwd / p)) for p in explicit]
    top = _git(cwd, "rev-parse", "--show-toplevel")
    if top is None:
        return []
    if _git(cwd, "rev-parse", "--verify", "-q", "HEAD") is None:
        return []  # Repository has no commits yet.
    raw = _git(cwd, "diff", "-z", "--name-only", "HEAD") or b""
    top_path = Path(top.decode("utf-8").strip())
    names = [n for n in raw.decode("utf-8", errors="surrogateescape").split("\0") if n]
    return [top_path / name for name in names]


def record_run(
    root: Path,
    prompt: str,
    output: str,
    paths: list[Path],
    cwd: Path,
) -> tuple[str, list[str]]:
    """Store a run on the current branch. Returns (hash, warnings)."""
    branch = current_branch(root)
    parent = read_ref(root, branch)
    warnings: list[str] = []
    files: dict[str, str] = {}
    real_cwd = os.path.realpath(cwd)
    for path in paths:
        if not path.exists():
            warnings.append(f"skipping missing path: {path}")
            continue
        if not path.is_file():
            warnings.append(f"skipping path that is not a regular file: {path}")
            continue
        rel = Path(os.path.relpath(os.path.realpath(path), real_cwd)).as_posix()
        files[rel] = objects.put_object(root, "blob", path.read_bytes())
    run = {
        "parent": parent,
        "timestamp": utc_now_iso(),
        "prompt": prompt,
        "output": output,
        "files": [{"path": p, "hash": files[p]} for p in sorted(files)],
    }
    digest = objects.put_object(root, "run", canonical_json(run))
    write_ref(root, branch, digest)
    return digest, warnings


def branches_at(root: Path, digest: str) -> list[str]:
    return [b for b in list_branches(root) if read_ref(root, b) == digest]


# ---------------------------------------------------------------- diff


def _as_lines(text: str) -> list[str]:
    if text and not text.endswith("\n"):
        text += "\n"
    return text.splitlines(keepends=True)


def _text_diff(old: str, new: str, old_label: str, new_label: str) -> str:
    if old == new:
        return ""
    return "".join(
        difflib.unified_diff(_as_lines(old), _as_lines(new), fromfile=old_label, tofile=new_label)
    )


def _blob(root: Path, digest: str) -> bytes:
    obj_type, body = objects.get_object(root, digest)
    if obj_type != "blob":
        raise LedgerError(f"object {digest[:12]} is a {obj_type}, not a blob")
    return body


def _file_diff(path: str, old: bytes | None, new: bytes | None) -> str:
    if old == new:
        return ""
    from_label = f"a/{path}" if old is not None else "/dev/null"
    to_label = f"b/{path}" if new is not None else "/dev/null"
    if (old is not None and b"\0" in old) or (new is not None and b"\0" in new):
        return f"Binary files {from_label} and {to_label} differ\n"
    old_lines = _as_lines(old.decode("utf-8", errors="replace")) if old is not None else []
    new_lines = _as_lines(new.decode("utf-8", errors="replace")) if new is not None else []
    return "".join(
        difflib.unified_diff(old_lines, new_lines, fromfile=from_label, tofile=to_label)
    )


def diff_runs(root: Path, a_hash: str, b_hash: str) -> str:
    """Unified diff from run a to run b: prompt, output, then each changed file."""
    a = load_run(root, a_hash)
    b = load_run(root, b_hash)
    label_a, label_b = a_hash[:12], b_hash[:12]
    chunks = [
        _text_diff(a["prompt"], b["prompt"], f"{label_a}:prompt", f"{label_b}:prompt"),
        _text_diff(a["output"], b["output"], f"{label_a}:output", f"{label_b}:output"),
    ]
    files_a = {f["path"]: f["hash"] for f in a["files"]}
    files_b = {f["path"]: f["hash"] for f in b["files"]}
    for path in sorted(set(files_a) | set(files_b)):
        ha = files_a.get(path)
        hb = files_b.get(path)
        if ha == hb:
            continue
        old = _blob(root, ha) if ha else None
        new = _blob(root, hb) if hb else None
        chunks.append(_file_diff(path, old, new))
    return "".join(chunks)
