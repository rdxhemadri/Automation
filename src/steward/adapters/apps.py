"""Launching desktop apps, safely.

Steward never runs a shell string built from model output. An app must be one
of the person's configured apps *and* resolvable to a real executable or URI
scheme. Anything else is refused with a message the model can act on (ask the
customer to add it to ``people[].apps``).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

URI_APPS = {
    "spotify": "spotify:",
    "notion": "notion:",
    "slack": "slack:",
    "teams": "msteams:",
    "mail": "mailto:",
    "calendar": "outlookcal:",
    "settings": "ms-settings:",
    "explorer": "file:///",
}

SIMPLE = {
    "win32": {
        "calculator": "calc.exe",
        "notepad": "notepad.exe",
        "terminal": "wt.exe",
        "taskmanager": "taskmgr.exe",
        "paint": "mspaint.exe",
    },
    "darwin": {
        "calculator": "Calculator",
        "terminal": "Terminal",
        "notes": "Notes",
        "finder": "Finder",
        "settings": "System Settings",
    },
    "linux": {
        "calculator": "gnome-calculator",
        "terminal": "x-terminal-emulator",
        "files": "nautilus",
    },
}


class AppError(RuntimeError):
    pass


def platform_key() -> str:
    if sys.platform.startswith("win"):
        return "win32"
    if sys.platform == "darwin":
        return "darwin"
    return "linux"


def resolve_app(name: str) -> list[str]:
    """Return the argv to launch ``name``, or raise AppError."""
    key = (name or "").strip().lower()
    if not key:
        raise AppError("app name is empty")

    simple = SIMPLE.get(platform_key(), {}).get(key)
    if simple:
        if platform_key() == "darwin":
            return ["open", "-a", simple]
        return [simple]

    if key in URI_APPS:
        uri = URI_APPS[key]
        if platform_key() == "win32":
            return ["cmd", "/c", "start", "", uri]
        if platform_key() == "darwin":
            return ["open", uri]
        return ["xdg-open", uri]

    # A configured executable name or absolute path. `which` also validates it.
    found = shutil.which(name)
    if found:
        return [found]
    candidate = Path(os.path.expandvars(os.path.expanduser(name)))
    if candidate.is_file():
        return [str(candidate)]
    raise AppError(
        f"'{name}' is not installed or not in this person's app list. "
        "Add its executable path under people[].apps, or use desktop.open_url."
    )


def launch_app(name: str, *, dry_run: bool = False) -> dict:
    argv = resolve_app(name)
    if dry_run:
        return {"app": name, "argv": argv, "pid": None}
    kwargs: dict = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if platform_key() == "win32":
        kwargs["creationflags"] = 0x00000008  # DETACHED_PROCESS
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(argv, **kwargs)
    return {"app": name, "argv": argv, "pid": proc.pid}


def focus_app(name: str) -> dict:
    """Bring an app to the front.

    Windows uses a reference-assembly call instead of synthetic keystrokes so
    nothing is typed into whatever window happens to be focused. macOS/Linux
    rely on the app's own activation path.
    """
    key = (name or "").strip().lower()
    if platform_key() == "win32":
        script = (
            "$ErrorActionPreference='Stop';"
            f"$p=Get-Process -Name '{key}' -ErrorAction Stop | Select-Object -First 1;"
            "Add-Type -AssemblyName Microsoft.VisualBasic;"
            "[Microsoft.VisualBasic.Interaction]::AppActivate($p.Id)"
        )
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode != 0:
            raise AppError(proc.stderr.strip()[:300] or f"{name} is not running")
        return {"app": name, "focused": True}
    if platform_key() == "darwin":
        subprocess.run(["open", "-a", name], check=False, timeout=10)
        return {"app": name, "focused": True}
    raise AppError("focus_app is only implemented for Windows and macOS; on Linux use your WM's rules")
