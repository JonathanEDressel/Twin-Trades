-- ============================================================
-- Twin Trades — Full Database Schema
-- PostgreSQL-compatible DDL
-- ============================================================

-- ------------------------------------
-- CORE USER TABLE
-- ------------------------------------

CREATE TABLE users (
    id                     SERIAL PRIMARY KEY,
    email                  VARCHAR(255) NOT NULL UNIQUE,
    username               VARCHAR(100) NOT NULL UNIQUE,
    password_hash          VARCHAR(255) NOT NULL,
    role                   VARCHAR(20)  NOT NULL DEFAULT 'user',         -- 'ultimate_admin' | 'admin' | 'user'
    display_name           VARCHAR(100),
    avatar_url             VARCHAR(500),
    is_active              BOOLEAN      NOT NULL DEFAULT TRUE,
    must_change_password   BOOLEAN      NOT NULL DEFAULT FALSE,
    subscription_exempt    BOOLEAN      NOT NULL DEFAULT FALSE,
    rebalance_confirmation VARCHAR(10)  NOT NULL DEFAULT 'push',         -- 'push' | 'email' | 'sms'
    apns_device_token      VARCHAR(255),
    phone_number           VARCHAR(30),
    created_at             TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at             TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    deleted_at             TIMESTAMPTZ
);

CREATE INDEX idx_users_email    ON users (email);
CREATE INDEX idx_users_username ON users (username);

-- ------------------------------------
-- AUTH TABLES
-- ------------------------------------

