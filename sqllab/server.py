"""Connections to the two servers, and the Docker commands that start, stop and destroy them."""

import os
import re
import secrets
import subprocess
import time
from functools import cache
from pathlib import Path

import mssql_python

from .config import ROOT

# A pooled connection to a server that has just been killed is worse than none.
mssql_python.pooling(enabled=False)

PORTS = {"primary": 14331, "standby": 14332}
PROJECT = "sql-reliability-lab"

Error = mssql_python.Error


@cache
def env() -> dict[str, str]:
    """Values from .env; real environment variables win, so CI needs no file."""
    values = {}
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.lstrip().startswith("#"):
                values[key.strip()] = value.strip()
    for key in ("ACCEPT_EULA", "MSSQL_SA_PASSWORD", "SHOP_APP_PASSWORD"):
        if os.environ.get(key):
            values[key] = os.environ[key]
    return values


def write_env(path: Path, accept_eula: str) -> None:
    """Create .env with random passwords. They only ever protect ports on this computer."""
    path.write_text(
        f"ACCEPT_EULA={accept_eula}\n"
        f"MSSQL_SA_PASSWORD=Aa1-{secrets.token_hex(16)}\n"
        f"SHOP_APP_PASSWORD=Aa1-{secrets.token_hex(16)}\n",
        encoding="utf-8",
    )


def connect(
    server: str, database: str = "master", user: str = "sa", login_timeout: int = 5, timeout: int = 0
):
    password = env()["MSSQL_SA_PASSWORD" if user == "sa" else "SHOP_APP_PASSWORD"]
    return mssql_python.connect(
        f"Server=127.0.0.1,{PORTS[server]};Database={database};UID={user};PWD={password};"
        "Encrypt=yes;TrustServerCertificate=yes;",
        autocommit=True,
        attrs_before={mssql_python.SQL_ATTR_LOGIN_TIMEOUT: login_timeout},
        timeout=timeout,
    )


def run(conn, sql: str, *params) -> list:
    """Execute a batch to its very end and return the rows of its last result set.

    BACKUP and RESTORE report progress as extra result sets. Closing the cursor before reading them
    all cancels the command halfway, and an error in a later one would go unnoticed.
    """
    cursor = conn.cursor()
    try:
        cursor.execute(sql, params) if params else cursor.execute(sql)
        rows = []
        while True:
            if cursor.description:
                rows = cursor.fetchall()
            if not cursor.nextset():
                return rows
    finally:
        cursor.close()


def query(server: str, sql: str, *params, database: str = "master") -> list:
    conn = connect(server, database)
    try:
        return run(conn, sql, *params)
    finally:
        conn.close()


def run_script(server: str, path: Path) -> None:
    """Run a .sql file, batch by batch (GO is a client convention, not T-SQL)."""
    conn = connect(server)
    try:
        for batch in re.split(r"(?im)^\s*GO\s*$", path.read_text(encoding="utf-8")):
            if batch.strip():
                run(conn, batch)
    finally:
        conn.close()


def wait_until_ready(server: str, timeout: float = 90) -> None:
    deadline = time.monotonic() + timeout
    while True:
        try:
            query(server, "SELECT 1")
            return
        except Error:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.2)


def docker(*args: str, data: bytes | None = None) -> bytes:
    result = subprocess.run(["docker", *args], input=data, capture_output=True, cwd=ROOT)
    if result.returncode:
        raise RuntimeError(f"docker {' '.join(args[:3])} failed: {result.stderr.decode(errors='replace')}")
    return result.stdout


def compose(*args: str) -> bytes:
    return docker("compose", *args)


def container(server: str) -> str:
    return f"{PROJECT}-{server}-1"
