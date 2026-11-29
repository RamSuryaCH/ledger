"""Shared fixtures. Every test gets its own HOME, LEDGER_HOME and working directory."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ledger import notify as notify_module
from ledger.cli import app


class FakeNotify:
    """Records notification calls instead of running osascript."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.result = True
        self.raise_error: Exception | None = None

    def __call__(self, title: str, message: str) -> bool:
        self.calls.append((title, message))
        if self.raise_error is not None:
            raise self.raise_error
        return self.result


@pytest.fixture
def fake_notify(monkeypatch) -> FakeNotify:
    fake = FakeNotify()
    monkeypatch.setattr(notify_module, "notify", fake)
    return fake


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch, fake_notify) -> Path:
    """Isolate HOME, LEDGER_HOME, git config and cwd. Returns the working directory."""
    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("LEDGER_HOME", str(tmp_path / "ledger-home"))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.chdir(work)
    return work


@pytest.fixture
def run():
    """Invoke the Typer app. Usage: run("track", "list", input="...")."""
    runner = CliRunner()

    def _invoke(*args: str, input: str | None = None):
        return runner.invoke(app, list(args), input=input)

    return _invoke


@pytest.fixture
def project(isolated, run) -> Path:
    """A project ledger in the working directory. Returns the .ledger path."""
    result = run("init")
    assert result.exit_code == 0, result.output
    return isolated / ".ledger"


@pytest.fixture
def global_ledger(tmp_path, run) -> Path:
    """The home ledger at $LEDGER_HOME."""
    result = run("init", "--global")
    assert result.exit_code == 0, result.output
    return tmp_path / "ledger-home"
