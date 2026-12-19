"""Collects the result of each drill into what the website shows."""

import json
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path

from .config import OBJECTIVES, ROOT
from .replay import replay

NAMES = [*OBJECTIVES, "backup-test"]
HISTORY_LENGTH = 180


def combine(results: dict[str, dict], now: datetime, environment: dict) -> dict:
    """One run. A drill without a result did not finish, and that counts as a failure."""
    drills = [results.get(name) or {"drill": name, "ok": False, "unfinished": True} for name in NAMES]
    return {
        "finished": now.isoformat(timespec="seconds"),
        "ok": all(d["ok"] for d in drills),
        **environment,
        "drills": drills,
    }


def summary(run: dict) -> dict:
    """The line a run keeps in the history once a newer one has taken its place on the page."""
    keep = ("ok", "unfinished", "downtime_s", "lost_orders", "loss_window_s", "restore_s")
    return {
        **{key: value for key, value in run.items() if key != "drills"},
        "drills": {d["drill"]: {k: d[k] for k in keep if k in d} for d in run["drills"]},
    }


def environment() -> dict:
    if os.environ.get("GITHUB_ACTIONS"):
        server, repo, run_id = (os.environ[f"GITHUB_{k}"] for k in ("SERVER_URL", "REPOSITORY", "RUN_ID"))
        return {"where": "GitHub Actions", "url": f"{server}/{repo}/actions/runs/{run_id}"}
    return {"where": "a laptop"}


def publish(folder: Path) -> dict:
    results = {}
    for path in folder.rglob("*.json"):
        result = json.loads(path.read_text(encoding="utf-8"))
        results[result["drill"]] = result
    run = combine(results, datetime.now(UTC), environment())

    target = ROOT / "results"
    target.mkdir(exist_ok=True)
    history_file = target / "history.json"
    history = json.loads(history_file.read_text(encoding="utf-8")) if history_file.exists() else []
    history = [*history, summary(run)][-HISTORY_LENGTH:]
    (target / "latest.json").write_text(
        json.dumps(run, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    lines = ",\n".join(json.dumps(line, ensure_ascii=False) for line in history)
    history_file.write_text(f"[\n{lines}\n]\n", encoding="utf-8")
    moved = results.get("lost-server")
    if moved and moved["ok"]:  # otherwise the README keeps the last one that worked, with its date
        (target / "lost-server.svg").write_text(
            replay(moved, run["finished"]), encoding="utf-8", newline="\n"
        )
    copy_to_site()
    return run


def copy_to_site() -> None:
    data = ROOT / "site" / "data"
    data.mkdir(parents=True, exist_ok=True)
    for name in ("latest.json", "history.json"):
        shutil.copyfile(ROOT / "results" / name, data / name)
