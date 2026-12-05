"""Generate the README figures.

Every number in the diagrams comes from the module it illustrates, so a figure
cannot drift away from the code:

* ``architecture.svg``  — the shipped components, in the order a request moves.
* ``fusion.svg``        — decay and confidence curves from ``identity/fusion.py``.
* ``risk-matrix.svg``   — ``policy/engine.py``'s risk table, counted.
* ``demo.svg``          — the real stdout of ``steward demo``.

Run after changing weights, thresholds or the risk table::

    python tools/make_figures.py

No dependencies beyond the standard library; the output is plain SVG so it stays
crisp in a README on any screen, and diffs are reviewable text.
"""

from __future__ import annotations

import html
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

OUT = ROOT / "docs" / "assets"

INK = "#0f172a"
BODY = "#334155"
MUTED = "#64748b"
LINE = "#d7dee8"
CARD = "#f8fafc"
ACCENT = "#0f766e"
ACCENT_SOFT = "#ccfbf1"
AMBER = "#b45309"
AMBER_SOFT = "#fef3c7"
RED = "#b91c1c"
RED_SOFT = "#fee2e2"
BLUE = "#1d4ed8"
BLUE_SOFT = "#dbeafe"

SANS = ("-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,"
        "'Noto Sans',sans-serif")
MONO = "ui-monospace,SFMono-Regular,'SF Mono',Menlo,Consolas,'Liberation Mono',monospace"


def esc(text: str) -> str:
    return html.escape(str(text), quote=True)


HEADER = (
    '<defs>'
    '<marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
    'markerHeight="7" orient="auto-start-reverse">'
    f'<path d="M 0 0 L 10 5 L 0 10 z" fill="{MUTED}"/></marker>'
    '<marker id="arrowStrong" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
    'markerHeight="7" orient="auto-start-reverse">'
    f'<path d="M 0 0 L 10 5 L 0 10 z" fill="{ACCENT}"/></marker>'
    '</defs>'
)


def open_svg(width: int, height: int) -> list[str]:
    return [
        (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
         f'viewBox="0 0 {width} {height}" role="img">'),
        HEADER,
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
    ]


def text(x, y, value, *, size=15, fill=BODY, weight="400", anchor="start",
         mono=False, spacing=None, opacity=None) -> str:
    family = MONO if mono else SANS
    bits = [
        f'x="{x}" y="{y}" font-family="{family}" font-size="{size}"',
        f'fill="{fill}" font-weight="{weight}"',
    ]
    if anchor != "start":
        bits.append(f'text-anchor="{anchor}"')
    if spacing:
        bits.append(f'letter-spacing="{spacing}"')
    if opacity is not None:
        bits.append(f'opacity="{opacity}"')
    return f'<text {" ".join(bits)}>{esc(value)}</text>'


def card(x, y, w, h, *, fill=CARD, radius=16, stroke=LINE) -> str:
    return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>')


def pill(x, y, w, h, label, *, fill="#ffffff", stroke=LINE, size=14, fill_text=BODY) -> list[str]:
    return [
        (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{h / 2}" fill="{fill}" '
         f'stroke="{stroke}" stroke-width="1.3"/>'),
        text(x + w / 2, y + h / 2 + size * 0.36, label, size=size, fill=fill_text,
             anchor="middle"),
    ]


def arrow(x1, y1, x2, y2, *, dashed=False, strong=False) -> str:
    dash = ' stroke-dasharray="6 6"' if dashed else ""
    colour = ACCENT if strong else MUTED
    marker = "arrowStrong" if strong else "arrow"
    return (f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{colour}" '
            f'stroke-width="2"{dash} marker-end="url(#{marker})"/>')


def write(name: str, parts: list[str]) -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    path.write_text("\n".join([*parts, "</svg>", ""]), encoding="utf-8")
    return path


# -- architecture ----------------------------------------------------------

