# Backups and recovery

A backup you have never restored is a rumour. This page covers what to back up,
how, how to restore, and how to undo a bad deploy.

## 1. What must be backed up

| What | Where it lives | Without it |
|---|---|---|
| The database (MySQL) | the DB server | everything is gone |
| **Master key**: `BROKERAGE_ENCRYPTION_KEY` (+ `_VERSION`, and any `BROKERAGE_ENCRYPTION_RETIRED_KEYS`), or the **AWS KMS key** in `KMS_KEY_ID` | `.env` / secret manager / KMS | every user's data key stays wrapped: phone numbers and brokerage tokens in the dump can't be read |
| **`PASSWORD_PEPPER`** | `.env` / secret manager | every peppered password hash is useless: **every user has to reset their password** |
| `JWT_SECRET` | `.env` / secret manager | only signs people out (safe to replace) |
| Apple keys (`secrets/*.p8`, root certs) | `secrets/` | re-download from App Store Connect / Apple PKI |

Rules:

- Keep the master key and pepper in a password manager or secret manager, **never in the same place as the dumps**. A dump stored next to its key is a breach waiting to happen; a dump without its key anywhere is useless.
- A KMS key scheduled for deletion makes every backup unreadable once it's deleted. Never delete a KMS key that any kept backup still needs.
- Robinhood/Fidelity logins (`direct_login_enc`) are also sealed with a key that only the user's phone holds. No backup can recover them: users simply link again.

## 2. Taking backups

```bash
cd backend
poetry run python -m scripts.backup_db              # dump + offsite copy (if configured) + keep last BACKUP_KEEP
poetry run python -m scripts.backup_db --no-upload  # local only
```

- `mysqldump --single-transaction` takes a consistent snapshot without locking the app.
- The file is `BACKUP_DIR/<DB_NAME>-<UTC time>.sql.gz` plus a `.sha256` next to it. A dump that didn't finish is deleted and the script exits non-zero.
- **Offsite**: set `BACKUP_S3_BUCKET` (and `BACKUP_S3_ENDPOINT` for Cloudflare R2 or another S3-compatible store; credentials from `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY`). Give those credentials permission to **put objects only** (no delete), turn on bucket encryption, and set a lifecycle rule (for example 35 days, plus monthly copies kept for a year).
- Tools: `mysqldump`/`mysql` on PATH, in `MYSQL_BIN`, or inside a container named by `MYSQL_DOCKER_CONTAINER` (local development).
- A managed MySQL (RDS, Cloud SQL, PlanetScale...) also has its own snapshots and point-in-time recovery: turn those on too. The dumps are the copy that doesn't depend on that provider.

**Schedule it nightly**, for example cron on the API host:

```cron
30 3 * * * cd /srv/twintrades/backend && poetry run python -m scripts.backup_db >> /var/log/twintrades-backup.log 2>&1 || echo "backup failed" | mail -s "Twin Trades backup FAILED" ops@example.com
```

On Windows, use Task Scheduler with the same command.

**Before** a risky change (a migration, `scripts.rotate_keys --apply`, a bulk fix), take one by hand.

## 3. Restoring

### Rehearsal (do this at least once a quarter, and after any schema change)

```bash
poetry run python -m scripts.restore_db backups/twin_trades-<stamp>.sql.gz \
    --target twin_trades_rehearsal --replace --compare
```

It checks the `.sha256`, restores into the separate `twin_trades_rehearsal` database, and prints the Alembic revision and key-table row counts next to the live ones. Creating a database needs the CREATE privilege: if `DB_USER` doesn't have it, set `RESTORE_DB_USER` / `RESTORE_DB_PASSWORD` for an account that does. Drop the rehearsal database afterwards.

Last rehearsal: 2026-12-09, local dev database into a throwaway MySQL 8.4 container. Checksum OK, revision `b3e5d7f9a1c2`, all 10 key tables matched row for row.

### Real recovery (the database is lost or damaged)

1. **Stop the API and the scheduler** so nothing writes or trades: stop the service or scale it to 0. Jobs run inside the API process.
2. Pick the dump: the newest one taken before the damage. Download it and its `.sha256` from the bucket if this machine lost them.
3. Make sure the master key / KMS key and `PASSWORD_PEPPER` that were live when the dump was made are in the environment.
4. Restore into a **new** database, check it, then switch over:
   ```bash
   poetry run python -m scripts.restore_db <dump> --target twin_trades_restored --compare
   ```
   Then point `DB_NAME` at `twin_trades_restored` (or rename it), or restore straight into an empty `DB_NAME` with `--i-know`.
5. `poetry run alembic current`. If the code being deployed is newer than the dump, run `alembic upgrade head`.
6. Start the API. Check `/admin/system` (database, jobs) and sign in as an admin.
7. **Reconcile with the brokers.** Orders placed after the dump was taken exist at the broker but not in the database. Look at the brokers' order history for that window, and tell the affected users. The `ReconcileOrders` job only follows up on trades it knows about.
8. Write down what happened: the time of the dump used, the data lost, and what was told to users.

## 4. Rolling back a bad deploy

There is no hosting config in the repo yet, so this is by hand:

- **Code**: redeploy the previous commit or tag (`git revert <bad commit>` and deploy, or deploy the previous tag). Tag every production deploy so the last good one is easy to find.
- **Migrations**: prefer rolling *forward* with a fix. `alembic downgrade -1` is safe only when the migration's `downgrade()` doesn't lose data. These downgrades **do** lose or rewrite data, so restore a backup instead:
  - `c9e1f3a5b7d2` (remove SnapTrade): dropped columns come back empty.
  - `f1a3c5e7b9d2` (drop trading limits): limits come back as defaults.
  - `e7c9a1b3d5f0` (trade quantity precision): narrows a numeric column.
  - `c3d4e5f6a7b8` (envelope encryption): re-encrypts every secret and needs the master key.
  - `c5e7a9b1d3f4` (security checklist): drops the `login_audits.reason` values.
  - `d7f9b1c3e5a7` (Google Play Billing): refuses to run while any `store = 'google'` subscription exists; otherwise drops `google_notifications`, the Google columns and `users.store_account_token` (purchases made after it can no longer be tied to their account).
- **App (iOS/Android)**: store builds can't be rolled back. Keep the API backward compatible with the previous app version, and use the server-side kill switches (`ROBINHOOD_DIRECT_ENABLED`, `FIDELITY_DIRECT_ENABLED`, the `*_FETCH_ENABLED` jobs) to turn a broken feature off.
