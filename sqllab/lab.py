"""Puts the lab into a known state before a drill, and checks the database after it."""

from dataclasses import dataclass

from .backups import FOLDER
from .config import ROOT
from .measure import altered_orders, lost_orders
from .server import Error, compose, connect, container, docker, env, query, run, run_script, wait_until_ready

# The same on both servers: a database user finds its login by SID, not by name.
APP_LOGIN_SID = "0x5A0F3C1E9B7D4A6288E1C2D3F4051627"


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str


def up() -> None:
    compose("up", "-d", "--build", "--wait")
    for server in ("primary", "standby"):
        wait_until_ready(server)
        create_login(server)


def up_if_needed() -> None:
    """Skip Docker's build check, which takes longer than most drills, when both servers answer."""
    try:
        for server in ("primary", "standby"):
            create_login(server)
    except Error:
        up()


def create_login(server: str) -> None:
    password = env()["SHOP_APP_PASSWORD"].replace("'", "''")
    query(
        server,
        "IF SUSER_ID('shop_app') IS NULL "
        f"CREATE LOGIN shop_app WITH PASSWORD = '{password}', SID = {APP_LOGIN_SID}, CHECK_POLICY = OFF",
    )


def drop_database(server: str) -> None:
    conn = connect(server)
    try:
        state = run(conn, "SELECT state_desc FROM sys.databases WHERE name = 'Shop'")
        if state and state[0][0] == "ONLINE":
            run(conn, "ALTER DATABASE Shop SET SINGLE_USER WITH ROLLBACK IMMEDIATE")
        run(conn, "DROP DATABASE IF EXISTS Shop")
    finally:
        conn.close()


def fresh_shop() -> list:
    """A new Shop database on primary, none on standby, no old backups. Returns the seed's fingerprint."""
    up_if_needed()
    for server in ("primary", "standby"):
        drop_database(server)
    docker("exec", container("primary"), "sh", "-c", f"rm -f {FOLDER}/*.bak")
    run_script("primary", ROOT / "sql" / "schema.sql")
    run_script("primary", ROOT / "sql" / "seed.sql")
    return fingerprint("primary")


def fingerprint(server: str) -> list:
    """Row counts and checksums of the seeded rows, which no drill is supposed to change."""
    rows = query(
        server,
        """
        SELECT COUNT(*), CHECKSUM_AGG(BINARY_CHECKSUM(*)) FROM dbo.Products
        UNION ALL
        SELECT COUNT(*), CHECKSUM_AGG(BINARY_CHECKSUM(*)) FROM dbo.Orders WHERE ClientRef IS NULL
        UNION ALL
        SELECT COUNT(*), CHECKSUM_AGG(
            BINARY_CHECKSUM(l.OrderId, l.LineNumber, l.ProductId, l.Quantity, l.UnitPrice))
        FROM dbo.OrderLines AS l JOIN dbo.Orders AS o ON o.OrderId = l.OrderId WHERE o.ClientRef IS NULL
        """,
        database="Shop",
    )
    return [tuple(row) for row in rows]


def saved_orders(server: str) -> dict:
    rows = query(
        server, "SELECT ClientRef, Total FROM dbo.Orders WHERE ClientRef IS NOT NULL", database="Shop"
    )
    return {row[0]: row[1] for row in rows}


def check_database(server: str, seed: list) -> list[Check]:
    """Is what came back a healthy database with the right content?"""
    checks = []

    problems = query(server, "DBCC CHECKDB (Shop) WITH NO_INFOMSGS, TABLERESULTS")
    checks.append(Check("DBCC CHECKDB finds no damage", not problems, f"{len(problems)} messages"))

    now = fingerprint(server)
    rows = sum(count for count, _ in now)
    checks.append(Check("The seeded rows are unchanged", now == seed, f"{rows:,} rows compared by checksum"))

    wrong = query(
        server,
        """
        SELECT COUNT(*) FROM dbo.Orders AS o
        LEFT JOIN (
            SELECT OrderId, SUM(Quantity * UnitPrice) AS Total FROM dbo.OrderLines GROUP BY OrderId
        ) AS l ON l.OrderId = o.OrderId
        WHERE l.Total IS NULL OR l.Total <> o.Total
        """,
        database="Shop",
    )[0][0]
    checks.append(Check("Every order still adds up to its lines", wrong == 0, f"{wrong} orders do not"))
    return checks


def check_orders(confirmed: list, saved: dict, failed_at: float) -> list[Check]:
    altered = altered_orders(confirmed, saved)
    late = [c for c in lost_orders(confirmed, saved) if c.at > failed_at]
    return [
        Check(
            "No confirmed order changed its total", not altered, f"{len(altered)} of {len(confirmed)} changed"
        ),
        Check("No order confirmed after the failure is missing", not late, f"{len(late)} missing"),
    ]
