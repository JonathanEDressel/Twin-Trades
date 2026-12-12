"""Emails about changes to an account that its owner (or the site admins) should know of.

- An admin changed someone's email or password: the account's *previous* address is told,
  so a takeover through the admin tools can't happen silently.
- Someone's role changed: every active site admin is told.
- Two-factor authentication was turned on: the account is told, so an authenticator set
  up by someone else is noticed.

Emails carry user ids and field names only: never the new email, a password or a code.
Sending is best effort: a failure is logged and never undoes or fails the change itself.
Nothing is sent until SMTP is configured.
"""
import html

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.helper.Config import settings
from app.helper.Logger import logger
from app.models.UserModel import User, UserRole


async def _send(to: str, subject: str, body: str, event: str) -> None:
    if not settings.SMTP_HOST:
        logger.info("account_alert_skipped", alert=event, reason="smtp_not_configured")
        return
    try:
        from app.integrations.Mailer import send_email
        await send_email(to, subject, body)
    except Exception as exc:        # an alert must never break the request that caused it
        logger.warning("account_alert_failed", alert=event, error_type=type(exc).__name__)


async def account_changed_by_admin(previous_email: str, fields: set[str]) -> None:
    """Tell the account's previous address that an admin changed its email and/or password."""
    names = " and ".join(sorted("email address" if f == "email" else f for f in fields))
    body = (
        f"<p>A Twin Trades administrator changed the {html.escape(names)} on your account.</p>"
        "<p>If you didn't ask for this, reply to this email or contact support straight away.</p>"
    )
    await _send(previous_email, "Your Twin Trades account was changed", body, "admin_account_change")


async def role_changed(session: AsyncSession, user_id: int, old_role: str, new_role: str, actor_id: int) -> None:
    """Tell every active site admin that a user's role changed."""
    result = await session.execute(
        select(User.email).where(
            User.role == UserRole.ultimate_admin,
            User.is_active.is_(True),
            User.deleted_at.is_(None),
        )
    )
    body = (
        f"<p>User {int(user_id)}'s role changed from <strong>{html.escape(old_role)}</strong> "
        f"to <strong>{html.escape(new_role)}</strong> by user {int(actor_id)}.</p>"
        "<p>If this wasn't expected, check the admin changelog.</p>"
    )
    for to in result.scalars().all():
        await _send(to, "Twin Trades: a user's role changed", body, "role_change")


async def mfa_enabled(to: str) -> None:
    body = (
        "<p>Two-factor authentication was just turned on for your Twin Trades account.</p>"
        "<p>If you didn't do this, contact a site admin straight away so it can be reset.</p>"
    )
    await _send(to, "Two-factor authentication turned on", body, "mfa_enabled")
