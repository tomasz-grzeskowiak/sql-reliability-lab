"""Draws the last lost-server drill as a small animation for the README, from what was measured.

Plain SVG and CSS, so GitHub plays it like any other image. Without animation (the reader asked for
less motion, or the program cannot do it) it shows the end: everything is visible by default, and the
animation only hides things until their moment.
"""

from datetime import datetime
from html import escape

FROM_S, TO_S = -6.0, 8.0  # the part of the drill that is shown, in seconds around the failure
HOLD_S = 6.0  # how long the end stays before it starts again
LENGTH_S = TO_S - FROM_S + HOLD_S

LEFT, RIGHT, TOP, BASE = 30, 770, 118, 248

STYLE = """
  svg { --bg: #ffffff; --text: #191919; --text-2: #666666; --line: #e4e4e0; --series: #257de0; --lost: #f47230; }
  @media (prefers-color-scheme: dark) {
    svg { --bg: #191919; --text: #efefef; --text-2: #a3a3a3; --line: #2e2e2e; --series: #338ced; --lost: #e76624; }
  }
  text { font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; font-size: 17px; fill: var(--text); }
  .title { font-size: 23px; font-weight: 600; }
  .muted { fill: var(--text-2); font-size: 15px; }
  .big { font-size: 34px; font-weight: 600; }
  .end { text-anchor: end; }
  .mid { text-anchor: middle; }
  .card { fill: var(--bg); stroke: var(--line); }
  .bar { fill: var(--series); }
  .lost { fill: var(--lost); }
  .base { stroke: var(--line); }
  .fail { stroke: var(--text-2); stroke-width: 1.5; stroke-dasharray: 6 4; }
"""  # noqa: E501


def phase_ends(drill: dict) -> list[float]:
    """When each step of the repair was finished, in seconds after the failure. The last one ends it."""
    ends, end = [], drill["recovery_s"]
    for phase in reversed(drill["phases"]):
        ends.append(max(0.0, end))
        end -= phase["seconds"]
    return ends[::-1]


def replay(drill: dict, finished: str) -> str:
    moments: dict[str, float] = {}

    def at(second: float) -> str:
        """The class that keeps an element hidden until this second of the drill."""
        percent = (min(max(second, FROM_S), TO_S) - FROM_S) / LENGTH_S * 100
        name = f"t{round(percent * 100)}"
        moments[name] = percent
        return name

    def x(second: float) -> float:
        return round(LEFT + (second - FROM_S) / (TO_S - FROM_S) * (RIGHT - LEFT), 1)

    shown = [slot for slot in drill["timeline"] if FROM_S <= slot[0] < TO_S]
    tallest = max((count for _, count, _ in shown), default=1) or 1
    width = round(x(0.5) - x(0) - 3, 1)
    recovered = at(drill["recovery_s"])

    def bar(second: float, count: int, kind: str, moment: str) -> str:
        height = round(count / tallest * (BASE - TOP), 1)
        return (
            f'<rect class="{kind} {moment}" x="{x(second) + 1.5:.1f}" y="{BASE - height:.1f}" '
            f'width="{width}" height="{height}" rx="2"/>'
        )

    bars = []
    for second, count, lost in shown:
        if count:
            bars.append(bar(second, count, "bar", at(second + 0.5)))
        if lost:  # only the comparison after the repair shows which orders are gone
            bars.append(bar(second, lost, "lost", recovered))

    steps = []
    for row, (phase, end) in enumerate(zip(drill["phases"], phase_ends(drill), strict=True)):
        y = 338 + row * 29
        steps.append(
            f'<g class="{at(end)}"><text x="{LEFT}" y="{y}">{escape(phase["name"])}</text>'
            f'<text class="end" x="430" y="{y}">{phase["seconds"]:.1f} s</text></g>'
        )

    day = datetime.fromisoformat(finished)
    body = f"""
<rect class="card" x=".5" y=".5" width="799" height="449" rx="12"/>
<text class="title" x="{LEFT}" y="42">A server and its disks are destroyed. A script moves the shop.</text>
<text class="muted" x="{LEFT}" y="68">The lost-server drill of {day.day} {day:%B %Y}, in real time</text>
<text class="muted" x="{LEFT}" y="104">Orders confirmed, per half second</text>
<g class="{at(0)}"><line class="fail" x1="{x(0)}" y1="88" x2="{x(0)}" y2="{BASE}"/>
<text x="{x(0) + 10}" y="104">Server destroyed</text></g>
{"".join(bars)}
<line class="base" x1="{LEFT}" y1="{BASE}" x2="{RIGHT}" y2="{BASE}"/>
<text class="muted mid" x="{x(-4)}" y="{BASE + 22}">4 s before</text>
<text class="muted mid" x="{x(0)}" y="{BASE + 22}">0</text>
<text class="muted mid" x="{x(4)}" y="{BASE + 22}">4 s after</text>
<text class="muted" x="{LEFT}" y="308">What the script did</text>
{"".join(steps)}
<g class="{recovered}"><text class="big" x="500" y="343">{drill["downtime_s"]:.1f} s</text>
<text class="muted" x="500" y="366">without orders</text>
<text class="big" x="500" y="408">{drill["lost_orders"]}</text>
<rect class="lost" x="500" y="420" width="11" height="11" rx="2"/>
<text class="muted" x="518" y="431">orders lost, from the last {drill["loss_window_s"]:.1f} s</text></g>
"""
    frames = "".join(
        f"  @keyframes {name} {{ 0%, {percent:.2f}% {{ opacity: 0 }} "
        f"{percent + 0.01:.2f}%, 100% {{ opacity: 1 }} }}\n"
        f"  .{name} {{ animation: {name} {LENGTH_S:g}s linear infinite }}\n"
        for name, percent in sorted(moments.items())
    )
    label = (
        f"Orders stop when the server is destroyed and flow again after {drill['downtime_s']:.1f} seconds. "
        f"{drill['lost_orders']} confirmed orders are lost."
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 450" role="img" aria-label="{label}">\n'
        f"<style>{STYLE}  @media (prefers-reduced-motion: no-preference) {{\n{frames}  }}\n</style>"
        f"{body}</svg>\n"
    )
