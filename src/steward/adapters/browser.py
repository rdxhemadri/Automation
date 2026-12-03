"""Per-person browser profiles — the honest way to "switch YouTube account".

You cannot reliably switch the signed-in account of an already-open browser
window from outside: cookies are per profile, and passing
``--profile-directory`` to a running instance is ignored because the existing
process keeps its command line (a documented Chrome behaviour). The dependable
approach is one dedicated ``--user-data-dir`` per person per browser, and to
launch *that* profile when the person is identified. Each profile keeps its own
cookies, so YouTube, Gmail, Spotify and Netflix are simply already signed in as
the right human.

Default locations are never used; Steward keeps its profiles under
``var/browser-profiles/<person>/<app>`` so a client's personal Chrome is
untouched.
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

SERVICE_URLS = {
    "youtube": "https://www.youtube.com/",
    "youtube_studio": "https://studio.youtube.com/",
    "gmail": "https://mail.google.com/",
    "google": "https://myaccount.google.com/",
    "drive": "https://drive.google.com/",
    "calendar": "https://calendar.google.com/",
    "spotify": "https://open.spotify.com/",
    "netflix": "https://www.netflix.com/",
    "slack": "https://app.slack.com/client",
    "teams": "https://teams.microsoft.com/",
    "notion": "https://www.notion.so/",
    "outlook": "https://outlook.office.com/mail/",
}

_BINARIES = {
    "win32": {
        "chrome": [
            r"%PROGRAMFILES%\Google\Chrome\Application\chrome.exe",
            r"%PROGRAMFILES(X86)%\Google\Chrome\Application\chrome.exe",
            r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",
        ],
        "edge": [
            r"%PROGRAMFILES(X86)%\Microsoft\Edge\Application\msedge.exe",
            r"%PROGRAMFILES%\Microsoft\Edge\Application\msedge.exe",
        ],
    },
    "darwin": {
        "chrome": ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"],
        "edge": ["/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"],
        "chromium": ["/Applications/Chromium.app/Contents/MacOS/Chromium"],
    },
    "linux": {
        "chrome": ["/usr/bin/google-chrome", "/usr/bin/google-chrome-stable"],
        "chromium": ["/usr/bin/chromium", "/usr/bin/chromium-browser", "/snap/bin/chromium"],
        "edge": ["/usr/bin/microsoft-edge", "/usr/bin/microsoft-edge-stable"],
    },
}


class BrowserError(RuntimeError):
    pass


def platform_key() -> str:
    if sys.platform.startswith("win"):
        return "win32"
    if sys.platform == "darwin":
        return "darwin"
    return "linux"


def find_binary(app: str = "chrome") -> str | None:
    app = app.lower()
    for raw in _BINARIES.get(platform_key(), {}).get(app, []):
        candidate = Path(os.path.expandvars(raw))
        if candidate.exists():
            return str(candidate)
    # Last resort: PATH lookup (Linux/scoop/choco installs).
    from shutil import which

    for name in (app, f"{app}-stable", "google-chrome", "chromium", "msedge"):
        found = which(name)
        if found:
            return found
    return None


def build_launch_command(
    binary: str,
    user_data_dir: str | Path,
    *,
    url: str | None = None,
    profile_directory: str | None = None,
    extra_args: tuple[str, ...] = (),
) -> list[str]:
    """Pure command builder — unit tested, no side effects.

    ``user_data_dir`` is always the dedicated per-person root, never the
    customer's real Chrome data directory.
    """
    args = [
        binary,
        f"--user-data-dir={Path(user_data_dir)}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=ChromeWhatsNewUI",
    ]
    if profile_directory:
        args.append(f"--profile-directory={profile_directory}")
    args.extend(extra_args)
    if url:
        args.append(url)
    return args


def profile_dir(root: str | Path, person_id: str, app: str = "chrome") -> Path:
    if not person_id.replace("-", "").replace("_", "").isalnum():
        raise BrowserError(f"refusing unsafe person id for a path: {person_id!r}")
    return Path(root).expanduser() / person_id / app.lower()


@dataclass
class LaunchResult:
    person: str
    app: str
    url: str
    command: list[str]
    user_data_dir: str
    pid: int | None = None

    def to_dict(self) -> dict:
        return {
            "person": self.person,
            "app": self.app,
            "url": self.url,
            "user_data_dir": self.user_data_dir,
            "pid": self.pid,
        }


def launch(
    person_id: str,
    *,
    root: str | Path,
    app: str = "chrome",
    url: str | None = None,
    profile_directory: str | None = None,
    profiles_root: str | Path | None = None,
    dry_run: bool = False,
) -> LaunchResult:
    binary = find_binary(app)
    if not binary:
        raise BrowserError(
            f"{app} not found. Install it, or set browser_profiles.{app} to a "
            "browser that exists on this machine."
        )
    # Escape hatch for containers and CI images, where Chrome's own sandbox
    # cannot start (no user namespaces). Never needed on a customer's desktop.
    extra_args: tuple[str, ...] = ()
    if os.environ.get("STEWARD_BROWSER_NO_SANDBOX") == "1":
        extra_args = ("--no-sandbox", "--disable-dev-shm-usage")
    # `root` is where Steward keeps its isolated profiles (var/browser-profiles).
    user_data = profile_dir(profiles_root or root, person_id, app)
    if not dry_run:
        # A dry run must leave nothing behind, not even an empty profile dir.
        user_data.mkdir(parents=True, exist_ok=True)
    command = build_launch_command(
        binary, user_data, url=url, profile_directory=profile_directory,
        extra_args=extra_args,
    )
    if dry_run:
        return LaunchResult(person_id, app, url or "", command, str(user_data))
    kwargs: dict = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if platform_key() == "win32":
        kwargs["creationflags"] = 0x00000008  # DETACHED_PROCESS
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(command, **kwargs)
    return LaunchResult(person_id, app, url or "", command, str(user_data), proc.pid)


def open_service(person_id: str, service: str, **kwargs) -> LaunchResult:
    url = SERVICE_URLS.get(service.lower())
    if not url:
        raise BrowserError(
            f"unknown service {service!r}. Known: {', '.join(sorted(SERVICE_URLS))}"
        )
    return launch(person_id, url=url, **kwargs)
