from xml.etree import ElementTree

from sqllab.replay import phase_ends, replay

DRILL = {
    "recovery_s": 2.5,
    "downtime_s": 2.6,
    "lost_orders": 3,
    "loss_window_s": 0.4,
    "phases": [{"name": "Find <files>", "seconds": 0.5}, {"name": "Restore", "seconds": 1.5}],
    "timeline": [[-7.0, 9, 0], [-1.0, 10, 0], [-0.5, 10, 3], [0.0, 0, 0], [2.5, 8, 0]],
}


def rects(svg: str, kind: str) -> list:
    found = ElementTree.fromstring(svg).iter("{http://www.w3.org/2000/svg}rect")
    return [r for r in found if r.get("class", "").startswith(f"{kind} ")]


def test_steps_end_when_the_repair_does():
    assert phase_ends(DRILL) == [1.0, 2.5]


def test_one_bar_for_each_half_second_with_orders():
    svg = replay(DRILL, "2026-01-02T03:04:05+00:00")
    assert len(rects(svg, "bar")) == 3  # not the one from before the part that is shown
    assert len(rects(svg, "lost")) == 1
    assert "2 January 2026" in svg
