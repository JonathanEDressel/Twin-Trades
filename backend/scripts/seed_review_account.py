"""
The account app-store reviewers sign in with (Google Play's App access, App Review).

Run with:  poetry run python -m scripts.seed_review_account --email review@yourdomain.com
           [--username playreview] [--reset-password] [--remove]

Safe in production. The account is a normal user that:
- has simulated trading on (the simulated broker: no real money), live trading off;
- is subscription-exempt, so the reviewer can follow portfolios without paying;
- keeps its password (no forced change), so the reviewer can sign in more than once.

A random password is printed once: paste it into the store's reviewer notes.
--reset-password prints a new one (signs out every session); --remove deletes the
account. Both refuse an account this script didn't make (anything but a plain user
with simulated trading and the exemption).
"""
import argparse
import asyncio
import secrets
import string
from datetime import datetime, timezone

from pydantic import EmailStr, TypeAdapter
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.helper.Security import Security
from app.models.UserModel import RefreshToken, User, UserRole
from app.schemas.Auth import validate_password_strength

USERNAME_DEFAULT = "appreview"


def _random_password(length: int = 20) -> str:
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
    while True:
        candidate = "".join(secrets.choice(alphabet) for _ in range(length))
        try:
            return validate_password_strength(candidate)
        except ValueError:
            continue


def _is_review_account(user: User) -> bool:
    return user.role == UserRole.user and user.sim_trading_enabled and user.subscription_exempt


async def _find(session: AsyncSession, email: str) -> User | None:
    return (await session.execute(
        select(User).where(User.email == email, User.deleted_at.is_(None))
    )).scalar_one_or_none()


async def _sign_out(session: AsyncSession, user: User) -> None:
    user.token_version = (user.token_version or 0) + 1
    await session.execute(update(RefreshToken).where(
        RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None)
    ).values(revoked_at=datetime.now(timezone.utc)))


async def create(session: AsyncSession, email: str, username: str) -> tuple[User, str]:
    email = TypeAdapter(EmailStr).validate_python(email).lower()
    taken = (await session.execute(
        select(User.id).where((User.email == email) | (User.username == username))
    )).first()
    if taken:
        raise ValueError("That email or username is already used. Use --reset-password for the review account.")
    password = _random_password()
    user = User(
        email=email,
        username=username,
        password_hash=Security.hash_password(password),
        role=UserRole.user,
        display_name="App Review",
        is_active=True,
        subscription_exempt=True,
        sim_trading_enabled=True,
        live_trading_enabled=False,
        must_change_password=False,
    )
    session.add(user)
    await session.commit()
    return user, password


async def reset_password(session: AsyncSession, email: str) -> tuple[User, str]:
    user = await _find(session, email.lower())
    if user is None or not _is_review_account(user):
        raise ValueError("No review account with that email.")
    password = _random_password()
    user.password_hash = Security.hash_password(password)
    await _sign_out(session, user)
    await session.commit()
    return user, password


async def remove(session: AsyncSession, email: str) -> User:
    user = await _find(session, email.lower())
    if user is None or not _is_review_account(user):
        raise ValueError("No review account with that email.")
    user.deleted_at = datetime.now(timezone.utc)
    user.is_active = False
    await _sign_out(session, user)
    await session.commit()
    return user


async def main(args) -> int:
    from app.helper.Database import SessionFactory
    async with SessionFactory() as session:
        try:
            if args.remove:
                user = await remove(session, args.email)
                print(f"Deleted review account id={user.id}.")
                return 0
            if args.reset_password:
                user, password = await reset_password(session, args.email)
            else:
                user, password = await create(session, args.email, args.username)
        except ValueError as exc:
            print(exc)
            return 1
    print(f"Review account id={user.id} {user.email} (username {user.username})")
    print(f"Password: {password}")
    print("Simulated trading on, live trading off, no subscription needed.")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Create the app-store reviewer account.")
    parser.add_argument("--email", required=True)
    parser.add_argument("--username", default=USERNAME_DEFAULT)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--reset-password", action="store_true")
    group.add_argument("--remove", action="store_true")
    raise SystemExit(asyncio.run(main(parser.parse_args())))
