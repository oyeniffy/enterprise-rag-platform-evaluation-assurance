"""Reads the current git commit and whether the working tree has uncommitted changes."""

from __future__ import annotations

import subprocess


def _git(*args: str) -> str | None:
    try:
        done = subprocess.run(  # noqa: S603
            ["git", *args],  # noqa: S607
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def git_state() -> tuple[str, bool]:
    sha = _git("rev-parse", "--short", "HEAD") or "unknown"
    return sha, bool(_git("status", "--porcelain"))
