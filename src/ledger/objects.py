"""Content-addressed object store, modeled on Git.

Objects live at objects/<first 2 hex>/<remaining hex>. The hash is the sha256 of
b"<type>\\0<byte length>\\n" followed by the body, so blobs and runs cannot collide.
Files on disk hold the zlib-compressed framed object.
"""

from __future__ import annotations

import hashlib
import re
import zlib
from pathlib import Path

from .errors import LedgerError
from .paths import atomic_write_bytes

MIN_PREFIX_LEN = 4
OBJECT_TYPES = ("blob", "run")
_HEX_RE = re.compile(r"[0-9a-f]+")


def _frame(obj_type: str, body: bytes) -> bytes:
    return obj_type.encode("ascii") + b"\0" + str(len(body)).encode("ascii") + b"\n" + body


def _object_path(root: Path, digest: str) -> Path:
    return root / "objects" / digest[:2] / digest[2:]


def put_object(root: Path, obj_type: str, body: bytes) -> str:
    """Store an object and return its sha256 hex digest. Re-storing is a no-op."""
    if obj_type not in OBJECT_TYPES:
        raise ValueError(f"unknown object type: {obj_type}")
    framed = _frame(obj_type, body)
    digest = hashlib.sha256(framed).hexdigest()
    path = _object_path(root, digest)
    if not path.exists():
        atomic_write_bytes(path, zlib.compress(framed))
    return digest


def get_object(root: Path, digest: str) -> tuple[str, bytes]:
    """Load an object by full digest. Returns (type, body) after verifying the hash."""
    path = _object_path(root, digest)
    try:
        raw = zlib.decompress(path.read_bytes())
    except (OSError, zlib.error) as exc:
        raise LedgerError(f"cannot read object {digest[:12]}: {exc}") from None
    if hashlib.sha256(raw).hexdigest() != digest:
        raise LedgerError(f"object {digest[:12]} is corrupt (hash mismatch)")
    try:
        nul = raw.index(b"\0")
        newline = raw.index(b"\n", nul)
        obj_type = raw[:nul].decode("ascii")
        length = int(raw[nul + 1 : newline])
    except ValueError:
        raise LedgerError(f"object {digest[:12]} has a malformed header") from None
    body = raw[newline + 1 :]
    if len(body) != length:
        raise LedgerError(f"object {digest[:12]} has a wrong length")
    return obj_type, body


def resolve_prefix(root: Path, prefix: str) -> str:
    """Expand a unique hash prefix (at least MIN_PREFIX_LEN hex chars) to a full digest."""
    value = prefix.strip().lower()
    if not _HEX_RE.fullmatch(value):
        raise LedgerError(f"not a hash: {prefix!r}")
    if len(value) < MIN_PREFIX_LEN:
        raise LedgerError(f"hash prefix must be at least {MIN_PREFIX_LEN} characters")
    directory = root / "objects" / value[:2]
    matches: list[str] = []
    if directory.is_dir():
        for entry in directory.iterdir():
            if entry.name.startswith("."):
                continue
            full = value[:2] + entry.name
            if full.startswith(value):
                matches.append(full)
    if not matches:
        raise LedgerError(f"no object matches {prefix!r}")
    if len(matches) > 1:
        shown = ", ".join(m[:12] for m in sorted(matches)[:5])
        raise LedgerError(
            f"ambiguous hash prefix {prefix!r} matches {len(matches)} objects: {shown}"
        )
    return matches[0]
