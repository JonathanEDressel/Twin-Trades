"""
Run with:  poetry run python seed_admin.py

Creates a default ultimate_admin account if one doesn't already exist.
  Email:    admin@twintrades.com
  Password: admin1234
"""
import asyncio
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy import select
from app.helper.Config import settings
from app.helper.Security import Security
from app.models.UserModel import User, UserRole

from app.helper.Database import DATABASE_URL

EMAIL = "admin@twintrades.com"
USERNAME = "admin"
PASSWORD = "admin1234"


async def main():
    engine = create_async_engine(DATABASE_URL, echo=False)
    Session = async_sessionmaker(engine, expire_on_commit=False)

    async with Session() as session:
        existing = (
            await session.execute(select(User).where(User.email == EMAIL))
        ).scalar_one_or_none()

        if existing:
            print(f"Admin already exists (id={existing.id}). Nothing to do.")
        else:
            user = User(
                email=EMAIL,
                username=USERNAME,
                password_hash=Security.hash_password(PASSWORD),
                role=UserRole.ultimate_admin,
                display_name="Admin",
                is_active=True,
                subscription_exempt=True,
            )
            session.add(user)
            await session.commit()
            print(f"Created admin user (id={user.id})")
            print(f"  Email:    {EMAIL}")
            print(f"  Password: {PASSWORD}")

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
