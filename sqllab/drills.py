"""The drills. Each one breaks something under load, recovers it, and measures the cost.

A drill is told only what an operator would see. It may use what it knows while it causes the damage,
but the recovery has to find its own facts: which table went missing, which page is damaged, which
backups exist.
"""

import random
import time
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, datetime

from . import lab, measure
from .backups import FOLDER, BackupSchedule, build_chain, read_headers, restore
from .client import Client
from .config import LOG_BACKUP_INTERVAL_S, OBJECTIVES, ORDERS_PER_SECOND
from .lab import Check
from .server import Error, compose, container, docker, query, wait_until_ready

PAGE_SIZE = 8192


def server_message(error: Exception) -> str:
    """The server's own words, without what the driver puts in front of them."""
    return str(error).rpartition("[SQL Server]")[2]


def server_version(server: str) -> str:
    return query(server, "SELECT CAST(SERVERPROPERTY('ProductVersion') AS varchar(30))")[0][0]


class Drill:
    """Everything the drills share: the seeded shop, a client at work, backups running, a stopwatch."""

    def __init__(self, name: str):
        self.name = name
        self.started = datetime.now(UTC)
        self.seed = lab.fresh_shop()
        self.schedule = BackupSchedule("primary", LOG_BACKUP_INTERVAL_S)
        self.client = Client("primary", ORDERS_PER_SECOND)
        self.server = "primary"  # where the shop lives; changes if it moves
        self.failed_at = 0.0
        self.recovered_at = 0.0
        self.phases: list[dict] = []
        self.checks: list[Check] = []
        self.notes: dict = {}

    def run(self, scenario: Callable[["Drill"], None]) -> dict:
        try:
            self.schedule.start()
            self.client.start()
            # One full backup, two log backups and a differential, then a random moment before the next.
            self.schedule.wait_for_logs(2)
            time.sleep(random.uniform(0.2, 0.8) * LOG_BACKUP_INTERVAL_S)
            scenario(self)
            self.client.wait_for_order_after(self.recovered_at)
            # Let normal traffic run for a while, so the checks and the chart cover it too.
            time.sleep(max(3.0, self.failed_at + 9.0 - time.monotonic()))
        finally:
            self.client.stop()
            self.schedule.stop()
        return self.result()

    def fails_now(self) -> None:
        """Call this once the damage is done, not before: a server being killed still confirms orders."""
        self.failed_at = time.monotonic()

    @contextmanager
    def phase(self, name: str):
        begin = time.monotonic()
        yield
        self.recovered_at = time.monotonic()
        self.phases.append({"name": name, "seconds": round(self.recovered_at - begin, 2)})

    def result(self) -> dict:
        confirmed = self.client.confirmed
        saved = lab.saved_orders(self.server)
        lost = measure.lost_orders(confirmed, saved)
        downtime = measure.downtime(confirmed, self.failed_at)
        window = measure.loss_window(lost, self.failed_at)
        objective = OBJECTIVES[self.name]
        self.checks += lab.check_database(self.server, self.seed)
        self.checks += lab.check_orders(confirmed, saved, self.failed_at)
        self.checks += [
            Check(
                f"Orders flow again within {objective.max_downtime_s:g} s",
                downtime <= objective.max_downtime_s,
                f"{downtime:.1f} s",
            ),
            Check(
                f"Lost orders reach back at most {objective.max_loss_window_s:g} s"
                if objective.max_loss_window_s
                else "No confirmed order is lost",
                window <= objective.max_loss_window_s and (bool(objective.max_loss_window_s) or not lost),
                f"{len(lost)} of {len(confirmed)} lost" + (f", back {window:.1f} s" if lost else ""),
            ),
        ]
        return {
            "drill": self.name,
            "started": self.started.isoformat(timespec="seconds"),
            "ok": all(c.ok for c in self.checks),
            "downtime_s": round(downtime, 2),
            "lost_orders": len(lost),
            "loss_window_s": round(window, 2),
            "recovery_s": round(self.recovered_at - self.failed_at, 2),
            "confirmed_orders": len(confirmed),
            "phases": self.phases,
            "checks": [vars(c) for c in self.checks],
            "timeline": measure.timeline(confirmed, lost, self.failed_at),
            "notes": self.notes,
            "version": server_version(self.server),
        }


