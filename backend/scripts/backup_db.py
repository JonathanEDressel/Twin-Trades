"""Dump the database to a gzipped file, optionally copy it offsite, keep the last N.

    poetry run python -m scripts.backup_db                 # dump, upload if configured, prune
    poetry run python -m scripts.backup_db --no-upload

Settings (.env): DB_* as for the API; BACKUP_DIR, BACKUP_KEEP; BACKUP_S3_BUCKET,
BACKUP_S3_PREFIX, BACKUP_S3_ENDPOINT for the offsite copy (any S3-compatible
store, credentials from the usual AWS_* variables); MYSQL_BIN or
MYSQL_DOCKER_CONTAINER to find mysqldump.

The dump is consistent without locking the app out (--single-transaction, all
tables are InnoDB). It contains sealed data (phone numbers, brokerage tokens)
that is useless without the master key (BROKERAGE_ENCRYPTION_KEY or the KMS key)
and every password hash depends on PASSWORD_PEPPER: back those up separately,
never in the same place as the dumps. See docs/RECOVERY.md.

Exit status is non-zero if anything failed, so a scheduler can alert on it.
"""
import argparse
import gzip
import hashlib
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from app.helper.Config import settings
from scripts._mysql import check_db_name, command

DUMP_ARGS = [
    "--single-transaction",       # consistent snapshot, no table locks
    "--quick",                    # stream rows instead of buffering each table
    "--routines", "--triggers",
    "--hex-blob",                 # binary columns (logos, photos) survive any charset
    "--no-tablespaces",           # needs no PROCESS privilege on MySQL 8
    "--set-gtid-purged=OFF",      # restorable into any server
    "--default-character-set=utf8mb4",
]
TRAILER = b"-- Dump completed"


def dump(out_dir: Path) -> Path:
    name = check_db_name(settings.DB_NAME)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    final = out_dir / f"{name}-{stamp}.sql.gz"
    partial = final.with_suffix(".gz.partial")

    digest = hashlib.sha256()
    tail = b""
    with command("mysqldump", [*DUMP_ARGS, name]) as (argv, env):
        proc = subprocess.Popen(argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        with gzip.open(partial, "wb") as gz:
            for chunk in iter(lambda: proc.stdout.read(1 << 20), b""):
                gz.write(chunk)
                tail = (tail + chunk)[-4096:]
        stderr = proc.stderr.read().decode(errors="replace")
        code = proc.wait()

    # mysqldump writes its trailer only when it finished every table.
    if code != 0 or TRAILER not in tail:
        partial.unlink(missing_ok=True)
        lines = [l for l in stderr.splitlines() if "Using a password" not in l]
        raise SystemExit(f"mysqldump failed (exit {code}): {' '.join(lines)[:500] or 'incomplete dump'}")

    partial.replace(final)
    with open(final, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    final.with_name(final.name + ".sha256").write_text(f"{digest.hexdigest()}  {final.name}\n")
    print(f"wrote {final} ({final.stat().st_size:,} bytes, sha256 {digest.hexdigest()[:16]}...)")
    return final


def upload(path: Path) -> None:
    import boto3   # comes with aioboto3

    client = boto3.client("s3", endpoint_url=settings.BACKUP_S3_ENDPOINT or None)
    for item in (path, path.with_name(path.name + ".sha256")):
        key = f"{settings.BACKUP_S3_PREFIX}{item.name}"
        client.upload_file(str(item), settings.BACKUP_S3_BUCKET, key)
        print(f"uploaded s3://{settings.BACKUP_S3_BUCKET}/{key}")


def prune(out_dir: Path, keep: int) -> None:
    dumps = sorted(out_dir.glob(f"{settings.DB_NAME}-*.sql.gz"))
    for old in dumps[:-keep] if keep > 0 else []:
        old.unlink()
        old.with_name(old.name + ".sha256").unlink(missing_ok=True)
        print(f"removed old local dump {old.name}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out-dir", default=settings.BACKUP_DIR)
    parser.add_argument("--keep", type=int, default=settings.BACKUP_KEEP, help="local dumps to keep")
    parser.add_argument("--no-upload", action="store_true")
    args = parser.parse_args()

    path = dump(Path(args.out_dir))
    if settings.BACKUP_S3_BUCKET and not args.no_upload:
        upload(path)
    elif not args.no_upload:
        print("BACKUP_S3_BUCKET is not set: this dump is only on this machine (not offsite).", file=sys.stderr)
    prune(Path(args.out_dir), args.keep)


if __name__ == "__main__":
    main()
