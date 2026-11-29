"""init, data root resolution, and object store."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from ledger import objects, paths
from ledger.errors import LedgerError


# ---------------------------------------------------------------- init


def test_init_project_creates_layout(project, isolated):
    assert project == isolated / ".ledger"
    assert json.loads((project / "config.json").read_text()) == {
        "nudge_lead_days": 3,
        "notify": True,
    }
    assert json.loads((project / "track.json").read_text()) == {"items": [], "next_id": 1}
    assert (project / "HEAD").read_text().strip() == "main"
    assert (project / "refs" / "heads" / "main").read_text() == ""
    assert (project / "objects").is_dir()


def test_init_project_twice_does_not_overwrite(project, run):
    (project / "config.json").write_text('{"nudge_lead_days": 9, "notify": false}')
    result = run("init")
    assert result.exit_code == 0
    assert "already exists" in result.output
    assert '"nudge_lead_days": 9' in (project / "config.json").read_text()


def test_init_global_uses_ledger_home(tmp_path, run, monkeypatch):
    home_ledger = tmp_path / "ledger-home"
    result = run("init", "--global")
    assert result.exit_code == 0, result.output
    assert (home_ledger / "config.json").is_file()
    assert (home_ledger / "refs" / "heads" / "main").is_file()


def test_init_global_defaults_to_home_dot_ledger(tmp_path, run, monkeypatch):
    monkeypatch.delenv("LEDGER_HOME")
    result = run("init", "--global")
    assert result.exit_code == 0, result.output
    assert (tmp_path / "home" / ".ledger" / "HEAD").is_file()


def test_resolve_uses_project_from_subdirectory(project, isolated, run):
    sub = isolated / "a" / "b"
    sub.mkdir(parents=True)
    paths_root = paths.resolve_data_root(sub)
    assert paths_root == project


def test_project_takes_precedence_over_global(project, global_ledger, run):
    result = run("track", "add", "Project item")
    assert result.exit_code == 0
    assert paths.resolve_data_root() == project
    assert '"Project item"' in (project / "track.json").read_text()


def test_global_used_when_no_project(global_ledger, run):
    result = run("track", "add", "Home item")
    assert result.exit_code == 0, result.output
    assert '"Home item"' in (global_ledger / "track.json").read_text()


def test_no_ledger_is_clean_error(run):
    result = run("status")
    assert result.exit_code == 1
    assert "no ledger found" in result.output


def test_missing_ledger_home_falls_back_to_home_dot_ledger(tmp_path, run, monkeypatch):
    home_ledger = tmp_path / "home" / ".ledger"
    home_ledger.mkdir()
    monkeypatch.setenv("LEDGER_HOME", str(tmp_path / "does-not-exist"))
    assert paths.resolve_data_root() == home_ledger


def test_existing_ledger_home_beats_home_dot_ledger(tmp_path, monkeypatch):
    (tmp_path / "home" / ".ledger").mkdir()
    custom = tmp_path / "custom"
    custom.mkdir()
    monkeypatch.setenv("LEDGER_HOME", str(custom))
    assert paths.resolve_data_root() == custom


def test_global_ledger_home_is_honored_over_home_dot_ledger(tmp_path, monkeypatch):
    monkeypatch.setenv("LEDGER_HOME", str(tmp_path / "custom"))
    assert paths.global_home() == tmp_path / "custom"


# ---------------------------------------------------------------- object store


def test_hash_matches_git_style_framing(project):
    body = b"hello"
    expected = hashlib.sha256(b"blob\x005\nhello").hexdigest()
    assert objects.put_object(project, "blob", body) == expected


def test_put_get_roundtrip_and_idempotent(project):
    root = project
    digest = objects.put_object(root, "blob", b"abc")
    assert objects.put_object(root, "blob", b"abc") == digest
    assert (root / "objects" / digest[:2] / digest[2:]).is_file()
    assert objects.get_object(root, digest) == ("blob", b"abc")


def test_type_is_part_of_hash(project):
    root = project
    assert objects.put_object(root, "blob", b"x") != objects.put_object(root, "run", b"x")


def test_unknown_object_type_rejected(project):
    with pytest.raises(ValueError):
        objects.put_object(project, "tree", b"x")


def test_corrupt_object_detected(project):
    digest = objects.put_object(project, "blob", b"data")
    path = project / "objects" / digest[:2] / digest[2:]
    path.write_bytes(b"not zlib at all")
    with pytest.raises(LedgerError, match="cannot read object"):
        objects.get_object(project, digest)


def _fake_object(root: Path, digest: str) -> None:
    path = root / "objects" / digest[:2] / digest[2:]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"placeholder")


def test_prefix_unique_resolves(project):
    digest = objects.put_object(project, "blob", b"unique")
    assert objects.resolve_prefix(project, digest[:12]) == digest
    assert objects.resolve_prefix(project, digest.upper()) == digest


def test_prefix_ambiguous_is_error(project):
    first = "abcd" + "0" * 60
    second = "abcd" + "1" * 60
    _fake_object(project, first)
    _fake_object(project, second)
    with pytest.raises(LedgerError, match="ambiguous"):
        objects.resolve_prefix(project, "abcd")


def test_prefix_missing_is_error(project):
    with pytest.raises(LedgerError, match="no object matches"):
        objects.resolve_prefix(project, "ffff")


def test_prefix_too_short_or_not_hex(project):
    with pytest.raises(LedgerError, match="at least 4"):
        objects.resolve_prefix(project, "abc")
    with pytest.raises(LedgerError, match="not a hash"):
        objects.resolve_prefix(project, "zzzz")


def test_display_path_uses_tilde(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert paths.display_path(tmp_path) == "~"
    assert paths.display_path(tmp_path / "grants" / ".ledger") == "~/grants/.ledger"


def test_init_prints_home_relative_path(run, tmp_path, monkeypatch):
    grants = tmp_path / "home" / "grants"
    grants.mkdir()
    monkeypatch.chdir(grants)
    result = run("init")
    assert result.exit_code == 0, result.output
    assert "Initialized ledger at ~/grants/.ledger" in result.output
