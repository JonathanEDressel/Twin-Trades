"""Restore a dump made by backup_db.py into a separate database and check it.

    poetry run python -m scripts.restore_db backups/twin_trades-20261209T120000Z.sql.gz \
        --target twin_trades_rehearsal --compare

Restores into --target, never the live database unless you also pass --i-know
(and then only into an empty one). Afterwards it prints the Alembic revision and
row counts of the key tables; --compare puts the live database's counts beside
them (they differ by whatever changed since the dump).

The restored data is only readable with the same master key and
PASSWORD_PEPPER the dump was made under (docs/RECOVERY.md).

Creating the target needs CREATE privilege: set RESTORE_DB_USER and
RESTORE_DB_PASSWORD (e.g. root on a dev container) if DB_USER lacks it.
"""
import argparse
import gzip
import hashlib
import os
import shutil
import subprocess
from pathlib import Path

from app.helper.Config import settings
from scripts._mysql import check_db_name, command, run_sql

KEY_TABLES = [
    "users", "portfolios", "portfolio_holdings", "user_portfolios", "membership_positions",
    "brokerage_connections", "subscriptions", "trade_batches", "trades", "brokerage_audit_logs",
]


def _verify_checksum(path: Path) -> None:
    sidecar = path.with_name(path.name + ".sha256")
    if not sidecar.exists():
        print("no .sha256 next to the dump: skipping the checksum")
        return
    expected = sidecar.read_text().split()[0]
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    if digest.hexdigest() != expected:
        raise SystemExit("checksum mismatch: the dump is damaged or not the one that was made")
    print("checksum ok")


def _counts(database: str, user, password) -> dict[str, str]:
    present = {r[0] for r in run_sql("SHOW TABLES", database, user, password)}
    counts = {}
    for table in KEY_TABLES:
        if table in present:
            counts[table] = run_sql(f"SELECT COUNT(*) FROM `{table}`", database, user, password)[0][0]
        else:
            counts[table] = "missing"
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("dump", type=Path)
    parser.add_argument("--target", required=True, help="database to restore into")
    parser.add_argument("--replace", action="store_true", help="drop --target first if it exists")
    parser.add_argument("--compare", action="store_true", help="show the live database's counts too")
    parser.add_argument("--i-know", action="store_true", help="allow restoring into DB_NAME (disaster recovery)")
    args = parser.parse_args()

    target = check_db_name(args.target)
    if target == settings.DB_NAME and not args.i_know:
        raise SystemExit(f"{target} is the live database. Restore elsewhere, or pass --i-know (see docs/RECOVERY.md).")
    if not args.dump.exists():
        raise SystemExit(f"{args.dump} not found")
    _verify_checksum(args.dump)

    user = os.environ.get("RESTORE_DB_USER") or None
    password = os.environ.get("RESTORE_DB_PASSWORD")

    exists = bool(run_sql(f"SHOW DATABASES LIKE '{target}'", None, user, password))
    if exists and target == settings.DB_NAME:
        if run_sql(f"SHOW TABLES FROM `{target}`", None, user, password):
            raise SystemExit(f"{target} is not empty: drop or rename it first, then restore.")
    elif exists:
        if not args.replace:
            raise SystemExit(f"{target} already exists: pass --replace to drop it first.")
        run_sql(f"DROP DATABASE `{target}`", None, user, password)
    run_sql(f"CREATE DATABASE IF NOT EXISTS `{target}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci",
            None, user, password)

    with command("mysql", ["--default-character-set=utf8mb4", target], user, password) as (argv, env):
        proc = subprocess.Popen(argv, env=env, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        with gzip.open(args.dump, "rb") as gz:
            shutil.copyfileobj(gz, proc.stdin, 1 << 20)
        proc.stdin.close()
        stderr = proc.stderr.read().decode(errors="replace")
        if proc.wait() != 0:
            lines = [l for l in stderr.splitlines() if "Using a password" not in l]
            raise SystemExit(f"restore failed: {' '.join(lines)[:500]}")
    print(f"restored into {target}")

    revision = run_sql("SELECT version_num FROM alembic_version", target, user, password)
    print(f"alembic revision: {revision[0][0] if revision else 'none'}")
    restored = _counts(target, user, password)
    live = _counts(settings.DB_NAME, user, password) if args.compare else {}
    width = max(map(len, KEY_TABLES))
    print(f"{'table':{width}}  {'restored':>10}" + (f"  {'live':>10}" if live else ""))
    for table in KEY_TABLES:
        print(f"{table:{width}}  {restored[table]:>10}" + (f"  {live[table]:>10}" if live else ""))


if __name__ == "__main__":
    main()
