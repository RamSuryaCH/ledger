"""track add/list/timeline/update/done/remove, status filters, sorting, nudges, notify."""

from __future__ import annotations

from datetime import date, timedelta


from ledger import notify as notify_module
from ledger import track
from ledger.notify import notify as REAL_NOTIFY


def _day(offset: int) -> str:
    return (date.today() + timedelta(days=offset)).isoformat()


def _add(run, title, due=None, *extra):
    args = ["track", "add", title]
    if due is not None:
        args += ["--due", due]
    args += list(extra)
    result = run(*args)
    assert result.exit_code == 0, result.output
    return result


def _titles_in_order(output: str, titles: list[str]) -> list[str]:
    """Titles that appear in output, ordered by where they first appear."""
    found = [(output.index(t), t) for t in titles if t in output]
    return [t for _, t in sorted(found)]


# ---------------------------------------------------------------- add / list


def test_add_prints_id_and_defaults(project, run):
    result = _add(run, "Apply to fellowship", "2026-12-15")
    assert "Added #1: Apply to fellowship" in result.output
    item = track.get(project, 1)
    assert item["status"] == "open"
    assert item["kind"] == "deadline"
    assert item["due"] == "2026-12-15"
    assert item["notes"] == ""
    assert item["created_at"].endswith("Z") and item["updated_at"].endswith("Z")


def test_add_application_with_notes_and_no_due(project, run):
    _add(run, "Residency", None, "--kind", "application", "--notes", "portal login in 1password")
    item = track.get(project, 1)
    assert item["kind"] == "application"
    assert item["due"] is None
    assert item["notes"] == "portal login in 1password"


def test_add_rejects_bad_input(project, run):
    assert run("track", "add", "x", "--due", "2026-02-30").exit_code == 1
    assert run("track", "add", "x", "--due", "12/01/2026").exit_code == 1
    assert run("track", "add", "x", "--kind", "errand").exit_code == 1
    assert run("track", "add", "   ").exit_code == 1
    assert track.load(project)["items"] == []


def test_list_sorts_by_due_undated_last_then_id(project, run):
    _add(run, "Bravo", "2030-03-01")   # id 1
    _add(run, "Alpha")                 # id 2, undated
    _add(run, "Charlie", "2029-01-01")  # id 3
    _add(run, "Delta", "2030-03-01")   # id 4, same due as Bravo
    result = run("track", "list")
    assert result.exit_code == 0
    order = _titles_in_order(result.output, ["Alpha", "Bravo", "Charlie", "Delta"])
    assert order == ["Charlie", "Bravo", "Delta", "Alpha"]


def test_list_hides_done_and_dropped_by_default(project, run):
    _add(run, "Still open", "2030-01-01")
    _add(run, "Finished thing", "2030-01-02")
    _add(run, "Dropped thing", "2030-01-03")
    run("track", "done", "2")
    run("track", "update", "3", "--status", "dropped")
    result = run("track", "list")
    assert "Still open" in result.output
    assert "Finished thing" not in result.output
    assert "Dropped thing" not in result.output


def test_list_status_filter_shows_done(project, run):
    _add(run, "Finished thing", "2030-01-02")
    run("track", "done", "1")
    result = run("track", "list", "--status", "done")
    assert "Finished thing" in result.output
    assert "No items." not in result.output
    assert "No items." in run("track", "list", "--status", "open").output


def test_list_kind_filter_and_bad_status(project, run):
    _add(run, "Grant", "2030-01-01")
    _add(run, "Job", "2030-01-02", "--kind", "application")
    result = run("track", "list", "--kind", "application")
    assert "Job" in result.output and "Grant" not in result.output
    bad = run("track", "list", "--status", "waiting")
    assert bad.exit_code == 1
    assert "invalid status" in bad.output


def test_timeline_includes_done_and_dropped(project, run):
    _add(run, "Early", "2029-01-01")
    _add(run, "Late", "2031-01-01")
    _add(run, "Undated")
    run("track", "done", "1")
    run("track", "update", "2", "--status", "dropped")
    result = run("track", "timeline")
    order = _titles_in_order(result.output, ["Early", "Late", "Undated"])
    assert order == ["Early", "Late", "Undated"]