CREATE TABLE otp_tokens (
    id         SERIAL PRIMARY KEY,
    user_id    INTEGER     NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    otp_hash   VARCHAR(255) NOT NULL,
    purpose    VARCHAR(50)  NOT NULL,   -- 'login_2fa' | 'password_reset'
    expires_at TIMESTAMPTZ NOT NULL,
    used_at    TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE refresh_tokens (
    id         SERIAL PRIMARY KEY,
    user_id    INTEGER     NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    token_hash VARCHAR(64) NOT NULL UNIQUE,
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE login_audits (
    id         SERIAL PRIMARY KEY,
    user_id    INTEGER REFERENCES users (id) ON DELETE SET NULL,
    ip_address VARCHAR(45),
    user_agent TEXT,
    success    BOOLEAN     NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ------------------------------------
-- SUBSCRIPTIONS
-- ------------------------------------

CREATE TABLE subscriptions (
    id                           SERIAL PRIMARY KEY,
    user_id                      INTEGER             NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    plan                         VARCHAR(20)  NOT NULL,   -- 'monthly' | 'annual' | 'lifetime'
    status                       VARCHAR(20)  NOT NULL DEFAULT 'active',  -- 'active' | 'expired' | 'cancelled' | 'grace_period'
    apple_transaction_id         VARCHAR(255)        NOT NULL UNIQUE,
    apple_original_transaction_id VARCHAR(255),
    amount_paid                  NUMERIC(18, 2)      NOT NULL,
    currency                     VARCHAR(3)          NOT NULL DEFAULT 'USD',
    expires_at                   TIMESTAMPTZ,        -- NULL for lifetime plans
    cancelled_at                 TIMESTAMPTZ,
    created_at                   TIMESTAMPTZ         NOT NULL DEFAULT NOW(),
    updated_at                   TIMESTAMPTZ         NOT NULL DEFAULT NOW()
);

CREATE TABLE subscription_billing_events (
    id                   SERIAL PRIMARY KEY,
    user_id              INTEGER             NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    subscription_id      INTEGER             REFERENCES subscriptions (id) ON DELETE SET NULL,
    event_type           VARCHAR(30)  NOT NULL,   -- 'payment_success' | 'payment_failed' | 'renewal' | 'refund' | 'cancellation'
    amount               NUMERIC(18, 2)      NOT NULL,
    currency             VARCHAR(3)          NOT NULL DEFAULT 'USD',
    apple_transaction_id VARCHAR(255),
    occurred_at          TIMESTAMPTZ         NOT NULL DEFAULT NOW()
);

-- ------------------------------------
-- BROKERAGE CONNECTIONS
-- ------------------------------------

CREATE TABLE brokerage_connections (
    id                SERIAL PRIMARY KEY,
    user_id           INTEGER     NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    brokerage_slug    VARCHAR(50) NOT NULL,   -- 'alpaca' | 'schwab' | 'webull'
    access_token_enc  TEXT        NOT NULL,   -- AES-256-GCM encrypted
    refresh_token_enc TEXT,                   -- AES-256-GCM encrypted
    token_expires_at  TIMESTAMPTZ,
    account_id        VARCHAR(255),
    is_active         BOOLEAN     NOT NULL DEFAULT TRUE,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ------------------------------------
-- PORTFOLIOS
-- ------------------------------------

CREATE TABLE portfolios (
    id               SERIAL PRIMARY KEY,
    name             VARCHAR(200)   NOT NULL,
    description      TEXT,
    icon_url         VARCHAR(500),
    is_active        BOOLEAN        NOT NULL DEFAULT TRUE,
    total_return_pct NUMERIC(18, 2),
    return_1w        NUMERIC(18, 2),
    return_1m        NUMERIC(18, 2),
    return_3m        NUMERIC(18, 2),
    return_6m        NUMERIC(18, 2),
    return_1y        NUMERIC(18, 2),
    return_3y        NUMERIC(18, 2),
    created_by_id    INTEGER REFERENCES users (id) ON DELETE SET NULL,
    created_at       TIMESTAMPTZ    NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ    NOT NULL DEFAULT NOW()
);

CREATE TABLE portfolio_holdings (
    id           SERIAL PRIMARY KEY,
    portfolio_id INTEGER        NOT NULL REFERENCES portfolios (id) ON DELETE CASCADE,
    ticker       VARCHAR(10)    NOT NULL,
    target_pct   NUMERIC(18, 2) NOT NULL,   -- all rows per portfolio must sum to 100
    created_at   TIMESTAMPTZ    NOT NULL DEFAULT NOW()
);

CREATE TABLE user_portfolios (
    id           SERIAL PRIMARY KEY,
    user_id      INTEGER     NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    portfolio_id INTEGER     NOT NULL REFERENCES portfolios (id) ON DELETE CASCADE,
    joined_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    left_at      TIMESTAMPTZ           -- NULL means currently active member
);

CREATE TABLE portfolio_snapshots (
    id            SERIAL PRIMARY KEY,
    portfolio_id  INTEGER        NOT NULL REFERENCES portfolios (id) ON DELETE CASCADE,
    snapshot_date TIMESTAMPTZ    NOT NULL DEFAULT NOW(),
    total_value   NUMERIC(18, 2) NOT NULL
);

CREATE TABLE portfolio_holding_history (
    id             SERIAL PRIMARY KEY,
    portfolio_id   INTEGER        NOT NULL REFERENCES portfolios (id) ON DELETE CASCADE,
    ticker         VARCHAR(10)    NOT NULL,
    change_type    VARCHAR(20)    NOT NULL,   -- 'added' | 'removed' | 'changed'
    target_pct     NUMERIC(18, 2) NOT NULL,   -- new allocation
    old_target_pct NUMERIC(18, 2),            -- previous allocation (for 'changed')
    changed_at     TIMESTAMPTZ    NOT NULL DEFAULT NOW(),
    changed_by_id  INTEGER REFERENCES users (id) ON DELETE SET NULL
);

-- ------------------------------------
-- REBALANCE EVENTS & TRADES
-- ------------------------------------

CREATE TABLE rebalance_events (
    id              SERIAL PRIMARY KEY,
    portfolio_id    INTEGER                NOT NULL REFERENCES portfolios (id) ON DELETE CASCADE,
    triggered_by_id INTEGER                REFERENCES users (id) ON DELETE SET NULL,
    status          VARCHAR(30)  NOT NULL DEFAULT 'pending_confirmation',  -- 'pending_confirmation' | 'confirmed' | 'rejected' | 'expired' | 'executing' | 'completed' | 'failed'
    deep_link       VARCHAR(500),   -- twintrades://rebalance/{event_id}
    expires_at      TIMESTAMPTZ            NOT NULL,
    confirmed_at    TIMESTAMPTZ,
    created_at      TIMESTAMPTZ            NOT NULL DEFAULT NOW()
);

CREATE TABLE rebalance_event_holdings (
    id         SERIAL PRIMARY KEY,
    event_id   INTEGER        NOT NULL REFERENCES rebalance_events (id) ON DELETE CASCADE,
    ticker     VARCHAR(10)    NOT NULL,
    target_pct NUMERIC(18, 2) NOT NULL
);

CREATE TABLE trades (
    id                    SERIAL PRIMARY KEY,
    user_id               INTEGER       NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    rebalance_event_id    INTEGER       REFERENCES rebalance_events (id) ON DELETE SET NULL,
    brokerage_connection_id INTEGER     REFERENCES brokerage_connections (id) ON DELETE SET NULL,
    ticker                VARCHAR(10)   NOT NULL,
    action                VARCHAR(10)   NOT NULL,   -- 'buy' | 'sell'
    quantity              NUMERIC(18, 2) NOT NULL,
    price                 NUMERIC(18, 2),
    status                VARCHAR(20)   NOT NULL DEFAULT 'pending',  -- 'pending' | 'filled' | 'cancelled' | 'failed'
    broker_order_id       VARCHAR(255),
    error_message         TEXT,
    executed_at           TIMESTAMPTZ,
    created_at            TIMESTAMPTZ   NOT NULL DEFAULT NOW()
);

-- ------------------------------------
-- ADMIN / AUDIT
-- ------------------------------------

CREATE TABLE change_log (
    id          SERIAL PRIMARY KEY,
    actor_id    INTEGER REFERENCES users (id) ON DELETE SET NULL,
    entity_type VARCHAR(50)  NOT NULL,
    entity_id   INTEGER,
    action      VARCHAR(50)  NOT NULL,
    detail      TEXT,
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE TABLE error_logs (
    id          SERIAL PRIMARY KEY,
    path        VARCHAR(500),
    method      VARCHAR(10),
    status_code INTEGER,
    message     TEXT         NOT NULL,
    traceback   TEXT,
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

-- ============================================================
-- RELATIONSHIP SUMMARY (for ER diagram tools)
-- ============================================================
--
--  users (1) ──────────────── (M) otp_tokens
--  users (1) ──────────────── (M) refresh_tokens
--  users (1) ──────────────── (M) login_audits
--  users (1) ──────────────── (1) subscriptions
--  users (1) ──────────────── (M) subscription_billing_events
--  users (1) ──────────────── (M) brokerage_connections
--  users (1) ──────────────── (M) user_portfolios ─── (M→1) portfolios
--  users (1) ──────────────── (M) trades
--  users (1) ──────────────── (M) portfolios          (created_by_id)
--  users (1) ──────────────── (M) portfolio_holding_history (changed_by_id)
--  users (1) ──────────────── (M) rebalance_events    (triggered_by_id)
--  users (1) ──────────────── (M) change_log          (actor_id)
--
--  portfolios (1) ─────────── (M) portfolio_holdings
--  portfolios (1) ─────────── (M) portfolio_snapshots
--  portfolios (1) ─────────── (M) portfolio_holding_history
--  portfolios (1) ─────────── (M) rebalance_events
--
--  rebalance_events (1) ────── (M) rebalance_event_holdings
--  rebalance_events (1) ────── (M) trades
--
--  subscriptions (1) ──────── (M) subscription_billing_events
--
--  brokerage_connections (1) ─ (M) trades
--
-- ============================================================
