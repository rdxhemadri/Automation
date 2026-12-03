"""Prove the desktop plane on the OS it actually runs on.

Linux CI covers the container and Xvfb half. These are the parts that only
exist on Windows and macOS: ``quser`` parsing, PowerShell window activation,
Edge/Chrome profile paths with backslashes, and a real uvicorn daemon on that
filesystem. Run it on the runner for the platform under test::

    python scripts/desktop_check.py

Hard checks fail the run; the two that need an interactive desktop session
(window activation) report SKIP with the command's own error instead, because
a cloud runner may have no window manager at all.

Exit codes: 0 every hard check passed, 1 something failed.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
RESULTS: list[tuple[str, bool | None, str]] = []


def check(name: str, ok: bool | None, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))


def run(argv: list[str], *, cwd: Path | None = None, timeout: float = 180.0,
        env: dict | None = None) -> subprocess.CompletedProcess:
    """Run a command and decode as UTF-8 whatever the platform's default is."""
    return subprocess.run(
        argv, cwd=str(cwd or REPO), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
        env={**os.environ, **(env or {})}, check=False,
    )


# -- the browser -----------------------------------------------------------

def _terminate(pid: int | None) -> None:
    if not pid:
        return
    if sys.platform.startswith("win"):
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                       capture_output=True, check=False)
        return
    try:
        os.kill(pid, 15)
    except OSError:
        pass


def check_browser(workdir: Path) -> None:
    from steward.adapters import browser

    app = "chrome" if browser.find_binary("chrome") else "edge"
    binary = browser.find_binary(app)
    check("browser binary", bool(binary), binary or "no Chrome or Edge found")
    if not binary:
        return

    arjun = browser.launch("arjun", root=workdir, app=app, url="about:blank")
    priya = browser.launch("priya", root=workdir, app=app, url="about:blank")
    try:
        check("two profile roots", arjun.user_data_dir != priya.user_data_dir,
              f"{arjun.user_data_dir} | {priya.user_data_dir}")
        check("profile root uses this OS's separator",
              os.sep in arjun.user_data_dir, arjun.user_data_dir)

        def first_profile(result) -> Path:
            return Path(result.user_data_dir) / "Default"

        deadline = time.time() + 25
        while time.time() < deadline:
            if first_profile(arjun).is_dir() and first_profile(priya).is_dir():
                break
            time.sleep(0.5)
        # This is the assertion Linux's snap-packaged Chromium had to skip:
        # on Windows and macOS the profile really is where we asked for it.
        check("profiles on disk", first_profile(arjun).is_dir(),
              str(first_profile(arjun)))
        check("separate profile stores",
              first_profile(arjun).is_dir() and first_profile(priya).is_dir()
              and arjun.user_data_dir != priya.user_data_dir,
              "two independent --user-data-dir trees")
        check("browsers stayed alive",
              _alive(arjun.pid) and _alive(priya.pid),
              f"pids {arjun.pid}, {priya.pid}")
    finally:
        for pid in (arjun.pid, priya.pid):
            _terminate(pid)
        # Chrome flushes its profile on the way out. Deleting the tree while it
        # is still writing fails on macOS with "Directory not empty", so wait
        # for the processes we started before the caller removes anything.
        _wait_gone([arjun.pid, priya.pid], timeout=20)


def _wait_gone(pids: list[int | None], timeout: float) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline and any(_alive(pid) for pid in pids):
        time.sleep(0.2)


def _alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


# -- apps and session ------------------------------------------------------

EXPECTED_APP = {
    "win32": ["calc.exe"],
    "darwin": ["open", "-a", "Calculator"],
    "linux": ["gnome-calculator"],
}


def check_apps() -> None:
    from steward.adapters import apps

    key = apps.platform_key()
    expected = EXPECTED_APP[key]
    resolved = apps.resolve_app("calculator")
    check(f"calculator resolves on {key} (no shell string)",
          resolved == expected, " ".join(resolved))
    dry = apps.launch_app("calculator", dry_run=True)
    check("dry run launches nothing", dry["pid"] is None, str(dry["argv"]))
    try:
        apps.resolve_app("definitely-not-installed-xyz")
    except apps.AppError:
        check("unknown app is refused", True, "AppError, as intended")
    else:
        check("unknown app is refused", False, "resolve_app accepted anything")

    if key == "win32":
        # PowerShell AppActivate, without typing into whatever is focused.
        proc = subprocess.Popen(["notepad.exe"])
        try:
            time.sleep(3)
            try:
                result = apps.focus_app("notepad")
                check("focus_app (PowerShell AppActivate)", True, str(result))
            except apps.AppError as exc:
                check("focus_app (PowerShell AppActivate)", None,
                      f"no interactive desktop for this runner: {exc}")
        finally:
            proc.kill()
    elif key == "darwin":
        try:
            result = apps.focus_app("Calculator")
            check("focus_app (open -a)", True, str(result))
        except (OSError, subprocess.SubprocessError) as exc:
            check("focus_app (open -a)", None, f"no GUI session: {exc}")


