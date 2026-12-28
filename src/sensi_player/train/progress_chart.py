"""progress.html: the scoring rate of every snapshot, with the leaps marked.

One file with no outside parts, so it opens from disk by double-click. It
reloads itself every minute while training goes on.
"""

from __future__ import annotations

import html
import math
from collections.abc import Sequence
from pathlib import Path

from sensi_player.train.snapshots import TEST_TRIES, Snapshot, read_snapshots

CHART = "progress.html"
W, H = 860, 340  # the drawing, in its own units; it scales to the window
LEFT, RIGHT, TOP, BOTTOM = 52, 24, 44, 40

STYLE = """
:root { color-scheme: light; --page:#f7f7f7; --card:#ffffff; --ink:#191919; --soft:#666666;
  --grid:#e6e6e6; --line:#257de0; --leap:#f47230; }
@media (prefers-color-scheme: dark) { :root { color-scheme: dark; --page:#111111;
  --card:#191919; --ink:#efefef; --soft:#9c9c9c; --grid:#303030; --line:#338ced;
  --leap:#e76624; } }
body { margin:0; padding:24px 16px; background:var(--page); color:var(--ink);
  font:15px/1.5 -apple-system, "Segoe UI", sans-serif; }
main { max-width:900px; margin:auto; }
h1 { font-size:22px; margin:0 0 4px; } p { margin:0 0 16px; color:var(--soft); }
section { background:var(--card); border-radius:10px; padding:16px; margin-bottom:16px;
  overflow-x:auto; }
svg { display:block; width:100%; min-width:560px; height:auto; }
svg text { font-size:12px; fill:var(--soft); } svg .strong { fill:var(--ink); font-weight:600; }
.hit { fill:transparent; } g.point:hover .dot, g.point:focus .dot { stroke:var(--ink); }
g.point { outline:none; }
#tip { min-height:1.5em; color:var(--ink); margin:8px 0 0; }
table { border-collapse:collapse; width:100%; font-variant-numeric:tabular-nums; }
th, td { text-align:right; padding:5px 10px; border-bottom:1px solid var(--grid); }
th { color:var(--soft); font-weight:500; } tr.leap td { font-weight:600; }
td:last-child, th:last-child { text-align:left; }
"""
SCRIPT = """
const tip = document.getElementById("tip"), rest = tip.textContent;
for (const g of document.querySelectorAll("g.point")) {
  const show = () => { tip.textContent = g.dataset.tip; };
  const hide = () => { tip.textContent = rest; };
  g.addEventListener("mouseenter", show); g.addEventListener("focus", show);
  g.addEventListener("mouseleave", hide); g.addEventListener("blur", hide);
}
"""


def likely_range(goals: int, tries: int) -> tuple[float, float]:
    """Where the true scoring rate probably lies (95% Wilson interval)."""
    z = 1.96
    p, scale = goals / tries, 1 + z * z / tries
    middle = (p + z * z / (2 * tries)) / scale
    half = z * math.sqrt(p * (1 - p) / tries + z * z / (4 * tries * tries)) / scale
    return max(middle - half, 0.0), min(middle + half, 1.0)


def short(decisions: float) -> str:
    if decisions >= 1_000_000:
        return f"{decisions / 1_000_000:.3g}M"
    return f"{decisions / 1000:.3g}k" if decisions else "0"


def write_chart(folder: Path) -> Path:
    path = folder / CHART
    path.write_text(render(folder.name, read_snapshots(folder)), encoding="utf-8")
    return path


