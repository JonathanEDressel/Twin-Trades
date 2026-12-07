"""
Create the first site admin (ultimate_admin) account.

Run with:  poetry run python seed_admin.py --email you@example.com [--username admin]

A random password is generated and printed once. It works for one sign-in
only: the account must choose a new password before it can do anything else.
Nothing happens if a site admin already exists.
"""
import argparse
import asyncio
import secrets
import string

from pydantic import TypeAdapter, EmailStr
from sqlalchemy import select

from app.helper.Database import SessionFactory
from app.helper.Security import Security
from app.models.UserModel import User, UserRole
from app.schemas.Auth import validate_password_strength


def _random_password(length: int = 20) -> str:
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
    while True:
        candidate = "".join(secrets.choice(alphabet) for _ in range(length))
        try:
            return validate_password_strength(candidate)
        except ValueError:
            continue


async def main(email: str, username: str) -> None:
    email = TypeAdapter(EmailStr).validate_python(email).lower()
    async with SessionFactory() as session:
        existing_admin = (await session.execute(
            select(User.id).where(User.role == UserRole.ultimate_admin, User.deleted_at.is_(None))
        )).first()
        if existing_admin:
            print(f"A site admin already exists (id={existing_admin.id}). Nothing to do.")
            return
        taken = (await session.execute(
            select(User.id).where((User.email == email) | (User.username == username))
        )).first()
        if taken:
            print("That email or username is already used by another account. Nothing done.")
            return

        password = _random_password()
        user = User(
            email=email,
            username=username,
            password_hash=Security.hash_password(password),
            role=UserRole.ultimate_admin,
            display_name="Admin",
            is_active=True,
            subscription_exempt=True,
            must_change_password=True,
        )
        session.add(user)
        await session.commit()
        print(f"Created site admin (id={user.id}) {email}")
        print(f"One-time password: {password}")
        print("Sign in with it now; you'll be asked to choose a new password.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Create the first site admin account.")
    parser.add_argument("--email", required=True)
    parser.add_argument("--username", default="admin")
    args = parser.parse_args()
    asyncio.run(main(args.email, args.username))
