"""MCP server: desktop and accounts.

The interesting tool is `open_service_as`: it launches the target person's own
Chrome/Edge profile, which is already signed in as them. That is how "switch to
the right YouTube profile" is done without touching cookies or passwords.

    python -m steward.mcp.desktop
"""

from __future__ import annotations

from steward.mcp._server import act, make_server, run_server

mcp = make_server("steward-desktop")


@mcp.tool()
def open_service_as(person_id: str, service: str, app: str = "chrome") -> dict:
    """Open a signed-in service in that person's own browser profile.

    Args:
        person_id: Whose profile to use.
        service: One of youtube, youtube_studio, gmail, google, drive,
            calendar, spotify, netflix, slack, teams, notion, outlook.
        app: Browser to use (`chrome` or `edge`).

    Requires a *confident* identification (or an explicit confirmation): it
    changes which account the screen is showing.
    """
    return act("desktop.switch_account", person_id=person_id, service=service, app=app)


@mcp.tool()
def open_url_as(person_id: str, url: str, app: str = "chrome") -> dict:
    """Open an arbitrary https URL in that person's browser profile.

    Use for a site with no named service. The profile is isolated per person,
    so the page sees that person's sessions.
    """
    return act("desktop.open_url", person_id=person_id, url=url, app=app)


@mcp.tool()
def open_app(person_id: str, app: str) -> dict:
    """Launch a desktop application from that person's usual app list.

    The app must be listed under `people[].apps`; Steward refuses to launch
    anything else so the model cannot start arbitrary binaries.
    """
    return act("desktop.open_app", person_id=person_id, app=app)


@mcp.tool()
def list_accounts(person_id: str) -> dict:
    """List the account *labels* configured for a person (never credentials)."""
    return act("accounts.list", person_id=person_id)


@mcp.tool()
def focus_window(person_id: str, app: str) -> dict:
    """Bring an already-running app to the foreground for that person."""
    return act("desktop.focus_app", person_id=person_id, app=app)


if __name__ == "__main__":
    run_server(mcp)