def render(run: str, snapshots: Sequence[Snapshot]) -> str:
    leaps = [s for s in snapshots if s.leap]
    if not snapshots:
        summary = "No snapshot has been tested yet."
    else:
        now = snapshots[-1]
        found = "No leap yet" if not leaps else f"{len(leaps)} leap{'s' * (len(leaps) > 1)} so far"
        summary = (
            f"The newest snapshot scored in {now.goals} of {now.tries} tries after "
            f"{short(now.decisions)} decisions ({now.hours:.1f} hours). {found}."
        )
    body = _svg(snapshots) if snapshots else ""
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta http-equiv="refresh" content="60">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Training progress: {html.escape(run)}</title><style>{STYLE}</style></head>
<body><main><h1>Training progress: {html.escape(run)}</h1><p>{summary}</p>
<section>{body}
<p id="tip">Every snapshot plays the same {TEST_TRIES} tries. The shaded band shows how far
luck could have shifted the result. Orange marks a leap that a second test confirmed.</p></section>
<section>{_table(snapshots)}</section></main><script>{SCRIPT}</script></body></html>
"""


def _svg(snapshots: Sequence[Snapshot]) -> str:
    most = max(snapshots[-1].decisions, 1)

    def x(decisions: float) -> float:
        return LEFT + (W - LEFT - RIGHT) * decisions / most

    def y(rate: float) -> float:
        return TOP + (H - TOP - BOTTOM) * (1 - rate)

    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Scoring rate by snapshot">']
    out.append(f'<text x="{LEFT}" y="16" class="strong">Tries that ended in a goal</text>')
    for pct in (0, 25, 50, 75, 100):
        at = y(pct / 100)
        out.append(
            f'<line x1="{LEFT}" x2="{W - RIGHT}" y1="{at:.1f}" y2="{at:.1f}" '
            f'stroke="var(--grid)"/><text x="{LEFT - 8}" y="{at + 4:.1f}" '
            f'text-anchor="end">{pct}%</text>'
        )
    step = _tick_step(most)
    for i in range(int(most // step) + 1):
        out.append(
            f'<text x="{x(i * step):.1f}" y="{H - 18}" text-anchor="middle">'
            f"{short(i * step)}</text>"
        )
    out.append(f'<text x="{W - RIGHT}" y="{H - 2}" text-anchor="end">decisions trained</text>')

    ranges = [likely_range(s.goals, s.tries) for s in snapshots]
    upper = [f"{x(s.decisions):.1f},{y(r[1]):.1f}" for s, r in zip(snapshots, ranges, strict=True)]
    lower = [f"{x(s.decisions):.1f},{y(r[0]):.1f}" for s, r in zip(snapshots, ranges, strict=True)]
    band = " ".join(upper + lower[::-1])
    out.append(f'<polygon points="{band}" fill="var(--line)" opacity="0.14"/>')
    line = " ".join(f"{x(s.decisions):.1f},{y(s.rate):.1f}" for s in snapshots)
    out.append(
        f'<polyline points="{line}" fill="none" stroke="var(--line)" stroke-width="2" '
        'stroke-linejoin="round" stroke-linecap="round"/>'
    )
    label_end = -math.inf
    for s in snapshots:
        cx, cy = x(s.decisions), y(s.rate)
        radius, color = (7, "--leap") if s.leap else (4, "--line")
        tip = html.escape(_sentence(s))
        out.append(f'<g class="point" tabindex="0" data-tip="{tip}" aria-label="{tip}">')
        out.append(
            f'<circle class="dot" cx="{cx:.1f}" cy="{cy:.1f}" r="{radius}" fill="var({color})" '
            'stroke="var(--card)" stroke-width="2"/>'
        )
        # Up and to the left, where a leap leaves room. Leaps close together would
        # write over each other; the table names them all.
        if s.leap and cx - 85 > label_end:
            place = f'x="{cx - 11:.1f}" y="{cy - 6:.1f}" text-anchor="end"'
            if cx - 85 < LEFT:
                place = f'x="{cx:.1f}" y="{cy - 13:.1f}" text-anchor="middle"'
            out.append(f'<text class="strong" {place}>Leap: no. {s.number}</text>')
            label_end = cx
        out.append(f'<circle class="hit" cx="{cx:.1f}" cy="{cy:.1f}" r="13"/></g>')
    out.append("</svg>")
    return "".join(out)


def _tick_step(most: int) -> float:
    """A round step that gives at most seven ticks."""
    size: float = 10.0 ** math.floor(math.log10(most))
    return next(size * m for m in (0.1, 0.2, 0.5, 1, 2, 5) if most / (size * m) <= 7)


def _sentence(s: Snapshot) -> str:
    text = f"Snapshot {s.number}, {short(s.decisions)} decisions: {s.goals} of {s.tries} scored"
    if s.goal_seconds is not None:
        text += f", {s.goal_seconds:.0f} s each"
    if s.conceded:
        text += f", {s.conceded} conceded"
    return text + (". Leap." if s.leap else ".")


def _table(snapshots: Sequence[Snapshot]) -> str:
    rows = []
    against = any(s.conceded for s in snapshots)
    for s in reversed(snapshots):
        speed = "" if s.goal_seconds is None else f"{s.goal_seconds:.0f} s"
        rows.append(
            f"<tr{' class=leap' if s.leap else ''}><td>{s.number}</td><td>{s.decisions:,}</td>"
            f"<td>{s.hours:.1f}</td><td>{s.goals} of {s.tries}</td>"
            f"{f'<td>{s.conceded}</td>' if against else ''}<td>{speed}</td>"
            f"<td>{'Leap' if s.leap else ''}</td></tr>"
        )
    return (
        "<table><tr><th>Snapshot</th><th>Decisions</th><th>Hours</th><th>Scored</th>"
        f"{'<th>Conceded</th>' if against else ''}<th>Time to score</th><th></th></tr>"
        f"{''.join(rows)}</table>"
    )