def crash(d: Drill) -> None:
    """The server process is killed in the middle of its work, as in a power cut."""
    with d.schedule.between_backups():
        docker("kill", container("primary"))
        d.fails_now()
    with d.phase("Start the server; it replays its own log"):
        docker("start", container("primary"))
        wait_until_ready("primary")
        d.client.wait_for_order_after(d.failed_at)


def dropped_table(d: Drill) -> None:
    """Somebody runs DROP TABLE in the wrong window."""
    errors = len(d.client.errors)
    with d.schedule.between_backups():
        query("primary", "DROP TABLE dbo.OrderLines", database="Shop")
        d.fails_now()
        with d.phase("Notice it: the client gets errors"):
            d.notes["client_saw"] = d.client.wait_for_error_after(errors)
        d.schedule.cancel()

    with d.phase("Find the exact moment in the transaction log"):
        rows = query(
            "primary",
            "SELECT TOP (1) [Current LSN] FROM sys.fn_dblog(NULL, NULL) "
            "WHERE Operation = 'LOP_BEGIN_XACT' AND [Transaction Name] = 'DROPOBJ' "
            "ORDER BY [Current LSN] DESC",
            database="Shop",
        )
        if not rows:
            raise RuntimeError("no DROP TABLE in the active log")
        lsn = rows[0][0]
        d.notes["stopped_before_lsn"] = lsn

    with d.phase("Save the last bit of log and close the database"):
        query("primary", "ALTER DATABASE Shop SET RESTRICTED_USER WITH ROLLBACK IMMEDIATE")
        chain = build_chain(read_headers("primary"))
        tail = f"{FOLDER}/Shop_tail.bak"
        query("primary", f"BACKUP LOG Shop TO DISK = N'{tail}' WITH NORECOVERY, CHECKSUM, FORMAT, INIT")

    with d.phase("Restore to just before the mistake"):
        restore("primary", chain)
        query(
            "primary", f"RESTORE LOG Shop FROM DISK = N'{tail}' WITH RECOVERY, STOPBEFOREMARK = 'lsn:0x{lsn}'"
        )
        query("primary", "ALTER DATABASE Shop SET MULTI_USER")
        d.client.wait_for_order_after(d.failed_at)
    d.notes["restored_files"] = len(chain) + 1