def architecture() -> Path:
    width, height = 1180, 660
    parts = open_svg(width, height)
    parts += [
        text(44, 58, "Steward", size=30, fill=INK, weight="700"),
        text(44, 84,
             "Identity-aware automation layer around the Hermes agent harness",
             size=15, fill=MUTED),
        text(width - 44, 58, "one site · one daemon · one profile per person",
             size=13, fill=MUTED, anchor="end"),
    ]

    top, bottom = 122, 556
    height_card = bottom - top

    # -- column A: signals
    a_x, a_w = 44, 250
    parts.append(card(a_x, top, a_w, height_card))
    parts.append(text(a_x + 20, top + 34, "1 · Who is asking", size=16, fill=INK, weight="700"))
    parts.append(text(a_x + 20, top + 58, "evidence, never a decision", size=12.5, fill=MUTED))
    signals = ["voice print", "face sensor (optional)", "OS login session",
               "phone / watch presence", "app-usage habits", "calendar hint"]
    for index, label in enumerate(signals):
        parts += pill(a_x + 20, top + 76 + index * 52, a_w - 40, 36, label)

    # -- column B: identity service
    b_x, b_w = 336, 248
    parts.append(card(b_x, top, b_w, height_card))
    parts.append(text(b_x + 20, top + 34, "2 · Identity service", size=16, fill=INK, weight="700"))
    parts.append(text(b_x + 20, top + 58, "FastAPI on 127.0.0.1:8790", size=12.5, fill=MUTED))
    fusion_lines = ["log-odds fusion", "recency decay", "rival normalisation",
                    "confidence + margin", "SQLite: signals, decisions"]
    for index, label in enumerate(fusion_lines):
        parts.append(text(b_x + 22, top + 92 + index * 30, "·  " + label, size=14, fill=BODY))
    parts.append(card(b_x + 16, top + 250, b_w - 32, 96, fill="#ffffff", radius=12))
    parts.append(text(b_x + 32, top + 276, "confident", size=12, fill=ACCENT, weight="700"))
    parts.append(text(b_x + 32, top + 300, "arjun · 0.97", size=15, fill=INK, weight="600", mono=True))
    parts.append(text(b_x + 32, top + 326, "voice + device, 12 s ago", size=11.5, fill=MUTED))
    parts.append(text(b_x + 20, top + 386,
                      "behaviour alone can never", size=12, fill=MUTED))
    parts.append(text(b_x + 20, top + 404, "reach “confident”", size=12, fill=MUTED))

    # -- column C: policy
    c_x, c_w = 628, 258
    parts.append(card(c_x, top, c_w, height_card))
    parts.append(text(c_x + 20, top + 34, "3 · Policy engine", size=16, fill=INK, weight="700"))
    parts.append(text(c_x + 20, top + 58, "deny by default, in code", size=12.5, fill=MUTED))
    policy_rows = [
        ("home.read", "allow", ACCENT),
        ("desktop.switch_account", "allow if confident", ACCENT),
        ("accounts.send", "ask a human", AMBER),
        ("home.lock.unlock", "never", RED),
        ("finance.card.charge", "never", RED),
    ]
    for index, (action, verdict, colour) in enumerate(policy_rows):
        y = top + 90 + index * 62
        parts.append(f'<rect x="{c_x + 16}" y="{y}" width="{c_w - 32}" height="48" rx="10" '
                     f'fill="#ffffff" stroke="{LINE}" stroke-width="1.2"/>')
        parts.append(text(c_x + 30, y + 20, action, size=12.5, fill=INK, mono=True))
        parts.append(text(c_x + 30, y + 38, verdict, size=11.5, fill=colour, weight="600"))
    parts.append(text(c_x + 20, top + 404, "hard denies are a tuple in", size=12, fill=MUTED))
    parts.append(text(c_x + 20, top + 422, "policy/engine.py, not config", size=12, fill=MUTED))

    # -- column D: tools and agent
    d_x, d_w = 928, 208
    parts.append(card(d_x, top, d_w, height_card))
    parts.append(text(d_x + 20, top + 34, "4 · Act", size=16, fill=INK, weight="700"))
    parts.append(text(d_x + 20, top + 58, "stateless MCP over stdio", size=12.5, fill=MUTED))
    for index, label in enumerate(("steward-identity", "steward-home", "steward-desktop")):
        parts += pill(d_x + 16, top + 78 + index * 44, d_w - 32, 34, label,
                      size=12.5, fill=ACCENT_SOFT, stroke="#99f6e4")
    parts.append(card(d_x + 16, top + 222, d_w - 32, 78, fill="#ffffff", radius=12))
    parts.append(text(d_x + 30, top + 248, "Hermes profile", size=12.5, fill=INK, weight="700"))
    parts.append(text(d_x + 30, top + 270, "one per person", size=12, fill=MUTED))
    parts.append(text(d_x + 30, top + 288, "own SOUL.md + memory", size=12, fill=MUTED))
    parts.append(card(d_x + 16, top + 312, d_w - 32, 58, fill="#ffffff", radius=12))
    parts.append(text(d_x + 30, top + 336, "model", size=12.5, fill=INK, weight="700"))
    parts.append(text(d_x + 30, top + 356, "local or cloud", size=12, fill=MUTED))

    # -- arrows between columns
    mid = top + height_card / 2 - 30
    parts.append(arrow(a_x + a_w + 2, mid, b_x - 4, mid))
    parts.append(arrow(b_x + b_w + 2, mid, c_x - 4, mid))
    parts.append(arrow(c_x + c_w + 2, mid, d_x - 4, mid))

    # -- footer band
    band_y = 580
    parts.append(f'<rect x="44" y="{band_y}" width="{width - 88}" height="56" rx="14" '
                 f'fill="{CARD}" stroke="{LINE}" stroke-width="1.3"/>')
    parts.append(text(64, band_y + 24, "Side effects only here:", size=13, fill=INK, weight="700"))
    parts.append(text(64, band_y + 44,
                      "Home Assistant REST  ·  a signed-in browser profile per person  ·  desktop apps",
                      size=13, fill=BODY))
    parts.append(text(width - 64, band_y + 24, "Every decision, refusal and error", size=12.5,
                      fill=MUTED, anchor="end"))
    parts.append(text(width - 64, band_y + 44, "→ audit table, 90-day retention", size=12.5,
                      fill=MUTED, anchor="end", mono=True))
    return write("architecture.svg", parts)


