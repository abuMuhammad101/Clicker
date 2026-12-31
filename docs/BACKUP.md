# Backup and restore

The database holds everything: records, history, numbering. The app itself is rebuilt from GitHub.

## What to keep

- **Weekly, and before every release:** run `backend/backup.sh` with the live `DATABASE_URL`, and copy the file off the computer that made it. It holds customer data, so keep it encrypted.
- **Six years:** keep at least one backup per financial year for six years (Income Tax Ordinance, section 174).
- Neon's own history and branches are a convenience, not the backup: check how far back the plan in use reaches.

`pg_dump` must be the same major version as the database or newer.

## Restore

Restore into a new, empty database. Never on top of the live one.

```bash
createdb clicker_restore        # or a new Neon database
pg_restore --no-owner --no-privileges --exit-on-error --dbname="$NEW_DATABASE_URL" backups/clicker-....dump
```

Then point `DATABASE_URL` at it, sign in, and check the latest invoice, payment and history entry.

## Try it

A backup nobody has restored is a guess. Restore one every quarter and note the date here.

| Date | What | Result |
| --- | --- | --- |
| 2026-12-31 | Restore of a test database on a local Postgres 16 | Restored, including the locks on posted documents |

The live database has not been backed up or restored this way yet.
