"""Command line: python -m sqllab <command>"""

import argparse
import json
import sys
from pathlib import Path

from .config import ROOT
from .publish import NAMES, publish


def show(result: dict) -> None:
    print(f"\n{result['drill']}: {'PASSED' if result['ok'] else 'FAILED'}")
    for phase in result.get("phases", []):
        print(f"  {phase['seconds']:6.2f} s  {phase['name']}")
    for check in result["checks"]:
        print(f"  [{'ok' if check['ok'] else 'FAIL'}] {check['name']} ({check['detail']})")


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m sqllab", description="SQL Server Reliability Lab")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="write .env with random passwords")
    init.add_argument("--accept-eula", action="store_true", help="you accept Microsoft's SQL Server licence")
    commands.add_parser("up", help="start both servers")
    drill = commands.add_parser("drill", help="break something, recover it, measure it")
    drill.add_argument("name", choices=[*NAMES, "all"])
    drill.add_argument("--out", type=Path, default=ROOT / "out", help="folder for the results")
    pub = commands.add_parser("publish", help="turn the results into the website's data")
    pub.add_argument("--from", dest="folder", type=Path, default=ROOT / "out")
    commands.add_parser("down", help="remove the lab's containers, volumes and backups")
    args = parser.parse_args()

    if args.command == "init":
        from .server import write_env

        path = ROOT / ".env"
        if path.exists():
            print(".env already exists, left as it is")
            return 0
        write_env(path, "Y" if args.accept_eula else "")
        print(
            "Wrote .env" + ("" if args.accept_eula else ". Read the licence, then set ACCEPT_EULA=Y in it.")
        )
        return 0

    if args.command == "publish":
        run = publish(args.folder)
        print(f"Published {sum(d['ok'] for d in run['drills'])} of {len(run['drills'])} passed")
        return 0

    from . import drills, lab

    if args.command == "up":
        lab.up()
    elif args.command == "down":
        drills.clean_up()
    elif args.command == "drill":
        args.out.mkdir(parents=True, exist_ok=True)
        ok = True
        for name in NAMES if args.name == "all" else [args.name]:
            result = drills.backup_test() if name == "backup-test" else drills.run_drill(name)
            text = json.dumps(result, indent=1, ensure_ascii=False)
            (args.out / f"{name}.json").write_text(text + "\n", encoding="utf-8")
            show(result)
            ok = ok and result["ok"]
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