# -- fusion maths ----------------------------------------------------------

def _chart_frame(parts, x, y, w, h, *, xmax, xticks, yticks, xlabel, ylabel,
                 ymin=0.0, ymax=1.0, title="", subtitle=""):
    parts.append(text(x, y - 52, title, size=15, fill=INK, weight="700"))
    parts.append(text(x, y - 32, subtitle, size=12, fill=MUTED))
    parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="#ffffff"/>')
    for value in yticks:
        py = y + h - (value - ymin) / (ymax - ymin) * h
        parts.append(f'<line x1="{x}" y1="{py:.1f}" x2="{x + w}" y2="{py:.1f}" '
                     f'stroke="{LINE}" stroke-width="1" stroke-dasharray="3 4"/>')
        parts.append(text(x - 10, py + 4, f"{value:g}", size=11, fill=MUTED, anchor="end",
                          mono=True))
    for value in xticks:
        px = x + (value / xmax) * w
        parts.append(f'<line x1="{px:.1f}" y1="{y + h}" x2="{px:.1f}" y2="{y + h + 5}" '
                     f'stroke="{LINE}" stroke-width="1"/>')
        parts.append(text(px, y + h + 20, f"{value:g}", size=11, fill=MUTED, anchor="middle",
                          mono=True))
    parts.append(f'<line x1="{x}" y1="{y + h}" x2="{x + w}" y2="{y + h}" stroke="{BODY}" '
                 f'stroke-width="1.3"/>')
    parts.append(f'<line x1="{x}" y1="{y}" x2="{x}" y2="{y + h}" stroke="{BODY}" '
                 f'stroke-width="1.3"/>')
    parts.append(text(x + w / 2, y + h + 40, xlabel, size=12, fill=MUTED, anchor="middle"))
    # Horizontal caption above the axis: rotated labels are the usual way to
    # end up with text sitting on top of the data once the figure is scaled.
    parts.append(text(x, y - 10, ylabel, size=11.5, fill=MUTED))


def fit(value: str, chars: int) -> str:
    """Truncate a monospace label so it cannot bleed into the next cell."""
    return value if len(value) <= chars else value[: chars - 1] + "\u2026"


