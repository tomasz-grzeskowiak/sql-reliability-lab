from datetime import UTC, datetime

from sqllab.publish import NAMES, combine, summary

NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def passed(name):
    return {"drill": name, "ok": True, "downtime_s": 1.5, "timeline": [[0, 1]]}


def test_a_run_passes_when_every_drill_did():
    assert combine({n: passed(n) for n in NAMES}, NOW, {})["ok"]


def test_a_missing_result_is_a_failure():
    run = combine({n: passed(n) for n in NAMES[1:]}, NOW, {})
    assert not run["ok"]
    assert run["drills"][0] == {"drill": NAMES[0], "ok": False, "unfinished": True}


def test_history_keeps_the_numbers_and_drops_the_detail():
    line = summary(combine({n: passed(n) for n in NAMES}, NOW, {"where": "here"}))
    assert line["where"] == "here"
    assert line["drills"]["crash"] == {"ok": True, "downtime_s": 1.5}
