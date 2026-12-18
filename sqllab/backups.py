"""Taking backups, and working out which ones a restore needs."""

import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass

from .server import connect, query, run

FOLDER = "/backups"


@dataclass(frozen=True)
class Backup:
    """The parts of a backup file's header that decide where it fits in a restore."""

    path: str
    kind: str  # "full", "diff" or "log"
    first_lsn: int
    last_lsn: int
    checkpoint_lsn: int
    base_lsn: int | None  # for a differential: checkpoint_lsn of the full backup it builds on


class BrokenChain(Exception):
    """The files do not form an unbroken path from a full backup to the newest log backup."""


def build_chain(backups: list[Backup]) -> list[Backup]:
    """The files to restore, in order: newest full, its newest differential, every log after that.

    Uses only the headers of the files. The history tables in msdb would give the same answer, but
    they are lost together with the server, which is exactly when the answer is needed.
    """
    fulls = [b for b in backups if b.kind == "full"]
    if not fulls:
        raise BrokenChain("no full backup")
    full = max(fulls, key=lambda b: b.last_lsn)
    diffs = [b for b in backups if b.kind == "diff" and b.base_lsn == full.checkpoint_lsn]
    chain = [full]
    if diffs:
        chain.append(max(diffs, key=lambda b: b.last_lsn))

    reached = chain[-1].last_lsn
    for log in sorted((b for b in backups if b.kind == "log"), key=lambda b: b.last_lsn):
        if log.last_lsn <= reached:
            continue  # everything in it is already restored
        if log.first_lsn > reached:
            raise BrokenChain(f"log records are missing before {log.path}")
        chain.append(log)
        reached = log.last_lsn
    return chain


KINDS = {1: "full", 2: "log", 5: "diff"}


def read_headers(server: str) -> list[Backup]:
    """Read the header of every backup file in the store, as seen from the given server."""
    conn = connect(server)
    try:
        paths = [
            row[0]
            for row in run(
                conn,
                "SELECT full_filesystem_path FROM sys.dm_os_enumerate_filesystem(?, N'*.bak')",
                FOLDER,
            )
        ]
        backups = []
        for path in sorted(paths):
            cursor = conn.cursor()
            cursor.execute(f"RESTORE HEADERONLY FROM DISK = N'{path}'")
            names = [column[0] for column in cursor.description]
            header = dict(zip(names, cursor.fetchone(), strict=True))
            cursor.close()
            base = header["DifferentialBaseLSN"]
            backups.append(
                Backup(
                    path=path,
                    kind=KINDS[header["BackupType"]],
                    first_lsn=int(header["FirstLSN"]),
                    last_lsn=int(header["LastLSN"]),
                    checkpoint_lsn=int(header["CheckpointLSN"]),
                    base_lsn=int(base) if base is not None else None,
                )
            )
        return backups
    finally:
        conn.close()


def restore(server: str, chain: list[Backup], *, page: str | None = None) -> None:
    """Restore a chain and leave the database waiting for more log (NORECOVERY).

    With page ("file:page"), only that page is restored and the rest of the database stays online. The
    page is named once, with the full backup; the files after it are applied as usual.
    """
    conn = connect(server)
    try:
        for backup in chain:
            what = "LOG" if backup.kind == "log" else "DATABASE"
            pages = f" PAGE = '{page}'" if page and backup.kind == "full" else ""
            replace = ", REPLACE" if backup.kind == "full" and not page else ""
            run(
                conn,
                f"RESTORE {what} Shop{pages} FROM DISK = N'{backup.path}' WITH NORECOVERY, CHECKSUM{replace}",
            )
    finally:
        conn.close()


class BackupSchedule:
    """Takes a full backup, then a log backup at a fixed interval, with one differential on the way."""

    def __init__(self, server: str, interval: float):
        self.server = server
        self.interval = interval
        self.last_finished = 0.0
        self._number = 0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._taken = threading.Condition()
        self._logs = 0
        self.error: Exception | None = None

    def take(self, kind: str, options: str = "") -> str:
        with self._lock:
            return self._take(kind, options)

    def _take(self, kind: str, options: str = "") -> str:
        self._number += 1
        path = f"{FOLDER}/Shop_{self._number:04d}_{kind}.bak"
        what = "LOG" if kind == "log" else "DATABASE"
        differential = "DIFFERENTIAL, " if kind == "diff" else ""
        query(
            self.server,
            f"BACKUP {what} Shop TO DISK = N'{path}' "
            f"WITH {differential}CHECKSUM, COMPRESSION, FORMAT, INIT{options}",
        )
        return path

    def start(self) -> None:
        self.take("full")
        self.last_finished = time.monotonic()
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.wait(max(0.0, self.last_finished + self.interval - time.monotonic())):
            with self._lock:
                if self._stop.is_set():
                    return
                try:
                    self._take("log")
                    if self._logs == 0:
                        self._take("diff")
                except Exception as error:  # the server may be down, which is the point of the lab
                    self.error = error
                    return
                self.last_finished = time.monotonic()
            with self._taken:
                self._logs += 1
                self._taken.notify_all()

    def wait_for_logs(self, count: int, timeout: float = 60) -> None:
        with self._taken:
            if not self._taken.wait_for(lambda: self._logs >= count or self.error, timeout) or self.error:
                raise RuntimeError(f"log backups stopped: {self.error}")

    def cancel(self) -> None:
        """No more backups after this. Does not wait for one that is running."""
        self._stop.set()

    def stop(self) -> None:
        self.cancel()
        if self._thread.is_alive():
            self._thread.join(timeout=30)

    @contextmanager
    def between_backups(self):
        """Hold the schedule still for a moment, so a failure never lands inside a running backup."""
        with self._lock:
            yield
