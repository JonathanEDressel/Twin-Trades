"""Re-wrap every user's data key with the current master key.

Run after changing the master key. Take a backup first
(python -m scripts.backup_db) and keep the OLD key until a restore of that
backup has been checked: see docs/RECOVERY.md.

1. Local key: move the old key into BROKERAGE_ENCRYPTION_RETIRED_KEYS as
   "<old version>:<old hex>", put the new key in BROKERAGE_ENCRYPTION_KEY and
   bump BROKERAGE_ENCRYPTION_KEY_VERSION.
   KMS: set KMS_KEY_ID to the new key (keep the old key enabled until done).
2. Run:  poetry run python -m scripts.rotate_keys          (dry run)
         poetry run python -m scripts.rotate_keys --apply
3. When it reports 0 keys left on old master keys, remove the retired key
   from the config (or schedule the old KMS key for deletion).

Field ciphertext is not touched: only the small wrapped data keys change, so
this is quick and safe to re-run. Each user is committed on its own.
"""
import argparse
import asyncio

from sqlalchemy import select, update

from app.helper import Crypto
from app.helper.Database import SessionFactory
from app.models.UserModel import User


async def rotate(apply: bool) -> None:
    target = Crypto.current_kek_id()
    async with SessionFactory() as session:
        rows = (await session.execute(
            select(User.id, User.dek_wrapped, User.dek_kek_id)
            .where(User.dek_wrapped.is_not(None), User.dek_kek_id != target)
        )).all()
        print(f"{len(rows)} data keys are wrapped by an old master key (target {target}).")
        if not apply:
            print("Dry run: nothing changed. Re-run with --apply.")
            return
        done = 0
        for row in rows:
            dek = Crypto.unwrap_dek(row.dek_wrapped, row.dek_kek_id, row.id)
            wrapped, kek_id = Crypto.wrap_dek(dek, row.id)
            result = await session.execute(
                update(User)
                .where(User.id == row.id, User.dek_wrapped == row.dek_wrapped)
                .values(dek_wrapped=wrapped, dek_kek_id=kek_id)
            )
            await session.commit()
            done += result.rowcount
        Crypto.clear_dek_cache()
        print(f"Re-wrapped {done} data keys.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="write the changes (default is a dry run)")
    asyncio.run(rotate(parser.parse_args().apply))


if __name__ == "__main__":
    main()