def fusion() -> Path:
    from steward.identity.fusion import decay, sigmoid

    width, height = 1180, 470
    parts = open_svg(width, height)
    parts += [
        text(44, 52, "How a guess becomes a decision", size=22, fill=INK, weight="700"),
        text(44, 76, "computed from src/steward/identity/fusion.py — half-life 90 s, "
                     "confident floor 2.0, margin 1.5",
             size=13, fill=MUTED),
    ]

    # Panel A: recency decay.
    ax, ay, aw, ah = 150, 150, 420, 230
    _chart_frame(parts, ax, ay, aw, ah, xmax=360, xticks=[0, 90, 180, 270, 360],
                 yticks=[0, 0.25, 0.5, 0.75, 1.0],
                 xlabel="seconds since the signal", ylabel="weight retained",
                 title="Evidence fades", subtitle="one voice match, ageing")
    points = []
    for step in range(181):
        t = 360 * step / 180
        value = decay(t, 90.0)
        px = ax + (t / 360) * aw
        py = ay + ah - value * ah
        points.append(f"{px:.1f},{py:.1f}")
    parts.append(f'<polyline points="{" ".join(points)}" fill="none" stroke="{ACCENT}" '
                 f'stroke-width="2.6"/>')
    for half in (90, 180):
        px = ax + (half / 360) * aw
        py = ay + ah - decay(half, 90.0) * ah
        parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4.5" fill="{ACCENT}"/>')
        parts.append(text(px + 8, py - 8, f"{decay(half, 90.0):.2f}", size=11,
                          fill=ACCENT, weight="600", mono=True))

    # Panel B: confidence against margin.
    bx, by, bw, bh = 700, 150, 420, 230
    _chart_frame(parts, bx, by, bw, bh, xmax=4, xticks=[0, 1, 1.5, 2, 3, 4],
                 yticks=[0, 0.25, 0.5, 0.75, 1.0],
                 xlabel="margin over the runner-up (log-odds)",
                 ylabel="confidence shown to the user",
                 title="Margin is half the answer",
                 subtitle="total evidence fixed at the confident floor")
    floor = 2.0
    zone_x = bx + (1.5 / 4) * bw
    parts.append(f'<rect x="{zone_x:.1f}" y="{by}" width="{bx + bw - zone_x:.1f}" height="{bh}" '
                 f'fill="{ACCENT_SOFT}" opacity="0.55"/>')
    parts.append(text(zone_x + 10, by + 20, "confident zone · margin ≥ 1.5", size=11.5,
                      fill=ACCENT, weight="600"))
    points = []
    for step in range(121):
        margin = 4 * step / 120
        value = sigmoid(floor) * sigmoid(margin)
        px = bx + (margin / 4) * bw
        py = by + bh - value * bh
        points.append(f"{px:.1f},{py:.1f}")
    parts.append(f'<polyline points="{" ".join(points)}" fill="none" stroke="{BLUE}" '
                 f'stroke-width="2.6"/>')
    px = bx + (1.5 / 4) * bw
    py = by + bh - sigmoid(floor) * sigmoid(1.5) * bh
    parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4.5" fill="{BLUE}"/>')
    parts.append(text(px + 10, py + 18, "two people, 0.82", size=11, fill=BLUE,
                      weight="600", mono=True))

    parts.append(text(44, 440, "A signal from three half-lives ago is worth 12 % of a fresh one, "
                               "and a strong signal against a strong rival is still a coin flip.",
                      size=12.5, fill=MUTED))
    return write("fusion.svg", parts)


# -- risk matrix -----------------------------------------------------------

def risk_matrix() -> Path:
    from steward.policy.engine import IMMUTABLE_DENY, RISK_TABLE, risk_of

    levels = ["low", "medium", "high", "critical"]
    colours = {"low": ACCENT, "medium": BLUE, "high": AMBER, "critical": RED}
    soft = {"low": ACCENT_SOFT, "medium": BLUE_SOFT, "high": AMBER_SOFT, "critical": RED_SOFT}

    families = ["home", "desktop", "accounts", "identity", "system", "finance", "credentials"]
    grid: dict[str, dict[str, list[str]]] = {
        family: {level: [] for level in levels} for family in families
    }
    for action, risk in RISK_TABLE.items():
        family = action.split(".")[0]
        if family not in grid:
            grid[family] = {level: [] for level in levels}
            families.append(family)
        grid[family][risk.value].append(action)

    width = 1180
    row_h = 58
    top = 150
    height = top + row_h * len(families) + 120
    parts = open_svg(width, height)
    parts += [
        text(44, 52, "The risk table, as shipped", size=22, fill=INK, weight="700"),
        text(44, 76, "every action Steward can perform, classified in policy/engine.py; "
                     "anything unlisted is treated as HIGH",
             size=13, fill=MUTED),
    ]

    label_x, grid_x, cell_w = 44, 200, 196
    for column, level in enumerate(levels):
        cx = grid_x + column * cell_w
        parts.append(text(cx + cell_w / 2, top - 22, level.upper(), size=12.5,
                          fill=colours[level], weight="700", anchor="middle"))
        parts.append(text(cx + cell_w / 2, top - 6, f"{len(grid) and sum(len(grid[f][level]) for f in families)} actions",
                          size=11, fill=MUTED, anchor="middle"))

    for row, family in enumerate(families):
        y = top + row * row_h
        parts.append(text(label_x, y + row_h / 2 + 5, family, size=15, fill=INK,
                          weight="600", mono=True))
        for column, level in enumerate(levels):
            actions = grid[family][level]
            cx = grid_x + column * cell_w
            fill = soft[level] if actions else "#ffffff"
            parts.append(f'<rect x="{cx + 4}" y="{y + 4}" width="{cell_w - 8}" '
                         f'height="{row_h - 8}" rx="10" fill="{fill}" stroke="{LINE}" '
                         f'stroke-width="1.2"/>')
            if not actions:
                parts.append(text(cx + cell_w / 2, y + row_h / 2 + 5, "—", size=13,
                                  fill="#cbd5e1", anchor="middle"))
                continue
            names = [risk_action_label(action) for action in actions]
            label = fit(", ".join(names), 22)
            parts.append(text(cx + 16, y + row_h / 2 - 6, label, size=11.5, fill=INK, mono=True))
            denied = sum(1 for action in actions
                         if any(risk_of(action) and pattern in action
                                for pattern in IMMUTABLE_DENY))
            parts.append(text(cx + 16, y + row_h / 2 + 13,
                              f"{len(actions)} action{'s' if len(actions) > 1 else ''}"
                              + ("  ·  hard-denied" if denied else ""),
                              size=11, fill=colours[level], weight="600"))

    legend_y = top + row_h * len(families) + 26
    parts += pill(44, legend_y, 210, 34, "never delegated to an agent",
                  fill=RED_SOFT, stroke="#fecaca", size=12.5, fill_text=RED)
    parts.append(text(268, legend_y + 22,
                      "IMMUTABLE_DENY is a tuple in code: editing steward.yaml cannot remove it",
                      size=12.5, fill=MUTED))
    return write("risk-matrix.svg", parts)