def corrupt_page(d: Drill) -> None:
    """The disk silently damages 8 KB in the middle of the largest table."""
    pages_of_table = query(
        "primary",
        """
        SELECT allocated_page_file_id, allocated_page_page_id
        FROM sys.dm_db_database_page_allocations(
            DB_ID(), OBJECT_ID('dbo.OrderLines'), 1, NULL, 'DETAILED')
        WHERE page_type_desc = 'DATA_PAGE'
        ORDER BY allocated_page_page_id
        """,
        database="Shop",
    )
    page = pages_of_table[len(pages_of_table) // 2]
    file = query(
        "primary", "SELECT physical_name FROM sys.database_files WHERE file_id = 1", database="Shop"
    )[0][0]

    with d.schedule.between_backups():
        query("primary", "CHECKPOINT", database="Shop")
        docker(
            "exec", "-i", container("primary"),
            "dd", f"of={file}", "bs=1", f"seek={page[1] * PAGE_SIZE + 4000}",
            "conv=notrunc,fsync", "status=none",
            data=random.randbytes(64),
        )  # fmt: skip
        d.fails_now()
        query("primary", "DBCC DROPCLEANBUFFERS")  # or the undamaged copy in memory would hide it

    with d.phase("Notice it: a read fails its checksum"):
        try:
            query(
                "primary",
                "SELECT SUM(Quantity * UnitPrice) FROM dbo.OrderLines WITH (INDEX(1))",
                database="Shop",
            )
            raise RuntimeError("the damaged page was read without an error")
        except Error as error:
            d.notes["reader_saw"] = server_message(error)

    with d.phase("Ask the server which pages are damaged"):
        damaged = query(
            "primary",
            "SELECT DISTINCT file_id, page_id FROM msdb.dbo.suspect_pages "
            "WHERE database_id = DB_ID('Shop') AND event_type IN (1, 2, 3)",
        )
        pages = [f"{file_id}:{page_id}" for file_id, page_id in damaged]
        d.notes["damaged_pages"] = pages
    d.checks.append(
        Check(
            "It found the page that was damaged, and only that",
            pages == [f"{page[0]}:{page[1]}"],
            ", ".join(pages),
        )
    )

    with d.phase("Restore that page while the shop stays open"):
        d.schedule.stop()
        restore("primary", build_chain(read_headers("primary")), page=",".join(pages))
        tail = f"{FOLDER}/Shop_tail.bak"
        query("primary", f"BACKUP LOG Shop TO DISK = N'{tail}' WITH CHECKSUM, FORMAT, INIT")
        query("primary", f"RESTORE LOG Shop FROM DISK = N'{tail}' WITH RECOVERY, CHECKSUM")


def lost_server(d: Drill) -> None:
    """The server and its disks are gone. All that is left is the backup store."""
    errors = len(d.client.errors)
    with d.schedule.between_backups():
        docker("kill", container("primary"))
        d.fails_now()
        docker("rm", container("primary"))
        docker("volume", "rm", "sql-reliability-lab_primary-data")
        d.schedule.cancel()
    with d.phase("Notice it: the client gets errors"):
        d.notes["client_saw"] = d.client.wait_for_error_after(errors)

    with d.phase("Work out from the files what to restore"):
        chain = build_chain(read_headers("standby"))
        d.notes["restored_files"] = len(chain)

    with d.phase("Restore on the standby server"):
        restore("standby", chain)
        query("standby", "RESTORE DATABASE Shop WITH RECOVERY")

    with d.phase("Send the client to the standby"):
        d.server = d.client.server = "standby"
        d.client.wait_for_order_after(d.failed_at)


DRILLS = {
    "crash": crash,
    "dropped-table": dropped_table,
    "corrupt-page": corrupt_page,
    "lost-server": lost_server,
}


def run_drill(name: str) -> dict:
    return Drill(name).run(DRILLS[name])


def backup_test() -> dict:
    """Not a failure but the nightly question: would last night's backups actually restore?

    Also the test of the test. A check that has never said no proves little, so a copy of the full
    backup is damaged on purpose and has to be refused.
    """
    started = datetime.now(UTC)
    seed = lab.fresh_shop()
    schedule, client = BackupSchedule("primary", LOG_BACKUP_INTERVAL_S), Client("primary", ORDERS_PER_SECOND)
    try:
        schedule.start()
        client.start()
        schedule.wait_for_logs(2)
        schedule.stop()
        covered_until = time.monotonic()
        schedule.take("log")
    finally:
        client.stop()
        schedule.stop()

    begin = time.monotonic()
    chain = build_chain(read_headers("standby"))
    restore("standby", chain)
    query("standby", "RESTORE DATABASE Shop WITH RECOVERY")
    restore_s = time.monotonic() - begin

    checks = lab.check_database("standby", seed)
    expected = [c for c in client.confirmed if c.at <= covered_until]
    missing = measure.lost_orders(expected, lab.saved_orders("standby"))
    checks.append(
        Check("Every order confirmed before the last backup is in it", not missing,
              f"{len(missing)} of {len(expected)} missing")
    )  # fmt: skip

    damaged = f"{FOLDER}/damaged.bak"
    size = int(docker("exec", container("standby"), "stat", "-c", "%s", chain[0].path))
    docker("exec", container("standby"), "cp", chain[0].path, damaged)
    docker(
        "exec", "-i", container("standby"),
        "dd", f"of={damaged}", "bs=1", f"seek={size // 2}", "conv=notrunc", "status=none",
        data=random.randbytes(64),
    )  # fmt: skip
    try:
        query("standby", f"RESTORE VERIFYONLY FROM DISK = N'{damaged}' WITH CHECKSUM")
        refused, reason = False, "accepted"
    except Error as error:
        refused, reason = True, server_message(error)
    checks.append(Check("A backup damaged on purpose is refused", refused, reason))

    return {
        "drill": "backup-test",
        "started": started.isoformat(timespec="seconds"),
        "ok": all(c.ok for c in checks),
        "restore_s": round(restore_s, 2),
        "restored_files": len(chain),
        "restored_orders": len(expected),
        "checks": [vars(c) for c in checks],
        "version": server_version("standby"),
    }


def clean_up() -> None:
    """Remove the lab's containers, volumes and backups. Nothing else on the computer is touched."""
    compose("down", "--volumes")
