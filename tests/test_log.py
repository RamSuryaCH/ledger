"""log record/list/show/diff, prefixes, branches, git auto file list, and stubs."""

from __future__ import annotations

import subprocess

import pytest

from ledger import logstore, objects


def record(run, *args: str, input: str | None = None) -> str:
    """Record a run and return its full hash (the last line of output)."""
    result = run("log", "record", *args, input=input)
    assert result.exit_code == 0, result.output
    return result.output.strip().splitlines()[-1]


def git(cwd, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
        cwd=str(cwd),
        check=True,
        capture_output=True,
    )


# ---------------------------------------------------------------- record


def test_record_from_arguments(project, run):
    digest = record(run, "--prompt", "Write a parser", "--output", "Done.")
    assert len(digest) == 64
    assert (project / "refs" / "heads" / "main").read_text() == digest
    shown = run("log", "show", digest[:12]).output
    assert "Write a parser" in shown
    assert "Done." in shown
    assert "Parent:    (none)" in shown


def test_record_prints_short_and_full_hash(project, run):
    result = run("log", "record", "--prompt", "p", "--output", "o")
    lines = result.output.strip().splitlines()
    digest = lines[-1]
    assert lines[-2].startswith("Recorded " + digest[:12])


def test_record_from_prompt_and_output_files(project, run, isolated):
    (isolated / "prompt.md").write_text("File prompt\n")
    (isolated / "output.md").write_text("File output\n")
    digest = record(run, "--prompt-file", "prompt.md", "--output-file", "output.md")
    shown = run("log", "show", digest[:12]).output
    assert "File prompt" in shown and "File output" in shown


def test_record_output_from_stdin(project, run):
    digest = record(run, "--prompt", "From pipe", input="line one\nline two\n")
    shown = run("log", "show", digest[:12]).output
    assert "line one" in shown and "line two" in shown


def test_record_requires_prompt_and_output(project, run):
    no_prompt = run("log", "record", "--output", "o")
    assert no_prompt.exit_code == 1
    assert "prompt is required" in no_prompt.output
    blank_prompt = run("log", "record", "--prompt", "   ", "--output", "o")
    assert blank_prompt.exit_code == 1
    no_output = run("log", "record", "--prompt", "p")
    assert no_output.exit_code == 1
    assert "output is required" in no_output.output
    no_output_stdin = run("log", "record", "--prompt", "p", input="")
    assert no_output_stdin.exit_code == 1
    assert "output is required" in no_output_stdin.output


def test_record_rejects_stray_paths_without_files_flag(project, run):
    result = run("log", "record", "--prompt", "p", "--output", "o", "stray.txt")
    assert result.exit_code == 1
    assert "need --files" in result.output


def test_parent_chain_and_branch_tip(project, run):
    h1 = record(run, "--prompt", "first", "--output", "o1")
    h2 = record(run, "--prompt", "second", "--output", "o2")
    h3 = record(run, "--prompt", "third", "--output", "o3")
    assert run("log", "show", h3[:12]).output.count(h2) == 1
    assert f"Parent:    {h2}" in run("log", "show", h3[:12]).output
    assert f"Parent:    {h1}" in run("log", "show", h2[:12]).output
    assert (project / "refs" / "heads" / "main").read_text() == h3


def test_blob_snapshot_survives_later_edits(project, run, isolated):
    notes = isolated / "notes.txt"
    notes.write_text("version one\n")
    h1 = record(run, "--prompt", "p1", "--output", "o1", "--files", "notes.txt")
    notes.write_text("version two\n")
    h2 = record(run, "--prompt", "p2", "--output", "o2", "--files", "notes.txt")
    notes.write_text("version three\n")  # Edit after both records.

    old_blob = logstore.load_run(project, h1)["files"][0]["hash"]
    assert objects.get_object(project, old_blob) == ("blob", b"version one\n")

    diff = run("log", "diff", h1[:12], h2[:12]).output
    assert "-version one" in diff
    assert "+version two" in diff
    assert "three" not in diff


# ---------------------------------------------------------------- file selection


def test_explicit_files_are_relative_to_cwd_and_missing_warns(project, run, isolated):
    (isolated / "present.txt").write_text("here\n")
    result = run("log", "record", "--prompt", "p", "--output", "o",
                 "--files", "present.txt", "absent.txt")
    assert result.exit_code == 0, result.output
    assert "skipping missing path" in result.output
    digest = result.output.strip().splitlines()[-1]
    files = logstore.load_run(project, digest)["files"]
    assert [f["path"] for f in files] == ["present.txt"]


def test_repeated_files_flag_also_works(project, run, isolated):
    (isolated / "a.txt").write_text("a\n")
    (isolated / "b.txt").write_text("b\n")
    digest = record(run, "--prompt", "p", "--output", "o", "--files", "a.txt", "--files", "b.txt")
    paths = [f["path"] for f in logstore.load_run(project, digest)["files"]]
    assert paths == ["a.txt", "b.txt"]


