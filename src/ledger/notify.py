"""Best-effort desktop notifications through macOS osascript. Never raises."""

from __future__ import annotations

import platform
import shutil
import subprocess


def _quote(text: str) -> str:
    """Make text safe inside an AppleScript double-quoted string."""
    single_line = " ".join(text.splitlines())
    return single_line.replace("\\", "\\\\").replace('"', '\\"')


def notify(title: str, message: str) -> bool:
    """Show a notification. Returns True on success, False if skipped or failed."""
    if platform.system() != "Darwin":
        return False
    osascript = shutil.which("osascript")
    if osascript is None:
        return False
    script = f'display notification "{_quote(message)}" with title "{_quote(title)}"'
    try:
        result = subprocess.run(
            [osascript, "-e", script],
            capture_output=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0