# ---------------------------------------------------------------- update / done / remove


def test_update_changes_fields(project, run):
    _add(run, "Old title", "2030-01-01")
    result = run(
        "track", "update", "1",
        "--title", "New title", "--due", "2030-02-02",
        "--notes", "see email", "--kind", "application", "--status", "submitted",
    )
    assert result.exit_code == 0, result.output
    item = track.get(project, 1)
    assert item["title"] == "New title"
    assert item["due"] == "2030-02-02"
    assert item["notes"] == "see email"
    assert item["kind"] == "application"
    assert item["status"] == "submitted"


def test_update_validation(project, run):
    _add(run, "X")
    assert run("track", "update", "1").exit_code == 1
    assert run("track", "update", "1", "--due", "2030-99-01").exit_code == 1
    assert run("track", "update", "1", "--status", "later").exit_code == 1
    assert run("track", "update", "1", "--kind", "chore").exit_code == 1
    missing = run("track", "update", "99", "--title", "Y")
    assert missing.exit_code == 1
    assert "no track item with id 99" in missing.output


def test_done_marks_status_and_bumps_updated_at(project, run):
    _add(run, "Finish me", "2030-01-01")
    before = track.get(project, 1)["updated_at"]
    result = run("track", "done", "1")
    assert result.exit_code == 0
    item = track.get(project, 1)
    assert item["status"] == "done"
    assert item["updated_at"] >= before


def test_remove_deletes_item_and_ids_keep_increasing(project, run):
    _add(run, "One")
    _add(run, "Two")
    assert run("track", "remove", "1").exit_code == 0
    assert [i["id"] for i in track.load(project)["items"]] == [2]
    _add(run, "Three")
    assert track.get(project, 3)["title"] == "Three"
    assert run("track", "remove", "1").exit_code == 1


# ---------------------------------------------------------------- nudge selection (pure)


def _item(item_id, due, status="open"):
    return {"id": item_id, "title": f"t{item_id}", "due": due, "status": status}


def test_nudges_pure_rules():
    today = date(2026, 6, 10)
    items = [
        _item(1, "2026-06-01"),            # overdue
        _item(2, "2026-06-10"),            # today
        _item(3, "2026-06-13"),            # 3 days out, inside lead 3
        _item(4, "2026-06-14"),            # 4 days out, outside lead 3
        _item(5, "2026-06-11", "done"),    # done, excluded
        _item(6, "2026-06-11", "dropped"),  # dropped, excluded
        _item(7, None),                    # undated, excluded
        _item(8, "2026-06-12", "submitted"),  # not open, excluded
    ]
    selected = track.nudges(items, today, 3)
    assert [item["id"] for _, item in selected] == [1, 2, 3]
    assert [delta for delta, _ in selected] == [-9, 0, 3]


def test_nudges_lead_zero_only_today_and_overdue():
    today = date(2026, 6, 10)
    items = [_item(1, "2026-06-11"), _item(2, "2026-06-10"), _item(3, "2026-06-01")]
    assert [i["id"] for _, i in track.nudges(items, today, 0)] == [3, 2]


def test_describe_and_notification_text():
    assert track.describe_nudge(-2) == "OVERDUE by 2 day(s)"
    assert track.describe_nudge(0) == "DUE TODAY"
    assert track.describe_nudge(2) == "due in 2 day(s)"
    title, message = track.notification_text([(-1, _item(1, None)), (0, _item(2, None))])
    assert title == "Ledger"
    assert "1 overdue" in message and "1 due today" in message


# ---------------------------------------------------------------- nudge CLI


def test_nudge_overdue_today_and_window(project, run, fake_notify):
    _add(run, "Overdue one", _day(-2))
    _add(run, "Due today", _day(0))
    _add(run, "Due in two", _day(2))
    _add(run, "Way out", _day(30))
    result = run("track", "nudge")
    assert result.exit_code == 0
    assert "OVERDUE by 2 day(s)" in result.output
    assert "DUE TODAY" in result.output
    assert "due in 2 day(s)" in result.output
    assert "Way out" not in result.output
    assert fake_notify.calls and "1 overdue" in fake_notify.calls[0][1]