def test_git_auto_detects_changed_tracked_files(project, run, isolated):
    git(isolated, "init", "-q")
    (isolated / "tracked.txt").write_text("one\n")
    (isolated / "other.txt").write_text("other\n")
    git(isolated, "add", "tracked.txt", "other.txt")
    git(isolated, "commit", "-q", "-m", "init")

    (isolated / "tracked.txt").write_text("two\n")       # modified, unstaged
    (isolated / "untracked.txt").write_text("new\n")     # untracked, ignored
    digest = record(run, "--prompt", "git auto", "--output", "o")

    files = logstore.load_run(project, digest)["files"]
    assert [f["path"] for f in files] == ["tracked.txt"]
    blob = objects.get_object(project, files[0]["hash"])
    assert blob == ("blob", b"two\n")


def test_git_auto_includes_staged_changes(project, run, isolated):
    git(isolated, "init", "-q")
    (isolated / "staged.txt").write_text("v1\n")
    git(isolated, "add", "staged.txt")
    git(isolated, "commit", "-q", "-m", "init")
    (isolated / "staged.txt").write_text("v2\n")
    git(isolated, "add", "staged.txt")
    digest = record(run, "--prompt", "p", "--output", "o")
    assert [f["path"] for f in logstore.load_run(project, digest)["files"]] == ["staged.txt"]


def test_git_repo_without_commits_records_no_files(project, run, isolated):
    git(isolated, "init", "-q")
    (isolated / "draft.txt").write_text("x\n")
    digest = record(run, "--prompt", "p", "--output", "o")
    assert logstore.load_run(project, digest)["files"] == []


def test_explicit_files_override_git_detection(project, run, isolated):
    git(isolated, "init", "-q")
    (isolated / "a.txt").write_text("a\n")
    (isolated / "b.txt").write_text("b\n")
    git(isolated, "add", "a.txt", "b.txt")
    git(isolated, "commit", "-q", "-m", "init")
    (isolated / "a.txt").write_text("a2\n")
    (isolated / "b.txt").write_text("b2\n")
    digest = record(run, "--prompt", "p", "--output", "o", "--files", "b.txt")
    assert [f["path"] for f in logstore.load_run(project, digest)["files"]] == ["b.txt"]


def test_no_git_and_no_files_means_no_files(project, run, isolated):
    digest = record(run, "--prompt", "p", "--output", "o")
    assert logstore.load_run(project, digest)["files"] == []


# ---------------------------------------------------------------- list / show


def test_log_list_newest_first_with_head_marker(project, run):
    h1 = record(run, "--prompt", "older run", "--output", "o")
    h2 = record(run, "--prompt", "newer run", "--output", "o")
    for result in (run("log", "list"), run("log")):  # bare `log` is the same as list
        assert result.exit_code == 0
        out = result.output
        assert out.index(h2[:12]) < out.index(h1[:12])
        head_line = next(line for line in out.splitlines() if h2[:12] in line)
        assert "HEAD" in head_line


def test_log_list_empty(project, run):
    result = run("log")
    assert result.exit_code == 0
    assert "No runs on branch main yet." in result.output


def test_show_unique_prefix_and_full_hash(project, run):
    digest = record(run, "--prompt", "pp", "--output", "oo")
    assert run("log", "show", digest).exit_code == 0
    assert "pp" in run("log", "show", digest[:7]).output


def test_show_lists_branches_and_files(project, run, isolated):
    (isolated / "f.txt").write_text("content\n")
    digest = record(run, "--prompt", "p", "--output", "o", "--files", "f.txt")
    out = run("log", "show", digest[:12]).output
    assert "Branches:  main" in out
    assert "f.txt" in out


def test_show_ambiguous_prefix_is_error(project, run):
    first = "abcd" + "0" * 60
    second = "abcd" + "1" * 60
    for digest in (first, second):
        path = project / "objects" / digest[:2] / digest[2:]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
    result = run("log", "show", "abcd")
    assert result.exit_code == 1
    assert "ambiguous" in result.output


def test_show_missing_hash_is_error(project, run):
    record(run, "--prompt", "p", "--output", "o")
    result = run("log", "show", "beef1234")
    assert result.exit_code == 1
    assert "no object matches" in result.output


def test_show_rejects_non_hash_and_blob(project, run, isolated):
    assert run("log", "show", "not-a-hash").exit_code == 1
    blob = objects.put_object(project, "blob", b"just a blob")
    result = run("log", "show", blob[:12])
    assert result.exit_code == 1
    assert "is a blob, not a run" in result.output


# ---------------------------------------------------------------- diff


def test_diff_prompt_and_output(project, run):
    a = record(run, "--prompt", "old prompt", "--output", "old answer")
    b = record(run, "--prompt", "new prompt", "--output", "new answer")
    out = run("log", "diff", a[:12], b[:12]).output
    assert "-old prompt" in out and "+new prompt" in out
    assert "-old answer" in out and "+new answer" in out


