# SQL Server Reliability Lab

**When a database breaks, how long is the shop closed, and which orders are gone?** This lab runs a small web shop on SQL Server in Docker, breaks it on purpose in four ways while orders keep coming in, repairs it with a script, and measures the answer. It also proves every night that the backups can really be restored.

**Live results: [tomasz-grzeskowiak.github.io/sql-reliability-lab](https://tomasz-grzeskowiak.github.io/sql-reliability-lab/)**, updated every night.

[![Tests](https://github.com/tomasz-grzeskowiak/sql-reliability-lab/actions/workflows/tests.yml/badge.svg)](https://github.com/tomasz-grzeskowiak/sql-reliability-lab/actions/workflows/tests.yml)
[![Drills](https://github.com/tomasz-grzeskowiak/sql-reliability-lab/actions/workflows/drills.yml/badge.svg)](https://github.com/tomasz-grzeskowiak/sql-reliability-lab/actions/workflows/drills.yml)

![Replay of the latest lost-server drill: orders stop when the server is destroyed and flow again once a script has moved the shop to the spare server](results/lost-server.svg)

*The latest `lost-server` drill that passed, drawn from its measurements. Orange orders were confirmed, but came in after the last log backup.*

## Why

I worked as a SQL Server DBA, on call for production systems. A backup job that reports success says nothing about the only question that matters at three in the morning: will it restore, how fast, and what will be missing? The way to know is to practise, and the way to keep knowing is to let a machine practise every night.

## The drills

| Drill | What happens | How the lab recovers | Must achieve |
|---|---|---|---|
| `crash` | The server process is killed under load | Starts it again; SQL Server replays its own transaction log | No confirmed order lost |
| `dropped-table` | `DROP TABLE` on the order lines | Finds the `DROP` in the transaction log, saves the tail of the log, restores to just before that record (`STOPBEFOREMARK`) | No confirmed order lost |
| `corrupt-page` | 64 random bytes written into the data file | Reads the damaged page's address from `suspect_pages`, restores only that 8 KB page while the database stays online | No confirmed order lost, the shop stays open |
| `lost-server` | The server and its disks are deleted | Works out the restore order from the headers of the backup files, rebuilds the shop on a spare server, moves the client there | Loses at most what came in since the last log backup |
| `backup-test` | Nothing breaks | Restores the backups on the spare server and compares the content. A copy damaged on purpose has to be refused, so the test is known to be able to fail | Every order up to the last backup is there |

The recovery only uses what an operator would have. It is not told which page was damaged, when the table was dropped or which files exist; it has to find out.

**[The runbooks](docs/runbooks.md)** describe the same repairs for a person: what you see, what to decide first, the SQL, and what the drills do not cover.

## How it is measured

```mermaid
flowchart LR
    C[Client<br/>places orders, writes down<br/>every confirmed one] --> P[(primary)]
    P -->|full, differential<br/>and log backups| B[(backup store)]
    B -->|restore| S[(standby)]
    C -.->|after a lost server| S
    C --> M{Compare}
    P --> M
    S --> M
    M --> R[Results page]
```

- **Lost orders** are counted, not estimated. The client notes every order the server confirmed; after the recovery that list is compared with the database.
- **Time without orders** is the longest gap between two confirmed orders around the failure, as the client saw it.
- **Is it healthy?** After each drill `DBCC CHECKDB` must be clean, the 700,500 seeded rows must match their checksum, every order must add up to its lines, and every order placed after the recovery must be there.

## Run it yourself

You need Docker with about 4 GB of free memory, and Python 3.12 or newer.

```bash
pip install -r requirements.txt
python -m sqllab init --accept-eula   # you accept Microsoft's licence; writes .env with random passwords
python -m sqllab up
python -m sqllab drill crash          # or dropped-table, corrupt-page, lost-server, backup-test, all
python -m sqllab down                 # removes the lab's containers, volumes and backups
```

SQL Server Developer edition is free for development and testing, not for production. Its licence is [here](https://go.microsoft.com/fwlink/?linkid=857698).

The servers listen on `127.0.0.1` only. `pytest` runs the tests of the restore order and the measurements; they need no server.

## Every night on GitHub Actions

[`drills.yml`](.github/workflows/drills.yml) runs the five drills as separate jobs on fresh machines, so they cannot disturb each other. A last job collects the results, commits them to [`results/`](results) and publishes the page. A drill that fails or does not finish is published as failed. GitHub starts scheduled jobs when it has room, so a run can begin hours after its planned time.

![The results page: time without orders and lost orders for each drill](docs/screenshots/results.png)

## What this does not show

- **The seconds do not carry over to a real system.** The database is small, the log is backed up every 6 seconds instead of every few minutes, and a script reacts at once. What carries over is the method, and the rule that the time between log backups decides what a lost server costs.
- **There is no high availability here.** An Always On availability group would move the shop to another server in seconds, but it would copy a dropped table just as fast. Backups are the part that has to work either way.
- **The backup store is a Docker volume.** It survives the loss of a server in the lab; a real one belongs on other hardware, in another place.

## Structure

```
compose.yaml, docker/   two SQL Servers and the backup store
sql/                    the shop's schema and seed data
sqllab/drills.py        the drills: damage, recovery, measurement
sqllab/backups.py       taking backups, and working out the restore order
sqllab/client.py        the client that places orders
sqllab/measure.py       downtime and loss, from the client's notes
sqllab/replay.py        the animation at the top of this page
docs/runbooks.md        the repairs, step by step, for a person
site/                   the results page
```

## Credits

**Author: Tomasz Grześkowiak** · [Portfolio](https://tomasz-grzeskowiak.github.io/) ([this project in my portfolio](https://tomasz-grzeskowiak.github.io/#/project/sql-reliability-lab)) · [LinkedIn](https://www.linkedin.com/in/tomasz-grzeskowiak)<br>Concept, design and code, with AI support in coding.

All data is synthetic. [MIT licence](LICENSE).