def test_nudge_excludes_done_items(project, run, fake_notify):
    _add(run, "Finished early", _day(0))
    run("track", "done", "1")
    result = run("track", "nudge")
    assert result.exit_code == 0
    assert "No open items due within 3 day(s)." in result.output
    assert fake_notify.calls == []


def test_nudge_lead_days_flag_overrides_config(project, run):
    _add(run, "Five days out", _day(5))
    assert "Five days out" not in run("track", "nudge").output
    assert "Five days out" in run("track", "nudge", "--lead-days", "6").output


def test_nudge_uses_config_lead_days(project, run):
    (project / "config.json").write_text('{"nudge_lead_days": 10, "notify": false}')
    _add(run, "Eight days out", _day(8))
    assert "Eight days out" in run("track", "nudge").output


def test_nudge_no_notify_flag_skips_notification(project, run, fake_notify):
    _add(run, "Due now", _day(0))
    result = run("track", "nudge", "--no-notify")
    assert result.exit_code == 0
    assert "DUE TODAY" in result.output
    assert fake_notify.calls == []


def test_nudge_config_notify_false_skips_notification(project, run, fake_notify):
    (project / "config.json").write_text('{"nudge_lead_days": 3, "notify": false}')
    _add(run, "Due now", _day(0))
    assert run("track", "nudge").exit_code == 0
    assert fake_notify.calls == []


def test_nudge_with_no_items_exits_zero(project, run, fake_notify):
    result = run("track", "nudge")
    assert result.exit_code == 0
    assert fake_notify.calls == []


def test_nudge_rejects_negative_lead(project, run):
    assert run("track", "nudge", "--lead-days", "-1").exit_code == 1


def test_nudge_survives_notification_failure(project, run, monkeypatch):
    from ledger import notify

    monkeypatch.setattr(notify_module, "notify", REAL_NOTIFY)  # undo the fake from conftest
    monkeypatch.setattr(notify.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(notify.shutil, "which", lambda name: "/usr/bin/osascript")

    def failing_run(*args, **kwargs):
        raise OSError("osascript crashed")

    monkeypatch.setattr(notify.subprocess, "run", failing_run)
    _add(run, "Due now", _day(0))
    result = run("track", "nudge")
    assert result.exit_code == 0
    assert "DUE TODAY" in result.output  # text is still printed when notify fails


def test_notify_helper_failures_do_not_raise(monkeypatch):
    from ledger import notify as nm

    monkeypatch.setattr(nm.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(nm.shutil, "which", lambda name: None)
    assert REAL_NOTIFY("Ledger", "no osascript") is False

    monkeypatch.setattr(nm.shutil, "which", lambda name: "/usr/bin/osascript")

    def boom(*args, **kwargs):
        raise OSError("exec failed")

    monkeypatch.setattr(nm.subprocess, "run", boom)
    assert REAL_NOTIFY("Ledger", 'quotes " and \\ backslashes') is False


def test_notify_helper_calls_osascript_on_darwin(monkeypatch):
    from ledger import notify as nm

    seen = {}

    class Done:
        returncode = 0

    def fake_run(args, **kwargs):
        seen["args"] = args
        return Done()

    monkeypatch.setattr(nm.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(nm.shutil, "which", lambda name: "/usr/bin/osascript")
    monkeypatch.setattr(nm.subprocess, "run", fake_run)
    assert REAL_NOTIFY("Ledger", 'say "hi"') is True
    assert seen["args"][0] == "/usr/bin/osascript"
    assert seen["args"][1] == "-e"
    assert 'say \\"hi\\"' in seen["args"][2]


def test_notify_helper_skipped_on_linux(monkeypatch):
    from ledger import notify as nm

    monkeypatch.setattr(nm.platform, "system", lambda: "Linux")

    def should_not_run(*args, **kwargs):
        raise AssertionError("osascript must not run on Linux")

    monkeypatch.setattr(nm.subprocess, "run", should_not_run)
    assert REAL_NOTIFY("Ledger", "x") is False
