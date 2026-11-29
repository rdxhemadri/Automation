"""Who is logged in at this machine right now.

A shared desktop is the easiest place to get identity wrong: the OS session is
evidence, not proof, because families and offices share logins. It is weighted
below voice/face for exactly that reason.

No elevation, no WMI, no psutil — just the commands each OS already ships.
"""

from __future__ import annotations

import os
import subprocess
import sys

from steward.models import Signal, SignalKind


def _run(args: list[str], timeout: float = 5.0) -> str:
    try:
        out = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return out.stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def windows_active_user() -> str | None:
    """Parse ``quser``/``query user``; the active session is marked with ``>``."""
    output = _run(["quser"]) or _run(["query", "user"])
    active: str | None = None
    for line in output.splitlines():
        stripped = line.strip()
        if not stripped or stripped.lower().startswith("username"):
            continue
        marker = line.lstrip().startswith(">")
        parts = [p for p in stripped.lstrip(">").split("  ") if p.strip()]
        if not parts:
            continue
        username = parts[0].strip()
        joined = stripped.lower()
        if marker or " active" in joined:
            if "disc" in joined:
                continue
            active = username
            if marker:
                break
    return active or os.environ.get("USERNAME")


def macos_active_user() -> str | None:
    return (_run(["stat", "-f", "%Su", "/dev/console"]) or "").strip() or None


def linux_active_user() -> str | None:
    seat = (_run(["loginctl", "show-seat", "seat0", "-p", "ActiveSession", "--value"]) or "").strip()
    if seat and seat != "-":
        name = (_run(["loginctl", "show-session", seat, "-p", "Name", "--value"]) or "").strip()
        if name:
            return name
    who = _run(["who"])
    for line in who.splitlines():
        if "(:0" in line or "(console" in line:
            return line.split()[0]
    return None


def active_os_user() -> str | None:
    if sys.platform.startswith("win"):
        return windows_active_user()
    if sys.platform == "darwin":
        return macos_active_user()
    return linux_active_user()


def os_session_signal(
    config,
    *,
    username: str | None = None,
    score: float = 0.95,
    now: float | None = None,
) -> Signal | None:
    """Map the active OS login to a person, if it maps cleanly to exactly one."""
    name = username if username is not None else active_os_user()
    if not name:
        return None
    person = config.person_for_os_user(name)
    if person is None:
        return None
    return Signal(
        kind=SignalKind.OS_SESSION,
        person=person.id,
        score=score,
        source="os_session",
        at=now or __import__("time").time(),
        meta={"os_user": name},
    )


def all_logged_in_users() -> list[str]:
    """Every interactive login on the box (used by ``steward doctor``)."""
    if sys.platform.startswith("win"):
        output = _run(["quser"]) or _run(["query", "user"])
        people = []
        for line in output.splitlines()[1:]:
            stripped = line.strip().lstrip(">")
            if stripped:
                people.append(stripped.split("  ")[0].strip())
        return people
    if sys.platform == "darwin":
        user = macos_active_user()
        return [user] if user else []
    return [line.split()[0] for line in _run(["who"]).splitlines() if line.strip()]
