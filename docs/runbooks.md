# Runbooks

The four repairs and the backup test, written for a person instead of a script. Use them to follow what the lab does, or to run a drill by hand.

The SQL in the code blocks is what the [drills](../sqllab/drills.py) run every night, with example file names, pages and LSNs. Advice under **Not covered by the drill** is not tested here.

**Before any of them**

- Write down the time and the exact error message.
- Do not detach the database, delete its log or run a repair option. Each of these can turn a short outage into lost data.
- Stop the jobs that delete old backup files. You may need those files.

| What you see | Go to |
|---|---|
| No connection, but the server and its disks are there | [The server crashed](#the-server-crashed) |
| `Invalid object name`, everything else works | [A table was dropped](#a-table-was-dropped) |
| Error 824, "incorrect checksum" | [A page is damaged](#a-page-is-damaged) |
| No connection, and the machine or its disks are gone | [The whole server is lost](#the-whole-server-is-lost) |
| Nothing is wrong | [Test the backups](#test-the-backups) |

---

## The server crashed

Expected loss: none. SQL Server writes every confirmed transaction to its log first.

1. Start the server.
2. Wait. The server replays its log on its own: confirmed work is written to the data files, unfinished work is undone. Restarting it because this seems slow makes it start again.
3. Run the [checks at the end](#after-every-repair).

**Not covered by the drill:** find out why it stopped before closing the incident. If the database does not come back online, read the error log and treat it as a lost server; the backups are still there.

Drill: `python -m sqllab drill crash`

---

## A table was dropped

Expected loss: none, if the log since the last log backup can still be saved.

**Decide first.** This repair puts the *whole* database back to the moment before the mistake. Anything other tables received afterwards is undone too. In the lab nothing is, because an order cannot be saved without the missing table.

1. Find the mistake in the transaction log. Note the LSN.

   ```sql
   USE Shop;
   SELECT TOP (1) [Current LSN]
   FROM sys.fn_dblog(NULL, NULL)
   WHERE Operation = 'LOP_BEGIN_XACT' AND [Transaction Name] = 'DROPOBJ'
   ORDER BY [Current LSN] DESC;
   ```

2. Keep everyone out, then save the last part of the log. `NORECOVERY` closes the database, so nothing can be added after it.

   ```sql
   USE master;
   ALTER DATABASE Shop SET RESTRICTED_USER WITH ROLLBACK IMMEDIATE;
   BACKUP LOG Shop TO DISK = N'/backups/Shop_tail.bak' WITH NORECOVERY, CHECKSUM, FORMAT, INIT;
   ```

3. Restore the newest full backup, its newest differential, and every log backup after that. [How to find the order](#which-files-in-which-order).

   ```sql
   RESTORE DATABASE Shop FROM DISK = N'/backups/Shop_0001_full.bak' WITH NORECOVERY, CHECKSUM, REPLACE;
   RESTORE DATABASE Shop FROM DISK = N'/backups/Shop_0003_diff.bak' WITH NORECOVERY, CHECKSUM;
   RESTORE LOG Shop FROM DISK = N'/backups/Shop_0004_log.bak' WITH NORECOVERY, CHECKSUM;
   ```

4. Restore the saved log, but stop before the LSN from step 1. Then let people in.

   ```sql
   RESTORE LOG Shop FROM DISK = N'/backups/Shop_tail.bak'
       WITH RECOVERY, STOPBEFOREMARK = 'lsn:0x00000037:00005210:0001';
   ALTER DATABASE Shop SET MULTI_USER;
   ```

**Not covered by the drill**

- *Other tables have moved on.* Restore the backups next to the original under another name, and copy only the missing table back.
- *The `DROP` is no longer in the active log.* A log backup has been taken since, and SQL Server may have reused that part. Restore a copy with `STOPAT`, to a time just before the first error.
- `fn_dblog` is not documented by Microsoft. It only reads, but do not build anything permanent on it.

Drill: `python -m sqllab drill dropped-table`

---

## A page is damaged

Expected loss: none, and the shop can stay open.

**Decide first.** One damaged page is 8 KB. Restoring the whole database for it closes the shop for no reason.

1. Ask the server which pages it found damaged.

   ```sql
   SELECT DISTINCT file_id, page_id
   FROM msdb.dbo.suspect_pages
   WHERE database_id = DB_ID('Shop') AND event_type IN (1, 2, 3);
   ```

2. Pause the scheduled log backups. Restore only that page from the full backup, then apply the differential and the logs as usual.

   ```sql
   RESTORE DATABASE Shop PAGE = '1:3354' FROM DISK = N'/backups/Shop_0001_full.bak' WITH NORECOVERY, CHECKSUM;
   RESTORE DATABASE Shop FROM DISK = N'/backups/Shop_0003_diff.bak' WITH NORECOVERY, CHECKSUM;
   RESTORE LOG Shop FROM DISK = N'/backups/Shop_0004_log.bak' WITH NORECOVERY, CHECKSUM;
   ```

   `PAGE` belongs to the full backup only. The differential refuses it.

3. Back up the log once more and restore that too. It brings the page up to the same moment as the rest of the database.

   ```sql
   BACKUP LOG Shop TO DISK = N'/backups/Shop_tail.bak' WITH CHECKSUM, FORMAT, INIT;
   RESTORE LOG Shop FROM DISK = N'/backups/Shop_tail.bak' WITH RECOVERY, CHECKSUM;
   ```

4. Switch the log backups on again.

**Not covered by the drill**

- `suspect_pages` only lists pages somebody has read. `DBCC CHECKDB` finds the others, so run it before choosing what to restore.
- Keeping the database online during this needs Enterprise or Developer edition.
- A damaged page usually means a damaged disk or controller. Have the hardware checked, or it will happen again.
- `REPAIR_ALLOW_DATA_LOSS` does what its name says. It is for when there is no backup.

Drill: `python -m sqllab drill corrupt-page`

---

## The whole server is lost

Expected loss: everything since the last log backup. Say so early; nobody can repair that part.

1. Make sure the old server cannot come back while you work. Two shops taking orders are worse than none.
2. On the spare server, work out [which files to restore](#which-files-in-which-order) and restore them.

   ```sql
   RESTORE DATABASE Shop FROM DISK = N'/backups/Shop_0001_full.bak' WITH NORECOVERY, CHECKSUM, REPLACE;
   RESTORE DATABASE Shop FROM DISK = N'/backups/Shop_0003_diff.bak' WITH NORECOVERY, CHECKSUM;
   RESTORE LOG Shop FROM DISK = N'/backups/Shop_0004_log.bak' WITH NORECOVERY, CHECKSUM;
   ```

3. When the last log backup is in, and not before, open the database. After this no more log can be added.

   ```sql
   RESTORE DATABASE Shop WITH RECOVERY;
   ```

4. Send the application to the spare server.

**Prepare before it happens:** logins live outside the database and are not in its backup. The lab creates the application's login on both servers with the same SID, so it works at once after the restore.

**Not covered by the drill:** take a full backup on the new server straight away and start its log backups. Until then, a second failure costs everything since the first one.

Drill: `python -m sqllab drill lost-server`

---

## Test the backups

`RESTORE VERIFYONLY` checks that a file is readable. Only a restore proves that the database comes back.

1. Restore the newest backups on another server, as for a [lost server](#the-whole-server-is-lost).
2. Run the [checks](#after-every-repair) on the copy, and compare its content with what should be in it.
3. Once in a while, give the test a damaged file. A test that has never said no proves little.

Drill: `python -m sqllab drill backup-test`

---

## Which files, in which order

The history in `msdb` is lost together with the server, so ask the files:

```sql
RESTORE HEADERONLY FROM DISK = N'/backups/Shop_0001_full.bak';
```

1. **Full** (`BackupType` 1): the one with the highest `LastLSN`.
2. **Differential** (`BackupType` 5): of those whose `DifferentialBaseLSN` equals the full backup's `CheckpointLSN`, the one with the highest `LastLSN`. There may be none.
3. **Logs** (`BackupType` 2): in order of `LastLSN`, skipping those that end before the point already reached. Each one must start at or before that point. If one starts later, a file is missing and the restore has to stop there.

The lab does the same in [`build_chain`](../sqllab/backups.py), with [tests](../tests/test_chain.py).

## After every repair

```sql
DBCC CHECKDB (Shop) WITH NO_INFOMSGS, TABLERESULTS;   -- no rows means no damage found
```

Then check the content, not only the database: are the newest orders there, do orders match their lines, can a new order be placed? Last, write down how long it took and what was lost, and compare that with what the business was promised.