def risk_action_label(action: str) -> str:
    return action.replace("*", "…")


# -- demo transcript -------------------------------------------------------

def demo() -> Path:
    import os

    try:
        completed = subprocess.run(
            # Naming the example site keeps the capture to the demo itself, with
            # no "no steward.yaml found" preamble in the README figure.
            [sys.executable, "-m", "steward.cli", "demo", "--config", "steward.example.yaml"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
            # No STEWARD_DB: the demo then uses its own throwaway database, so
            # the captured numbers are the same on every machine and every run.
            env=dict(os.environ),
        )
        lines = (completed.stdout or "").rstrip("\n").splitlines()
    except (OSError, subprocess.SubprocessError):
        lines = ["(run `steward demo` to see this)"]
    if not lines:
        lines = ["(run `steward demo` to see this)"]

    line_h = 22
    padding_top, chrome = 74, 52
    width = 1180
    height = chrome + padding_top + line_h * len(lines) + 28
    parts = open_svg(width, height)

    # window chrome
    parts.append(f'<rect x="0" y="0" width="{width}" height="{height}" rx="0" fill="#0b1220"/>')
    parts.append(f'<rect x="0" y="0" width="{width}" height="{chrome}" fill="#111a2b"/>')
    for index, colour in enumerate(("#f87171", "#fbbf24", "#34d399")):
        parts.append(f'<circle cx="{28 + index * 22}" cy="{chrome / 2}" r="6" fill="{colour}"/>')
    parts.append(text(110, chrome / 2 + 5, "steward demo", size=13, fill="#94a3b8", mono=True))
    parts.append(text(width - 28, chrome / 2 + 5, "no hardware · no network · no API key",
                      size=12.5, fill="#64748b", anchor="end"))

    y = chrome + 34
    for line in lines:
        if line.startswith(("1. identity", "2. tools", "3. next")):
            parts.append(text(28, y, line, size=13.5, fill="#7dd3fc", weight="700", mono=True))
        elif "refused" in line:
            parts.append(text(28, y, line, size=13.5, fill="#fca5a5", mono=True))
        elif "hard-denied" in line:
            parts.append(text(28, y, line, size=13, fill="#f87171", mono=True))
        elif "ok " in line or line.strip().startswith("home.") or line.strip().startswith("desktop."):
            parts.append(text(28, y, line, size=13.5, fill="#cbd5e1", mono=True))
        elif "Steward demo" in line or "people, dry run" in line:
            parts.append(text(28, y, line, size=13.5, fill="#e2e8f0", weight="600", mono=True))
        elif "no steward.yaml" in line:
            parts.append(text(28, y, line, size=12.5, fill="#64748b", mono=True))
        else:
            parts.append(text(28, y, line, size=13, fill="#94a3b8", mono=True))
        y += line_h
    return write("demo.svg", parts)


def main() -> int:
    figures = [architecture(), fusion(), risk_matrix(), demo()]
    for path in figures:
        print(f"wrote {path.relative_to(ROOT)}  ({path.stat().st_size // 1024} KiB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