def test_diff_added_removed_and_changed_files(project, run, isolated):
    (isolated / "changed.txt").write_text("before\n")
    (isolated / "gone.txt").write_text("gone content\n")
    a = record(run, "--prompt", "p", "--output", "o", "--files", "changed.txt", "gone.txt")
    (isolated / "changed.txt").write_text("after\n")
    (isolated / "gone.txt").unlink()
    (isolated / "new.txt").write_text("fresh\n")
    b = record(run, "--prompt", "p", "--output", "o", "--files", "changed.txt", "new.txt")

    out = run("log", "diff", a[:12], b[:12]).output
    assert "--- a/changed.txt" in out
    assert "-before" in out and "+after" in out
    assert "--- a/gone.txt" in out and "+++ /dev/null" in out and "-gone content" in out
    assert "--- /dev/null" in out and "+++ b/new.txt" in out and "+fresh" in out


def test_diff_identical_runs(project, run):
    a = record(run, "--prompt", "same", "--output", "same")
    b = record(run, "--prompt", "same", "--output", "same")
    out = run("log", "diff", a[:12], b[:12]).output
    assert out.strip() == "No differences."


def test_diff_missing_run_is_error(project, run):
    a = record(run, "--prompt", "p", "--output", "o")
    assert run("log", "diff", a[:12], "ffff").exit_code == 1


# ---------------------------------------------------------------- branches


def test_branch_list_default_marks_current(project, run):
    record(run, "--prompt", "p", "--output", "o")
    for result in (run("log", "branch"), run("log", "branch", "list")):
        assert result.exit_code == 0
        assert "* main" in result.output


def test_branch_create_switch_and_history_is_kept(project, run):
    base = record(run, "--prompt", "base", "--output", "o")
    assert run("log", "branch", "create", "feature").exit_code == 0
    assert (project / "refs" / "heads" / "feature").read_text() == base

    assert run("log", "branch", "switch", "feature").exit_code == 0
    on_feature = record(run, "--prompt", "feature work", "--output", "o")
    assert f"Parent:    {base}" in run("log", "show", on_feature[:12]).output
    assert (project / "refs" / "heads" / "main").read_text() == base
    assert (project / "refs" / "heads" / "feature").read_text() == on_feature

    assert run("log", "branch", "switch", "main").exit_code == 0
    on_main = record(run, "--prompt", "main work", "--output", "o")
    assert f"Parent:    {base}" in run("log", "show", on_main[:12]).output

    main_list = run("log", "list").output
    assert on_main[:12] in main_list and on_feature[:12] not in main_list
    assert base[:12] in main_list  # shared history is reachable from main
    back = run("log", "branch", "switch", "feature").exit_code
    assert back == 0
    feature_list = run("log", "list").output
    assert on_feature[:12] in feature_list and on_main[:12] not in feature_list
    assert base[:12] in feature_list

    listing = run("log", "branch", "list").output
    assert "* feature" in listing
    assert "  main" in listing


def test_show_reports_branches_pointing_at_run(project, run):
    digest = record(run, "--prompt", "p", "--output", "o")
    run("log", "branch", "create", "alt")
    assert "Branches:  alt, main" in run("log", "show", digest[:12]).output


def test_branch_create_on_empty_ledger(project, run):
    assert run("log", "branch", "create", "fresh").exit_code == 0
    assert "fresh  (no runs)" in run("log", "branch", "list").output


def test_branch_errors(project, run):
    record(run, "--prompt", "p", "--output", "o")
    assert run("log", "branch", "create", "main").exit_code == 1  # already exists
    missing = run("log", "branch", "switch", "nope")
    assert missing.exit_code == 1
    assert "no branch named 'nope'" in missing.output
    assert (project / "HEAD").read_text().strip() == "main"


@pytest.mark.parametrize(
    "name", ["../escape", ".hidden", "a..b", "/abs", "bad name", "a//b", "x.lock", "-flag", "trail/"]
)
def test_branch_name_validation(project, run, name):
    result = run("log", "branch", "create", "--", name)
    assert result.exit_code == 1
    assert "invalid branch name" in result.output
    assert not (project / "refs" / "heads" / name).exists()


def test_nested_branch_names(project, run):
    digest = record(run, "--prompt", "p", "--output", "o")
    assert run("log", "branch", "create", "feature/login").exit_code == 0
    assert run("log", "branch", "switch", "feature/login").exit_code == 0
    assert "* feature/login" in run("log", "branch", "list").output
    assert (project / "refs" / "heads" / "feature" / "login").read_text() == digest


# ---------------------------------------------------------------- stubs and CLI basics


def test_spend_and_ship_are_stubs(run):
    for command in ("spend", "ship"):
        result = run(command)
        assert result.exit_code == 0
        assert "coming in v0.2" in result.output


def test_version_flags(run):
    from ledger import __version__

    assert __version__ == "0.1.0"
    for flag in ("--version", "-V"):
        result = run(flag)
        assert result.exit_code == 0
        assert "0.1.0" in result.output


def test_help_flags(run):
    for args in (["-h"], ["--help"], ["log", "-h"], ["track", "-h"]):
        result = run(*args)
        assert result.exit_code == 0, result.output
        assert "Usage" in result.output