def check_session() -> None:
    from steward.adapters import session

    try:
        user = session.active_os_user()
        detail = repr(user)
        if sys.platform.startswith("win"):
            check("quser/query user parses a login", bool(user), detail)
        else:
            check("console login lookup returns a value or None",
                  user is None or isinstance(user, str), detail)
        people = session.all_logged_in_users()
        check("all_logged_in_users does not raise", isinstance(people, list),
              repr(people[:4]))
    except Exception as exc:  # noqa: BLE001 - any raise here is the finding
        check("session lookup", False, f"{type(exc).__name__}: {exc}")


# -- the process -----------------------------------------------------------

def free_port() -> int:
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def check_daemon(workdir: Path) -> None:
    """A real uvicorn + SQLite daemon, on this OS's filesystem."""
    port = free_port()
    log = (workdir / "daemon.log").open("w", encoding="utf-8", errors="replace")
    proc = subprocess.Popen(
        [sys.executable, "-m", "steward.cli", "run",
         "--config", str(REPO / "steward.example.yaml"),
         "--db", str(workdir / "steward.db"), "--port", str(port)],
        cwd=str(REPO), stdout=log, stderr=subprocess.STDOUT,
        env={**os.environ, "STEWARD_TOKEN": "desktop-check"},
    )
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.time() + 60
        status = None
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                with urllib.request.urlopen(f"{base}/healthz", timeout=2) as response:
                    status = response.status
                break
            except (urllib.error.URLError, OSError):
                time.sleep(0.5)
        check("daemon answers /healthz", status == 200,
              f"HTTP {status}" if status else _tail(workdir / "daemon.log"))
        if status == 200:
            code = _status(f"{base}/v1/audit")
            check("bearer token is enforced", code == 401, f"HTTP {code}")
            check("sqlite database was created", (workdir / "steward.db").exists(),
                  str(workdir / "steward.db"))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()


def _status(url: str) -> int | None:
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except (urllib.error.URLError, OSError):
        return None


def _tail(path: Path, lines: int = 15) -> str:
    try:
        return " | ".join(path.read_text(encoding="utf-8", errors="replace")
                          .splitlines()[-lines:])
    except OSError:
        return "no log"


def check_cli(workdir: Path) -> None:
    demo = run([sys.executable, "-m", "steward.cli", "demo"], cwd=workdir)
    check("steward demo", demo.returncode == 0 and len(demo.stdout) > 200,
          f"exit {demo.returncode}, {len(demo.stdout)} bytes out"
          + (f": {demo.stderr.strip()[:200]}" if demo.returncode else ""))

    doctor = run([sys.executable, "-m", "steward.cli", "doctor",
                  "--config", str(REPO / "steward.example.yaml")])
    check("steward doctor", doctor.returncode == 0,
          f"exit {doctor.returncode}" + (f": {doctor.stderr.strip()[:200]}"
                                         if doctor.returncode else ""))


def main() -> int:
    import platform

    print(f"platform  {platform.platform()}")
    print(f"python    {sys.version.split()[0]} ({sys.executable})")
    print(f"repo      {REPO}\n")

    with tempfile.TemporaryDirectory(prefix="steward-desktop-",
                                     ignore_cleanup_errors=True) as raw:
        workdir = Path(raw)
        check_cli(workdir)
        check_apps()
        check_session()
        check_browser(workdir / "profiles")
        check_daemon(workdir)

    width = max(len(name) for name, _, _ in RESULTS) + 1
    failures = 0
    for name, ok, detail in RESULTS:
        mark = "SKIP" if ok is None else ("PASS" if ok else "FAIL")
        if ok is False:
            failures += 1
        print(f"[{mark}] {name:<{width}} {detail}")

    print()
    if failures:
        print(f"FAIL: {failures} hard check(s) failed on this platform")
        return 1
    skips = sum(1 for _, ok, _ in RESULTS if ok is None)
    print(f"PASS: every hard check held on {platform.system()}"
          + (f" ({skips} skipped: no interactive session)" if skips else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
