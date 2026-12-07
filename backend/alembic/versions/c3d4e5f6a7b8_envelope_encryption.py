"""Envelope encryption: per-user data keys, sealed secrets, masked account numbers

Adds users.dek_wrapped / users.dek_kek_id and re-encrypts every stored secret
(SnapTrade user secret, brokerage access/refresh tokens, phone number) with
the owner's data key and associated data. Account numbers are cut down to
their last 4 characters.

Revision ID: c3d4e5f6a7b8
Revises: b7c8d9e0f1a2
"""
from alembic import op
import sqlalchemy as sa

revision = "c3d4e5f6a7b8"
down_revision = "b7c8d9e0f1a2"
branch_labels = None
depends_on = None


def _users_with_secrets(conn):
    return conn.execute(sa.text(
        "SELECT id, snaptrade_user_secret_enc, phone_number, dek_wrapped, dek_kek_id FROM users "
        "WHERE snaptrade_user_secret_enc IS NOT NULL OR phone_number IS NOT NULL "
        "OR id IN (SELECT user_id FROM brokerage_connections "
        "          WHERE access_token_enc IS NOT NULL OR refresh_token_enc IS NOT NULL)"
    )).fetchall()


def upgrade() -> None:
    from app.helper import Crypto
    from app.helper.Security import Security

    op.add_column("users", sa.Column("dek_wrapped", sa.Text(), nullable=True))
    op.add_column("users", sa.Column("dek_kek_id", sa.String(length=255), nullable=True))
    op.alter_column("users", "phone_number", existing_type=sa.String(length=30), type_=sa.Text(), existing_nullable=True)

    conn = op.get_bind()

    def to_sealed(dek, value, table, column, user_id, plaintext_legacy=False):
        if value is None or Crypto.is_sealed(value):
            return value
        plaintext = value if plaintext_legacy else Crypto.legacy_decrypt(value)
        return Crypto.seal(dek, plaintext, table, column, user_id)

    for row in _users_with_secrets(conn):
        if row.dek_wrapped:
            dek = Crypto.unwrap_dek(row.dek_wrapped, row.dek_kek_id, row.id)
        else:
            dek = Crypto.new_dek()
            wrapped, kek_id = Crypto.wrap_dek(dek, row.id)
            conn.execute(
                sa.text("UPDATE users SET dek_wrapped = :w, dek_kek_id = :k WHERE id = :id"),
                {"w": wrapped, "k": kek_id, "id": row.id},
            )
        conn.execute(
            sa.text("UPDATE users SET snaptrade_user_secret_enc = :s, phone_number = :p WHERE id = :id"),
            {
                "s": to_sealed(dek, row.snaptrade_user_secret_enc, "users", "snaptrade_user_secret", row.id),
                "p": to_sealed(dek, row.phone_number, "users", "phone_number", row.id, plaintext_legacy=True),
                "id": row.id,
            },
        )
        for c in conn.execute(
            sa.text("SELECT id, access_token_enc, refresh_token_enc FROM brokerage_connections WHERE user_id = :u"),
            {"u": row.id},
        ).fetchall():
            conn.execute(
                sa.text("UPDATE brokerage_connections SET access_token_enc = :a, refresh_token_enc = :r WHERE id = :id"),
                {
                    "a": to_sealed(dek, c.access_token_enc, "brokerage_connections", "access_token", row.id),
                    "r": to_sealed(dek, c.refresh_token_enc, "brokerage_connections", "refresh_token", row.id),
                    "id": c.id,
                },
            )

    for c in conn.execute(sa.text(
        "SELECT id, account_number_masked FROM brokerage_connections WHERE account_number_masked IS NOT NULL"
    )).fetchall():
        conn.execute(
            sa.text("UPDATE brokerage_connections SET account_number_masked = :m WHERE id = :id"),
            {"m": Security.mask_account_number(c.account_number_masked), "id": c.id},
        )


def downgrade() -> None:
    from app.helper import Crypto

    conn = op.get_bind()

    def to_legacy(dek, value, table, column, user_id, plaintext_legacy=False):
        if value is None or not Crypto.is_sealed(value):
            return value
        plaintext = Crypto.unseal(dek, value, table, column, user_id)
        return plaintext if plaintext_legacy else Crypto.legacy_encrypt(plaintext)

    for row in _users_with_secrets(conn):
        if not row.dek_wrapped:
            continue
        dek = Crypto.unwrap_dek(row.dek_wrapped, row.dek_kek_id, row.id)
        conn.execute(
            sa.text("UPDATE users SET snaptrade_user_secret_enc = :s, phone_number = :p WHERE id = :id"),
            {
                "s": to_legacy(dek, row.snaptrade_user_secret_enc, "users", "snaptrade_user_secret", row.id),
                "p": to_legacy(dek, row.phone_number, "users", "phone_number", row.id, plaintext_legacy=True),
                "id": row.id,
            },
        )
        for c in conn.execute(
            sa.text("SELECT id, access_token_enc, refresh_token_enc FROM brokerage_connections WHERE user_id = :u"),
            {"u": row.id},
        ).fetchall():
            conn.execute(
                sa.text("UPDATE brokerage_connections SET access_token_enc = :a, refresh_token_enc = :r WHERE id = :id"),
                {
                    "a": to_legacy(dek, c.access_token_enc, "brokerage_connections", "access_token", row.id),
                    "r": to_legacy(dek, c.refresh_token_enc, "brokerage_connections", "refresh_token", row.id),
                    "id": c.id,
                },
            )

    op.alter_column("users", "phone_number", existing_type=sa.Text(), type_=sa.String(length=30), existing_nullable=True)
    op.drop_column("users", "dek_kek_id")
    op.drop_column("users", "dek_wrapped")
