"""Remove an account's authenticator app (two-factor) when its owner lost the phone
and recovery codes and no other site admin can reset it from the dashboard.

Run on the server, with database access:
    poetry run python -m scripts.reset_mfa --email admin@example.com           (dry run)
    poetry run python -m scripts.reset_mfa --email admin@example.com --apply

It also ends every session of the account, and records a change-log entry with no
actor (a server-side action). The owner signs in with their password and sets 2FA
up again before using admin tools. Check who is asking before running it: this is
the only way around the second factor.
"""
import argparse
import asyncio

from pydantic import EmailStr, TypeAdapter
from sqlalchemy import select

from app.controllers.AuthDbContext import AuthDbContext
from app.controllers.UserDbContext import UserDbContext
from app.helper.Database import SessionFactory
from app.models.UserModel import User
from app.services.ChangeLogService import ChangeLogService
from app.services.MfaService import MfaService


async def main(email: str, apply: bool) -> None:
    email = TypeAdapter(EmailStr).validate_python(email).lower()
    async with SessionFactory() as session:
        user = (await session.execute(
            select(User).where(User.email == email, User.deleted_at.is_(None))
        )).scalar_one_or_none()
        if user is None:
            print("No active account with that email. Nothing done.")
            return
        if user.totp_enabled_at is None and user.totp_pending_enc is None:
            print(f"Account id={user.id} has no authenticator set up. Nothing to do.")
            return
        if not apply:
            print(f"Would reset two-factor for account id={user.id} ({user.role.value}) and end its sessions.")
            print("Dry run: nothing changed. Re-run with --apply.")
            return
        await MfaService(session).reset(user.id)
        await UserDbContext(session).bump_token_version(user.id)
        await AuthDbContext(session).revoke_all_refresh_tokens(user.id)
        await ChangeLogService(session).record(actor_id=None, entity_type="user", entity_id=user.id,
                                               action="update", detail="reset_mfa=True (server script)")
        await session.commit()
        print(f"Two-factor reset for account id={user.id}. Every session was ended.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Reset an account's two-factor authentication.")
    parser.add_argument("--email", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    asyncio.run(main(args.email, args.apply))
