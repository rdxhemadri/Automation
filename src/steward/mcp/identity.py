"""MCP server: identity.

Run by Hermes as a stdio server:

    python -m steward.mcp.identity
"""

from __future__ import annotations

from steward.mcp._server import act, get, make_server, run_server

mcp = make_server("steward-identity")


@mcp.tool()
def who_is_here() -> dict:
    """Report who Steward believes is currently present, with confidence.

    Use this before any personalised action ("my playlist", "open my YouTube").
    The answer includes a decision (confident / candidate / ambiguous /
    unknown), a confidence score and the evidence that produced it. If the
    decision is not `confident`, ask the person to confirm or to speak a
    sentence — never guess on their behalf.
    """
    return get("/v1/identity")


@mcp.tool()
def explain_identity() -> dict:
    """Explain the current identification: every signal and its contribution.

    Use when someone asks "how do you know it's me?" or when a decision looks
    wrong. Read-only.
    """
    return get("/v1/identity/explain")


@mcp.tool()
def person_profile(person_id: str = "self") -> dict:
    """Return a person's profile: Hermes profile, usual apps, account labels.

    Args:
        person_id: Person to look up; `self` (the default) means whoever Steward
            has identified. Use a real id only when the person asked by name.

    Account labels are redacted unless that person is the one identified.
    """
    return get("/v1/people", person=person_id or "self")


@mcp.tool()
def confirm_person(person_id: str) -> dict:
    """Record an explicit confirmation that `person_id` is present.

    Only call this after the human has actually said it is them in this
    conversation or through the Steward UI. It is logged as an explicit signal
    and expires like any other evidence (90 s half-life by default).
    """
    return act("identity.confirm", person_id=person_id)


@mcp.tool()
def enroll_voice(person_id: str, wav_paths: list[str]) -> dict:
    """Enrol a person's voice from local audio files (3–8 clips, 3–10 s each).

    Enrolment is a high-risk action and needs human confirmation plus a known
    person. Audio never leaves the machine; only the embedding is stored.

    In practice enrolment is an operator task run once at setup:
    `steward enroll <person> --voice clip1.wav ...`. This tool only works when a
    human has confirmed the action, which chat alone cannot do.
    """
    return act("identity.enroll", person_id=person_id, wav_paths=wav_paths)


@mcp.tool()
def list_enrolled() -> dict:
    """List who has a voice print on this machine."""
    return get("/v1/people", enrolled="voice")


if __name__ == "__main__":
    run_server(mcp)
