"""Track items (deadlines and applications) and nudge selection."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .dates import parse_due, to_date, utc_now_iso
from .errors import LedgerError
from .paths import atomic_write_bytes

STATUSES = ("open", "submitted", "done", "dropped")
KINDS = ("deadline", "application")
INACTIVE_STATUSES = ("done", "dropped")


def _file(root: Path) -> Path:
    return root / "track.json"


def load(root: Path) -> dict:
    """Return the whole track document: {"items": [...], "next_id": N}."""
    path = _file(root)
    if not path.exists():
        return {"items": [], "next_id": 1}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise LedgerError(f"cannot read {path}: {exc}") from None
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise LedgerError(f"{path} has an unexpected format")
    if "next_id" not in data:
        data["next_id"] = max((item["id"] for item in data["items"]), default=0) + 1
    return data


def save(root: Path, data: dict) -> None:
    payload = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    atomic_write_bytes(_file(root), payload.encode("utf-8"))


def validate_status(value: str) -> str:
    if value not in STATUSES:
        raise LedgerError(f"invalid status {value!r}; use one of: {', '.join(STATUSES)}")
    return value


def validate_kind(value: str) -> str:
    if value not in KINDS:
        raise LedgerError(f"invalid kind {value!r}; use one of: {', '.join(KINDS)}")
    return value


def _sort_key(item: dict) -> tuple:
    due = item.get("due")
    return (due is None, due or "", item["id"])


def sort_items(items: list[dict]) -> list[dict]:
    """Sort by due date ascending, undated items last, then by id."""
    return sorted(items, key=_sort_key)


def add(
    root: Path,
    title: str,
    due: str | None = None,
    kind: str = "deadline",
    notes: str = "",
) -> dict:
    clean_title = title.strip()
    if not clean_title:
        raise LedgerError("title must not be empty")
    validate_kind(kind)
    due_value = parse_due(due) if due is not None else None
    data = load(root)
    now = utc_now_iso()
    item = {
        "id": data["next_id"],
        "title": clean_title,
        "kind": kind,
        "due": due_value,
        "status": "open",
        "notes": notes,
        "created_at": now,
        "updated_at": now,
    }
    data["items"].append(item)
    data["next_id"] = item["id"] + 1
    save(root, data)
    return item


def _find(items: list[dict], item_id: int) -> dict:
    for item in items:
        if item["id"] == item_id:
            return item
    raise LedgerError(f"no track item with id {item_id}")


def list_items(root: Path, status: str | None = None, kind: str | None = None) -> list[dict]:
    """Items for `track list`. Done and dropped items are hidden unless status is given."""
    items = load(root)["items"]
    if status is not None:
        validate_status(status)
        items = [i for i in items if i["status"] == status]
    else:
        items = [i for i in items if i["status"] not in INACTIVE_STATUSES]
    if kind is not None:
        validate_kind(kind)
        items = [i for i in items if i["kind"] == kind]
    return sort_items(items)


def timeline(root: Path) -> list[dict]:
    """Every item, including done and dropped, in due-date order."""
    return sort_items(load(root)["items"])


def get(root: Path, item_id: int) -> dict:
    return _find(load(root)["items"], item_id)


def update(
    root: Path,
    item_id: int,
    *,
    status: str | None = None,
    due: str | None = None,
    title: str | None = None,
    notes: str | None = None,
    kind: str | None = None,
) -> dict:
    if all(v is None for v in (status, due, title, notes, kind)):
        raise LedgerError("nothing to update; pass --status, --due, --title, --notes or --kind")
    data = load(root)
    item = _find(data["items"], item_id)
    if status is not None:
        item["status"] = validate_status(status)
    if due is not None:
        item["due"] = parse_due(due)
    if title is not None:
        clean = title.strip()
        if not clean:
            raise LedgerError("title must not be empty")
        item["title"] = clean
    if notes is not None:
        item["notes"] = notes
    if kind is not None:
        item["kind"] = validate_kind(kind)
    item["updated_at"] = utc_now_iso()
    save(root, data)
    return item


def mark_done(root: Path, item_id: int) -> dict:
    return update(root, item_id, status="done")


def remove(root: Path, item_id: int) -> dict:
    data = load(root)
    item = _find(data["items"], item_id)
    data["items"] = [i for i in data["items"] if i["id"] != item_id]
    save(root, data)
    return item


def nudges(items: list[dict], today: date, lead_days: int) -> list[tuple[int, dict]]:
    """Open items due within lead_days (overdue included).

    Returns (days_until_due, item) pairs. Negative means overdue, zero means today.
    """
    selected = []
    for item in sort_items(items):
        if item["status"] != "open" or not item.get("due"):
            continue
        delta = (to_date(item["due"]) - today).days
        if delta <= lead_days:
            selected.append((delta, item))
    return selected


def describe_nudge(delta: int) -> str:
    if delta < 0:
        return f"OVERDUE by {-delta} day(s)"
    if delta == 0:
        return "DUE TODAY"
    return f"due in {delta} day(s)"


def notification_text(nudge_list: list[tuple[int, dict]]) -> tuple[str, str]:
    """Title and body for a macOS notification summarizing nudges."""
    overdue = sum(1 for delta, _ in nudge_list if delta < 0)
    today = sum(1 for delta, _ in nudge_list if delta == 0)
    soon = sum(1 for delta, _ in nudge_list if delta > 0)
    counts = []
    if overdue:
        counts.append(f"{overdue} overdue")
    if today:
        counts.append(f"{today} due today")
    if soon:
        counts.append(f"{soon} due soon")
    titles = [item["title"] for _, item in nudge_list]
    shown = "; ".join(titles[:3]) + ("; ..." if len(titles) > 3 else "")
    return "Ledger", f"{', '.join(counts)}: {shown}"
