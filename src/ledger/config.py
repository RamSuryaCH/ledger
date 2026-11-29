"""Config file handling and creation of the on-disk ledger layout."""

from __future__ import annotations

import json
from pathlib import Path

from .errors import LedgerError
from .paths import atomic_write_bytes

DEFAULT_CONFIG = {"nudge_lead_days": 3, "notify": True}


def _dump(data: object) -> bytes:
    return (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8")


def load(root: Path) -> dict:
    """Read config.json, filling in defaults for missing keys."""
    path = root / "config.json"
    config = dict(DEFAULT_CONFIG)
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise LedgerError(f"cannot read {path}: {exc}") from None
        if not isinstance(data, dict):
            raise LedgerError(f"{path} must contain a JSON object")
        config.update(data)
    lead = config["nudge_lead_days"]
    if isinstance(lead, bool) or not isinstance(lead, int) or lead < 0:
        raise LedgerError("nudge_lead_days in config.json must be a non-negative integer")
    return config


def init_layout(root: Path) -> None:
    """Create a new ledger at root. Existing files are never overwritten."""
    (root / "objects").mkdir(parents=True, exist_ok=True)
    (root / "refs" / "heads").mkdir(parents=True, exist_ok=True)
    if not (root / "config.json").exists():
        atomic_write_bytes(root / "config.json", _dump(DEFAULT_CONFIG))
    if not (root / "track.json").exists():
        atomic_write_bytes(root / "track.json", _dump({"items": [], "next_id": 1}))
    if not (root / "HEAD").exists():
        atomic_write_bytes(root / "HEAD", b"main\n")
    main_ref = root / "refs" / "heads" / "main"
    if not main_ref.exists():
        atomic_write_bytes(main_ref, b"")
