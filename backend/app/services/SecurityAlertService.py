"""Spot failed-login spikes in login_audits and tell the admins.

Two rules over the last few minutes:
* many failed logins from one IP (credential stuffing, password spraying);
* many failed logins against one account (someone guessing one password).

Each hit is logged as `security_alert` and, when SMTP is configured, emailed to
every active admin. The same rule and key alert at most once an hour (kept in
app_settings so every worker agrees). Emails carry counts, a user id and a
partly masked IP only: never an email address or a full IP.
"""
import hashlib
import html
import ipaddress
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.helper.Config import settings
from app.helper.Logger import logger
from app.models.CongressModel import AppSetting
from app.models.UserModel import LoginAudit, User, UserRole

WINDOW = timedelta(minutes=5)
QUIET_FOR = timedelta(hours=1)


@dataclass
class Alert:
    rule: str          # failed_logins_ip | failed_logins_account
    key: str           # the IP or the user id
    count: int

    def describe(self) -> str:
        if self.rule == "failed_logins_ip":
            return f"{self.count} failed logins from IP {mask_ip(self.key)} in the last {_minutes()} minutes"
        return f"{self.count} failed logins against user #{self.key} in the last {_minutes()} minutes"


def _minutes() -> int:
    return int(WINDOW.total_seconds() // 60)


def mask_ip(value: str) -> str:
    """185.220.101.7 -> 185.220.x.x; IPv6 keeps its first four groups."""
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return "unknown"
    if ip.version == 4:
        a, b, _, _ = str(ip).split(".")
        return f"{a}.{b}.x.x"
    groups = ip.exploded.split(":")
    return ":".join(groups[:4]) + "::/64"


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


class SecurityAlertService:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def find(self, now: datetime) -> list[Alert]:
        since = now - WINDOW
        alerts: list[Alert] = []

        by_ip = await self.session.execute(
            select(LoginAudit.ip_address, func.count(LoginAudit.id))
            .where(LoginAudit.success.is_(False), LoginAudit.created_at >= since,
                   LoginAudit.ip_address.is_not(None))
            .group_by(LoginAudit.ip_address)
            .having(func.count(LoginAudit.id) >= settings.SECURITY_ALERT_IP_FAILURES)
        )
        alerts += [Alert("failed_logins_ip", ip, n) for ip, n in by_ip.all()]

        by_user = await self.session.execute(
            select(LoginAudit.user_id, func.count(LoginAudit.id))
            .where(LoginAudit.success.is_(False), LoginAudit.created_at >= since,
                   LoginAudit.user_id.is_not(None))
            .group_by(LoginAudit.user_id)
            .having(func.count(LoginAudit.id) >= settings.SECURITY_ALERT_ACCOUNT_FAILURES)
        )
        alerts += [Alert("failed_logins_account", str(uid), n) for uid, n in by_user.all()]
        return alerts

    async def _claim(self, alert: Alert, now: datetime) -> bool:
        """True if this rule/key hasn't alerted in the last hour (and mark it now)."""
        digest = hashlib.sha256(f"{alert.rule}:{alert.key}".encode()).hexdigest()[:40]
        key = f"secalert:{digest}"
        row = await self.session.get(AppSetting, key)
        if row is not None and row.value and now - _utc(datetime.fromisoformat(row.value)) < QUIET_FOR:
            return False
        if row is None:
            self.session.add(AppSetting(key=key, value=now.isoformat()))
        else:
            row.value = now.isoformat()
        await self.session.flush()
        return True

    async def _admin_emails(self) -> list[str]:
        result = await self.session.execute(
            select(User.email).where(
                User.role.in_([UserRole.admin, UserRole.ultimate_admin]),
                User.is_active.is_(True),
                User.deleted_at.is_(None),
            )
        )
        return list(result.scalars().all())

    async def run(self, now: datetime | None = None) -> list[Alert]:
        """Find spikes, keep the ones not alerted on recently, log and email them."""
        now = now or datetime.now(timezone.utc)
        fresh = [a for a in await self.find(now) if await self._claim(a, now)]
        await self.session.commit()
        if not fresh:
            return []

        for alert in fresh:
            logger.warning(
                "security_alert", rule=alert.rule, count=alert.count,
                ip=mask_ip(alert.key) if alert.rule == "failed_logins_ip" else None,
                target_user_id=int(alert.key) if alert.rule == "failed_logins_account" else None,
            )

        if not settings.SMTP_HOST:
            logger.warning("security_alert_email_skipped", reason="smtp_not_configured")
            return fresh

        from app.integrations.Mailer import send_email
        items = "".join(f"<li>{html.escape(a.describe())}</li>" for a in fresh)
        body = (
            "<p>Twin Trades noticed unusual sign-in activity:</p>"
            f"<ul>{items}</ul>"
            "<p>Check the server logs (<code>auth_failed_login</code>, <code>security_alert</code>) "
            "and block the address at the proxy if it continues.</p>"
        )
        for to in await self._admin_emails():
            await send_email(to, "Twin Trades security alert: failed sign-ins", body)
        return fresh
