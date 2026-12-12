# Twin Trades — Agent Reference

> This file is the authoritative reference for AI agents implementing features in this codebase.
> Read it before generating or modifying any code.

---

## Table of Contents

1. [App Overview](#app-overview)
2. [Tech Stack](#tech-stack)
3. [Roles & Permissions](#roles--permissions)
4. [Subscription System](#subscription-system)
5. [Pages & Screens](#pages--screens)
6. [Data Model & Relationships](#data-model--relationships)
7. [Core Features](#core-features)
8. [Background Jobs](#background-jobs)
9. [Authentication & Security](#authentication--security)
10. [API Route Map](#api-route-map)
11. [Rate Limiting](#rate-limiting)
12. [Brokerage Integrations](#brokerage-integrations)

---

## App Overview

Twin Trades is an iOS and Android mobile app (React Native / Expo) backed by a FastAPI (Python) server, plus a separate admin web dashboard (`admin/`, Vite + React) for staff. The mobile app has no admin screens. Users subscribe, follow curated investment portfolios managed by admins, and the platform automatically rebalances and executes trades through connected brokerage accounts on their behalf. The core value proposition is: _follow a portfolio → connect your brokerage → trades happen automatically_.

---

## Tech Stack

| Layer | Technology |
|---|---|
| Mobile | React Native (Expo Router), TypeScript |
| Admin dashboard | `admin/`: Vite, React 19, TypeScript, TanStack Query, React Router, Tailwind with shadcn/ui-style components; static site on S3 + CloudFront |
| State / Data | TanStack Query (`@tanstack/react-query`) |
| Auth storage | `expo-secure-store` via a keychain service |
| Backend | FastAPI (Python 3.12), async SQLAlchemy |
| Database | MySQL 8 (`asyncmy`; Alembic migrations; tests use in-memory SQLite) |
| Scheduler | APScheduler |
| Subscriptions | Apple In-App Purchase (StoreKit 2) and Google Play Billing (Billing Library 9, through `expo-iap`) |
| Push notifications | Apple APNS |
| Brokerages | Robinhood and Fidelity through direct, user-present connectors (`robin_stocks`, `fidelity-trader-api`); OAuth adapters kept for Alpaca, Schwab, Webull (adapter pattern) |
| Token encryption | AES-256-GCM (brokerage tokens stored encrypted) |

---

## Roles & Permissions

There are three roles, stored in `users.role` (enum `UserRole`).

### `user` — Standard subscriber
- Can browse the Marketplace (requires active subscription)
- Can join / leave portfolios (requires active subscription)
- Can view their own portfolio holdings and return stats
- Can view their own trade history
- Can confirm or reject pending rebalance events
- Can connect / disconnect brokerage accounts
- Can update their profile (display name, avatar, notification preference, phone)
- Can purchase or restore a subscription

### `admin`
Inherits all `user` permissions, plus:
- Access to the Admin section of the app
- Can view, create, edit, toggle visibility (public/private), and delete portfolios (only ones nobody has ever followed: otherwise `409`, make it private instead, so followers' copies and history are kept)
- Can view all users (paginated), edit user fields (`is_active`, `subscription_exempt`, `sim_trading_enabled`, a regular user's email and password)
- Can remove a user from a portfolio
- Can view the admin changelog (audit log)
- Can view server error logs
- Can view revenue statistics (MRR, total revenue, active subscriptions)
- **Cannot** change anyone's role (only `ultimate_admin` can), so one admin can't take over a regular account and promote it
- **Cannot** edit or delete an `ultimate_admin` account
- **Cannot** change another admin's email, password or active status (only `ultimate_admin` can)
- Nobody can change their own password, role or active status through `/admin/users/{id}`
- A password set by an admin forces `must_change_password`, and so does promoting a user to an admin role or resetting their 2FA (whoever holds the old password can't enrol an authenticator first); changing a user's email, password, role or active status signs them out everywhere (`token_version` bump plus refresh-token revocation)
- Change-log `detail` records which fields changed (and role/flag values), never emails or passwords
- Alert emails (`services/AccountAlertService.py`, best effort, only with SMTP): an admin changing someone's email or password tells the *previous* address; any role change tells every active site admin; turning 2FA on tells the account
- `GET /admin/users/{id}` shows a deleted account to site admins only (404 for admins)
- Every `/admin*` route needs an admin role **and** a two-factor-verified session (`require_admin`): an authenticator app (TOTP) set up on the account and proven in this session within the last 12 hours. Without it: `403 MFA_ENROLL_REQUIRED` / `MFA_REQUIRED`.
- Sensitive admin actions also need a fresh authenticator code (step-up, `X-Step-Up-Token`, single use): user edit, delete, export, erase and 2FA reset; portfolio delete, holdings replace, remove a user from a portfolio; draft publish; subscription cancel. Anything else asks for nothing more than the 2FA session. The mobile app's own actions never ask for step-up; deleting your own account asks for the current password instead.

### `ultimate_admin` — Site Admin
Inherits all `admin` permissions, plus:
- Can permanently delete user accounts (soft-delete with `deleted_at` timestamp)
- Can list deleted accounts, export any user's data and erase a deleted account's personal data (privacy requests)
- Can promote any user to any role including `ultimate_admin`
- Can edit `ultimate_admin` accounts
- The last remaining active `ultimate_admin` account **cannot** be deleted, demoted or deactivated (guard in `AdminService._count_other_site_admins`, which locks the rows)
- Can reset another account's two-factor setup (`PATCH /admin/users/{id} {reset_mfa: true}`, step-up; ends its sessions). With no other site admin, `python -m scripts.reset_mfa --email ... --apply` on a server does it.

### `subscription_exempt` flag
A boolean on `User`. When `true`, the user bypasses all subscription checks and is treated as if they have an active `lifetime` plan. The `/subscriptions/status` endpoint returns a synthetic `lifetime` subscription record for exempt users. Typically granted to admins.

### Role enforcement
- Backend: `require_role(*roles)` (see `middleware/RoleMiddleware.py`) raises `403` if the role is not allowed; every `/admin*` route uses `require_admin(*roles, step_up=False)` instead, which adds the 2FA session check and, with `step_up=True`, consumes an `X-Step-Up-Token`. The server is the only gate: `tests/integration/test_admin_route_sweep.py` walks every `/admin` route (401 without a token, 403 for the `user` role, 403 for admins on site-admin actions).
- Admin dashboard: only admin roles get past sign-in (anyone else is signed out at once). It hides what the server would refuse (site-admin actions, editing a site admin, your own role/password/active), but hiding is not security.
- Mobile: no admin screens, routes or services at all.

---

## Subscription System

### Plan and prices

One plan, "Twin Trades", with unlimited portfolios, paid one of three ways (`app/helper/Plans.py`):

| Product | Price | Kind |
|---|---|---|
| `com.twintrades.app.monthly` | $8.99 / month | auto-renewing subscription |
| `com.twintrades.app.annual` | $89.99 / year | auto-renewing subscription (same group) |
| `com.twintrades.app.lifetime` | $270 once | non-consumable purchase |

`expires_at` is set for monthly and annual and `null` for lifetime. Prices in `Plans.py` are for records and revenue figures only; the stores charge what App Store Connect and Play Console say, so keep them in step. `GET /subscriptions/plans` lists all three (the app's `PlanPicker`).

Google Play uses **the same product ids**: two subscriptions (`…monthly` with base plan `monthly`, `…annual` with base plan `annual`) and the one-time product `…lifetime` (acknowledged, never consumed). So `Plans.py`, `EntitlementService` and `find_active_for_user` are store-agnostic; `subscriptions.store` (`apple` | `google`) says where a row came from. Store setup: `docs/GOOGLE_PLAY.md`.

### Statuses

| Status | Meaning |
|---|---|
| `active` | Full access to subscription-gated features |
| `grace_period` | Apple's billing retry window; access maintained temporarily |
| `expired` | Subscription lapsed; subscription-gated features blocked |
| `cancelled` | User cancelled; access until `expires_at` then becomes `expired` |

### Flow
1. User taps a subscription product on the Settings screen (iOS only, StoreKit).
2. App calls `POST /subscriptions/verify-apple` with `{ transaction_id, product_id }`.
3. Backend verifies the transaction with the App Store Server API via `StorekitClient`, takes the tier from the **signed** `productId` (the app's `product_id` is ignored) and upserts the `subscriptions` row for that original transaction (renewals and plan changes update the same row; only a transaction not seen before is billed).
4. App Store Server Notifications V2 arrive at `POST /webhooks/apple`. `StorekitService.verify_notification` checks the JWS against Apple's root certificates (fails closed), then the transaction and renewal info inside it. Each notification is applied once (`apple_notifications.notification_uuid`) and never over a newer one (`apple_last_signed_at`). Renewals, upgrades (immediate), downgrades (at the next renewal, shown as `renews_to_product_id`), auto-renew off (`cancelled`, access until `expires_at`), billing grace, expiry and refunds are handled.
5. The `SubscriptionSync` job runs **daily at midnight UTC** and asks Apple about every subscription expiring within a day, in case a notification was missed.

### Google Play flow
1. The app (`services/iap.ts`, expo-iap) gets `GET /subscriptions/account-token` (a random per-user id in `users.store_account_token`, made on first use, never derived from a secret) and buys with it as `obfuscatedAccountId` (Apple: the same bytes as `appAccountToken`).
2. `POST /subscriptions/verify-google { purchase_token, product_id }`: `SubscriptionService.verify_google_purchase` asks the Play Developer API (`integrations/GooglePlayClient.py`, `services/GooglePlayService.py`: `subscriptionsv2.get`, or `products.get` for lifetime). The product must match; a pending payment is `409 PAYMENT_PENDING`; a purchase whose account id belongs to another user is refused (a missing id is a first claim, on both stores). One purchase token is one row (`google_token_hash` unique); an upgrade/resubscribe (`linkedPurchaseToken`) moves the row to the new token. Each Google order is billed once (`google_order_id`); license-tester purchases are recorded at $0.
3. After the commit the purchase is **acknowledged** (`acknowledge_pending`); Google refunds what isn't acknowledged within 3 days. A failed acknowledge is retried by `SubscriptionSync`.
4. `POST /webhooks/google`: Pub/Sub push, OIDC token verified (`GOOGLE_PUBSUB_AUDIENCE` + `GOOGLE_PUBSUB_SERVICE_ACCOUNT`; fails closed). The message only names the purchase: Google is asked again **before** the `google_notifications` replay row is written, so a Google outage is a 503 with nothing stored and the redelivery is applied. Unknown tokens are recorded from their account id (app killed after paying, pending payment completed). States: active, canceled → `cancelled`, grace → `grace_period`, on hold / paused / expired → `expired`; revoked or voided adds a refund event.
5. Monthly and annual are separate Google subscriptions, so switching passes the current purchase token with a replacement mode (`services/iap.ts`, `googleReplacement`): upgrades `with-time-proration` (at once), downgrades `deferred` (at renewal; Google reports the old product with `deferredItemReplacement`, which `verify-google` accepts and shows as `renews_to_product_id`). A lifetime purchase (either store) cancels the user's renewing Google subscriptions after the commit (`finish_pending`; a failure is retried by `SubscriptionSync`). Deleting an account (self or admin) first cancels its renewing Google subscriptions; if Google can't be asked, it's `503` and nothing is deleted. App Store subscriptions can't be cancelled by the server.
6. The app records unfinished purchases on every launch and sign-in (`startStore` in `app/_layout.tsx`). `POST /subscriptions/cancel` (and admin cancel) of a Google subscription cancels it at Google; Apple has no server cancel, so the app sends the user to Apple's settings. A plan bought in one store is managed only there (the other platform shows where).

### Portfolio slots (dormant)
Every product on sale is unlimited, so none of this limits anyone today; it stays for limited tiers later (tested with test-only products in `test_tiered_pricing.py`).
- A slot is one portfolio followed, however many brokerage accounts copy it. `EntitlementService.assert_can_start` refuses a new portfolio with `403 SLOT_LIMIT` on `POST /portfolios/join`, on an `initial_buy` preview and again at confirm (so two previews can't race for one slot).
- After a downgrade a user may follow more than their plan covers. Nothing is sold or left for them: `GET /subscriptions/entitlement` reports `over_limit`, the app asks them to choose (`POST /subscriptions/keep`), and until then starting a portfolio or adding money is refused (`SLOT_LIMIT`). Rebalances, full sells and deleting keep working.
- Exempt users and unlimited products have no limit.

### Subscription-gated features
A subscription gives access while it is `active` (until 3 days past `expires_at`), in `grace_period` (until 30 days past), or `cancelled` with `expires_at` still ahead (`SubscriptionDbContext.find_active_for_user`); lifetime rows have no expiry. So a missed store notification can't leave access on forever. A refunded or charged-back Google lifetime purchase (voided notice) is expired whatever Google later reports and can't be verified again; Apple and Google lifetime rows are re-checked once a week (spread by id). Google license-tester purchases and Apple Family Sharing copies are refused in production. Checked by `EntitlementService`:
- Joining a portfolio (`POST /portfolios/join`, `initial_buy`), which also needs a free slot
- Adding money (`add_funds`), which needs the user to be within their plan

Subscription-exempt users pass these checks unconditionally.

---

## Pages & Screens

### Auth Group `(auth)/`

| Screen | File | Purpose |
|---|---|---|
| Login | `(auth)/login.tsx` | Email + password sign-in. Returns JWT access token + refresh token. |
| Register | `(auth)/register.tsx` | New account creation with email, username, display name, password. |
| Forgot Password | `(auth)/forgot-password.tsx` | Sends a 6-digit OTP to the user's email for password reset. |
| Verify OTP | `(auth)/verify-otp.tsx` | Validates the 6-digit OTP (used for password reset and 2FA flows). |
| Reset Password | `(auth)/reset-password.tsx` | Sets a new password after OTP verification. |

### App Group `(app)/`

#### Tabs `(app)/(tabs)/`

| Screen | File | Purpose |
|---|---|---|
| Dashboard | `(tabs)/index.tsx` | Greeting, pending rebalances to confirm/reject, the user's followed portfolios, and "Portfolios to explore": up to three marketplace portfolios not followed yet (most-followed first, no return figures) with See all. No portfolio count. Pull-to-refresh syncs all three. |
| Marketplace | `(tabs)/marketplace.tsx` | Paginated list of all active (public) portfolios not yet joined by the user. Anyone signed in can browse; following needs an active subscription (checked at the preview). Shows a "Join" button per portfolio. |
| Activity | `(tabs)/trades.tsx` | Trade history grouped by day: each day is a collapsible header (orders, dollar total, failed count) plus collapse/expand all; All / Buys / Sells / Failed chips filter on the server. 150 trades per page with a "Load 150 more" button (no auto-loading). Fixed-height rows with `getItemLayout` and a small render window, so only about 45 rows exist however many are loaded (3,000 loaded → 45 rendered). A "Top" pill appears after scrolling far. |
| Account | `(tabs)/settings.tsx` | Profile management, subscription status and purchase flow (iOS IAP), brokerage connections (connect, disconnect, and nickname each account from Brokerage accounts; each shows its broker's logo), biometric auth toggle, change password, delete account, and logout. |

#### Portfolio Detail

| Screen | File | Purpose |
|---|---|---|
| Portfolio Detail | `(app)/portfolio/[id].tsx` | Shows a specific portfolio's stats (return %, holdings count, created date), holdings list with target allocation percentages. Each of the user's copies (one per account) is a card with a "+" (add money) and a delete button; delete opens a sheet with an unticked "Also sell my N positions" checkbox: ticked → full-sell review for that account, unticked → the copy is closed and its shares stay in the account. There is no withdraw. A follower with a linked, tradable account that has no copy yet gets "Follow in another account" (one copy per account, e.g. a Roth IRA and a taxable account). |
| Follow flow | `(app)/join/[id].tsx` | Account → amount → plan (only without one) → review → receipt. The plan comes after the amount so nobody pays before their brokerage account is linked; buying or restoring there opens the order review straight away, and the portfolio page tells unsubscribed users a plan is needed before they start. Steps slide in from the side they came from (fade only with Reduce Motion). Accounts that are read-only or already copy this portfolio are shown but can't be picked; simulated accounts are hidden unless the user's `sim_trading_enabled` is on (as is the Simulated trading section of Settings → Trading). The amount is typed (no preset amounts), digits and cents only, with the minimum shown under it (red when too low). Success shows the portfolio's picture, amount and orders sent, then opens the portfolio. |

#### Change Password

| Screen | File | Purpose |
|---|---|---|
| Change Password | `change-password.tsx` | Accessible post-login for users with `must_change_password = true`. Uses a restricted-scope JWT (`scope: "change_password_only"`). After successful change the user gets a full-access token. |

#### OAuth Callback

| Screen | File | Purpose |
|---|---|---|
| OAuth Redirect | `oauth/` | Deep-link landing screen that receives the OAuth callback from a brokerage and calls `POST /brokerages/oauth/callback` to complete the connection. |

### Admin dashboard (`admin/`, web) — `admin` and `ultimate_admin` only

Desktop web app, separate from the mobile app (which has no admin screens). Sign-in: password → forced password change if set (`change_password_only` scope) → role check → set up an authenticator app (QR drawn locally, 10 recovery codes shown once) or enter a code → dashboard. Tokens are held **in memory only** (never Web Storage or cookies): a reload signs out; 15 minutes without input signs out (warning a minute before) and sign-out calls `/auth/logout`. Sensitive actions open a code prompt (`StepUpProvider`); a `STEP_UP_REQUIRED` answer asks once more and retries once. Errors show the server's 4xx message or a generic one with the request id. Never `dangerouslySetInnerHTML`/`innerHTML` (ESLint refuses them, and Web Storage and `document.cookie`).

| Page | File (`admin/src/pages/`) | Purpose |
|---|---|---|
| Dashboard | `DashboardPage.tsx` | Revenue (MRR, total, active subscriptions, plans), paying users by store, links to every section with live hints. |
| Users | `users/UsersPage.tsx` | Search, sort, paging; masked emails (server-side); role, status, 2FA, subscription with its store. Site admins also get the Deleted view. |
| User detail | `users/UserDetailPage.tsx`, `users/EditUserCard.tsx` | Full email and phone, edit (step-up), billing history (no store ids), cancel subscription (step-up), followed portfolios with remove (step-up); site admins: export, delete, erase, live trading, 2FA reset. |
| Portfolios | `portfolios/PortfoliosPage.tsx`, `portfolios/PortfolioDetailPage.tsx` | List with public/private filter, create, make public/private, delete (step-up); detail: name/description/image, holdings editor (must total 100%, step-up, starts the followers' rebalance), holding history. |
| Trades | `trades/TradesPage.tsx`, `trades/TradeDetailPage.tsx` | 7-day summary, batches filtered by status/kind/problems/user, a batch's orders with reason codes. |
| Rebalances | `RebalancesPage.tsx` | Open / closed / all, answers per update, target changes. |
| Brokerages | `BrokeragesPage.tsx` | Per-broker counts and recent links (last 4 only). |
| Subscriptions | `SubscriptionsPage.tsx` | Paying, by store, renewing soon, exempt; purchases and store notices with whichever store the API reports. |
| Trackers | `trackers/TrackersPage.tsx`, `trackers/CreateTrackerDialog.tsx` | Congress and 13F status and Fetch now, create trackers (member, group, fund), review drafts, publish (step-up) or discard. |
| Settings, System health, Change log, Error logs | `SettingsPage.tsx`, `SystemPage.tsx`, `ChangelogPage.tsx`, `LogsPage.tsx` | `min_investment`; switches and jobs (refreshes every minute); the audit log; error logs (exception type, request id, redacted frames). |

Code shared with the mobile app goes through the `@shared` alias (`../frontend`), limited by ESLint to `models/*`, `services/api/errors.ts` and `services/api/timestamps.ts` (plain TypeScript, no React Native). Admin-only types live in `admin/src/models`. Build, hosting and headers: `docs/ADMIN_DEPLOY.md`.

### Design system
- Dark theme from the logo (`helpers/designTokens.ts`): near-black background, quiet surfaces, blue (`accent`) for actions, teal (`success`) for gains, red for losses. Use tokens, never hex values in screens.
- Motion (`helpers/motion.ts`): shared durations and curves, `prefersReducedMotion()` / `useReducedMotion()` (every animation must have a still fallback), and `haptic.tap/select/success/error`.
- Building blocks in `components/ui/`: `Screen` (title, back, `tab`, `keyboard`, pinned `footer`), `Card`, `Badge`, `Callout`, `ListGroup`/`ListRow`, `TextField`, `PrimaryButton` (`primary` | `secondary` | `ghost` | `danger`, plus solid `destructive` for the final confirm in a delete sheet), `SegmentedControl`, `BottomSheet`/`SheetHeader` (dimmed backdrop, close button, rises in), `BrokerLogo`, `Skeleton`/`SkeletonCard`/`EmptyState`, `Reveal`, `PressableScale`, and the floating `TabBar` (Home, Explore, Activity, Account). Auth screens share `components/auth/AuthScaffold.tsx`.
- `components/brand/LogoMark.tsx` draws the mark as vector art; `AnimatedLogoMark` is the sign-in intro (full once per launch, tap to skip).
- One primary action per screen; validation errors show under the field, server errors as a `Toast`.
- `FilterChips` (44pt chip row) is in `components/ui/FilterChips.tsx`. Every screen asks with `confirmAction` / `chooseAction` from `helpers/confirm.ts`, never `Alert.alert` with buttons (does nothing on web) or `Alert.prompt` alone (iOS only).

---

## Data Model & Relationships

```
User (1) ─────────────────── (M) UserPortfolio (M) ─────────────── (1) Portfolio
                                   (join table)
User (1) ─────────────────── (M) BrokerageConnection
User (1) ─────────────────── (1) Subscription
User (1) ─────────────────── (M) Trade
Portfolio (1) ──────────────── (M) PortfolioHolding
Portfolio (1) ──────────────── (M) RebalanceEvent
RebalanceEvent (1) ──────────── (M) RebalanceEventHolding  (snapshot of holdings at trigger time)
RebalanceEvent (1) ──────────── (M) Trade                  (via rebalance_event_id)
Trade (M) ──────────────────── (1) BrokerageConnection      (via brokerage_connection_id)
```

### Key tables

#### `users`
Primary user record. Soft-deleted via `deleted_at`. Admin two-factor: `totp_secret_enc` / `totp_pending_enc` (sealed, `DataKeyService`), `totp_enabled_at`, `totp_last_step` (each 30-second code is accepted once). `live_trading_enabled` (default `true`, turned off only by a site admin). `sim_trading_enabled` (default `false`, set only by an admin) is what lets a user link and trade the simulated broker. The `must_change_password` flag forces a restricted-scope JWT on login so the user can only call `/auth/change-password` until they comply. `rebalance_confirmation` controls how the user is notified of pending rebalances (`push` | `email` | `sms`).

#### `portfolios`
Created and managed exclusively by admins. `is_active = true` means the portfolio is visible in the Marketplace. A private one is visible (detail, performance) only to users still following it (`PortfolioDbContext.find_visible`). `total_return_pct` and `return_1w`…`return_1y` are the hypothetical past-year figures written daily by the `PortfolioSync` job (left null when the result is unreliable); `return_3y` is not computed. `created_by_id` references the admin who created it (nullable on cascade delete).

Tracker portfolios have `source` = `congress` or `sec13f`, with `source_type` (`member` | `group` | `fund`), `source_key` (a `congress_members.id`, a group key such as `party:D`, or a fund's SEC CIK), `max_positions` and `allocation_hash` (the hash of the published allocation). `curated` portfolios leave these empty.

#### `portfolio_holdings`
Each row is one ticker allocation for a portfolio. `target_pct` values across all holdings for a given portfolio **must sum to 100**. This constraint is enforced at the service layer.

#### `user_portfolios`
Join table representing a user following a portfolio. `joined_at` is set on join. `left_at` is set (non-null) when a user leaves — the record is kept for history, not hard-deleted. A user "actively follows" a portfolio when `left_at IS NULL`. `allocated_amount` is the net dollars the user directed into this copy (start + adds, recorded at confirmation; older copies may include past withdrawals); null for copies made before amounts existed.

#### `portfolio_contributions`
One row per confirmed batch that moved money into or out of a copy: `kind` (`start` | `add`; `withdraw` is history only), `amount` (positive), `batch_id` (unique).

#### `portfolio_snapshots`
One row per portfolio per day at 23:59 UTC. Stores `total_value` (NAV). Powers the iOS performance chart on the portfolio detail screen.

#### `subscriptions`
`store` = `apple` | `google`. One row per Apple purchase (`apple_original_transaction_id`, unique: one purchase belongs to one account, and a race to claim it ends in `409`); `apple_transaction_id` is the latest transaction seen. `product_id` and `portfolio_slots` (null = unlimited) come from the signed transaction; `renews_to_product_id` is a pending downgrade; `apple_last_signed_at` orders notifications. `expires_at` is `null` for lifetime plans. Google rows: `google_purchase_token`, `google_token_hash` (SHA-256, unique), `google_order_id` (latest order), `google_acknowledged`; `apple_transaction_id` is null on them. `last_event_ms` (was `apple_last_signed_at`) orders notifications from either store. Billing events carry `store` and `google_order_id`.

#### `google_notifications`
Every Google Play real-time developer notification that passed the Pub/Sub token check: `message_id` (unique, replay guard), type, token hash, event time and outcome.

#### `apple_notifications`
Every verified App Store Server Notification: `notification_uuid` (unique, replay guard), type, subtype, original transaction, signed date and the outcome.

#### `rebalance_events`
Created when an admin triggers a rebalance on a portfolio. Each event has a 72-hour window (`expires_at`, `REBALANCE_WINDOW_HOURS`). The event is shared; each user's choice lives in `user_rebalance_decisions` and one user's execution never changes the event's status. Status flow:

```
pending_confirmation → confirmed → executing → completed
                    ↘ rejected
                    ↘ expired  (by cron job if TTL passes)
                    ↘ failed
```

`deep_link` stores a `twintrades://rebalance/{event_id}` URL embedded in push notifications.

#### `rebalance_event_holdings`
Snapshot of the portfolio's holdings at the moment the rebalance was triggered. These are what the trades are based on — not the live portfolio holdings at execution time.

#### `trades`
One row per individual buy/sell order. Linked to the `rebalance_event` that caused it, the `trade_batch` it came from (`batch_id`) and the `brokerage_connection` used. `quantity` (6 decimals) is units, or dollars for a dollar-amount buy; `filled_units` is what filled. Each row has a unique `client_order_id` and is committed as `submitting` **before** the broker call. Statuses: `submitting → submitted → filled | cancelled | failed` (`pending` is legacy). Only the broker's reported status marks a trade `filled`; the `ReconcileOrders` job follows up on `submitted` trades.

#### `trade_batches` / `trade_batch_orders`
A previewed set of orders (`kind`: `initial_buy` | `rebalance` | `full_sell` | `add_funds`, plus `withdraw` on old rows only; add batches carry `membership_id` and `amount`). The preview stores the exact orders, a SHA-256 of the single-use batch token (valid 120 s) and a hash of the order payload. Status: `previewed → confirmed → executing → completed | partial | failed`, or `expired` / `cancelled`. Orders are placed exactly as previewed, never recomputed.

#### `user_confirmations`
One per confirmed batch (unique `batch_id`): when, the payload hash, the access token's `jti` (column `step_up_jti`), the session, the disclaimer version shown, IP and user agent. `OrderGateway` refuses a batch without one whose payload hash matches.

#### `brokerage_audit_logs`
Every placement attempt and result, hash-chained (`prev_hash` → `entry_hash`) so edits or deletions show up in `AuditChain.verify_chain`. Append-only: write through `AuditChain.append`.

#### `membership_positions`
The per-copy position book: the units and cost basis each `user_portfolios` membership bought. Rebalances and full sells size from this, never from the whole brokerage account, so two portfolios in one account never sell each other's shares.

#### `brokerage_connections`
OAuth tokens (if any) stored sealed with the owner's data key (see `DataKeyService`). `brokerage_slug` is one of: `robinhood`, `fidelity` (direct), `alpaca`, `schwab`, `webull`, `simulated`. A user can have multiple connections; (`user_id`, `brokerage_slug`, `account_id`) is unique. For direct brokers `account_id` is an opaque hash (`DirectLoginService.account_ref`), never the account number. Disconnecting sets `revoked_at` and clears `direct_login_enc`; linking the account again clears `revoked_at`. A user has at most one simulated connection: starting a second link while one is linked is `409 SIM_ACCOUNT_EXISTS`, a callback returns the linked one (or relinks a disconnected one), and a new one gets `account_id` `SIM-U{user_id}` so the unique key stops races. `nickname` (≤40 characters, set by the user with `PATCH /brokerages/connections/{id}`, blank clears it, unique among the user's linked accounts ignoring case: `409 NICKNAME_TAKEN`, so an order review never shows two accounts alike) is the user's own name for the account; `BrokerageConnection.label()` uses it before broker, account name and last 4, so order reviews and portfolio copies show it. Admin screens never show it. `can_trade`: `false` means read-only and every order is refused (`READ_ONLY_ACCOUNT` at preview, `read_only_account` in `OrderGateway`); `null` means not known and the broker decides. `direct_login_enc` holds what signs in to a direct broker (Fidelity's login, Robinhood's session tokens) sealed with the device key (see Direct connectors).

#### `direct_consents`
One row per accepted direct-connector notice: user, broker, `version` (`DIRECT_CONSENT_VERSION`), IP, user agent, time.

#### `congress_members` / `congress_filings` / `congress_trades` / `congress_holdings`
Parsed STOCK Act disclosures. A filing is unique on (`source`, `source_id`) and keeps its parse `status`; trades are unique on (`filing_id`, `row_no`). Holdings come from annual reports and seed each member's starting positions.

#### `congress_photos` / `app_settings`
Member portraits fetched from the public bioguide images (JPEG checked, ≤300 KB) and served by `/congress/photos/{bioguide_id}`. `app_settings` is a key/value store (fetch state, legislator cache).

#### `portfolio_allocation_drafts`
A proposed allocation for a tracker portfolio: holdings (JSON), hash, method, warnings, `status` (`draft` → `published` | `discarded`), reviewer. Users never see a draft. A hash an admin discarded is never proposed again.

#### `sec13f_filers` / `sec13f_filings` / `sec13f_holdings` / `security_identifiers`
13F data for tracked funds: one filer per CIK, filings unique on `accession` (with `period`, `is_amendment`, `amendment_type`, `status` = `parsed` | `notice` | `failed`), and every information-table row. `security_identifiers` caches CUSIP → ticker from OpenFIGI (`ticker` null when there is no US listing; re-checked after 30 days).

#### `ticker_logos`
One row per ticker: `status` (`ok` | `missing`), `content_type`, the image bytes (≤200 KB, PNG/JPEG/WebP checked by their first bytes, never SVG) and `fetched_at`. A `missing` ticker is asked about again after 30 days; a failed fetch isn't cached. Cutout PNGs are stored flattened onto a padded tile (white, or dark when the logo is white) by `app/prices/LogoTone.py` (pure Python over zlib, 8-bit non-interlaced only, ≤1024 px, anything else stored unchanged).

#### `price_history` / `portfolio_performance`
`price_history`: one row per symbol with its adjusted daily closes as JSON, replaced whole on every refresh (adjusted closes re-base after splits and dividends). `portfolio_performance`: each portfolio's hypothetical past-year result against SPY (`basis` `source_data` | `holdings_history`, return, benchmark return, `coverage`, `reliable`, weekly `series`).

#### `mfa_recovery_codes` / `used_step_up_tokens`
Ten one-time recovery codes per admin (SHA-256 of 80-bit codes; `used_at`), and the `jti` of every step-up token already used (single use; rows past `expires_at` are pruned).

#### `otp_tokens`
Short-lived 6-digit codes. `purpose` is either `"login_2fa"` or `"password_reset"`. Hashed like passwords (Argon2id).

#### `refresh_tokens`
SHA-256 hashed. 30-day TTL. Rotation on every use (old token revoked, new one issued). All tokens for a user are revoked on logout or password change. `mfa_verified_at` marks a session (family) that proved two-factor; rotation carries it over, and it counts for 12 hours.

#### `login_audits`
Immutable log of all login attempts (success and failure) with IP, user agent and, for failures, `reason` (`unknown_user` | `bad_password` | `bad_totp` | `inactive` | `locked`). Ten counted failures in 15 minutes from one IP lock the account **for that IP** (five for admin roles; wrong authenticator or recovery codes and wrong passwords on account deletion (`bad_password_delete`) count); attempts refused *because* it is locked (`reason = locked`) don't count, so the lock ends with its window. Failures from other IPs never lock the owner out (anyone knowing an admin's email could otherwise keep them out); past the limit across all IPs, every attempt is slowed (`AuthService.throttle`, 0.25 s per extra failure, at most 3 s) but a correct password still gets in. Indexed on (`ip_address`, `created_at`) for `SecurityAlerts`.

---

## Core Features

### Portfolio Following
1. User browses the Marketplace — sees all `is_active` portfolios they have not yet joined.
2. User taps "Join" — `POST /portfolios/join` is called. Subscription is validated server-side.
3. A `UserPortfolio` row is inserted (`left_at = null`).
4. Joining with money goes through the trade flow instead: `POST /trades/preview` (`kind: initial_buy`, amount, brokerage connection) then swipe-to-confirm. The membership is created when the batch is confirmed. `POST /portfolios/join` with an amount or a `brokerage_connection_id` returns `400 PREVIEW_REQUIRED` (an empty copy on an account would skip `min_investment`); joins lock the user row. Confirming an `initial_buy` re-checks that the portfolio is still public (`409 PORTFOLIO_UNAVAILABLE`).
5. User's Dashboard now shows the portfolio card.
6. To delete a portfolio from one account, the user taps its copy's delete button. Without selling: `DELETE /portfolios/{id}/leave?membership_id=` sets `left_at` on that copy only (no `membership_id`: every copy) and cancels that copy's deferred buys; the shares stay in the account. With selling: a `full_sell` preview with `brokerage_connection_id` (only that account's copy; without it, every copy), swiped, and the copy closes once every sale fills.
7. The minimum to start is the `min_investment` app setting (default $100, `GET/PUT /admin/settings`). Adding money (`add_funds`) buys toward targets without selling; it needs at least $10, goes through preview + swipe, and only ever touches the copy's own `membership_positions`. Money never comes out of part of a copy: `withdraw` previews are refused with `400 WITHDRAW_NOT_ALLOWED`, and so is confirming a withdraw batch previewed earlier; the only way out is deleting the copy and choosing to sell. A user may copy one portfolio in several brokerage accounts but only once per account: a second `initial_buy` preview for an account with an open copy is `409`, and at confirm `_create_membership` locks the account's `brokerage_connections` row (`FOR UPDATE`) before checking, so two reviews confirmed at once make one copy. With several copies of one portfolio, `brokerage_connection_id` picks which.
8. Leaving (or being removed, or deleting the account) cancels the user's previewed batches and deferred orders for that portfolio (`OrderGateway.cancel_open_orders`); `OrderGateway` also refuses buys for a copy that has left and every order for an inactive or deleted user. Deleting the account also ends all of its copies. To sell the copy's shares, use a `full_sell` preview and confirm; `left_at` is set once every sale has **filled** (not merely been accepted), so a sale the broker cancels leaves the copy open with its shares.
9. Shares already on their way out (sells submitted but not filled, or confirmed but not sent) are excluded from what a copy can sell (`OrderGateway.open_sell_units`), in previews and at placement.
10. A start (`initial_buy`) where nothing went through closes the new copy and zeroes its `allocated_amount`; a failed add is reversed (`OrderGateway._undo_amounts`). A cancelled order's partial fill is still recorded in the copy's positions.
11. When a copy has more than $50,000 put in across all followers' open copies, `GET /portfolios/{id}` returns `community_invested` (rounded to the nearest $1,000, else null) and the detail screen shows it.

### Rebalancing
Rebalancing brings a user's actual brokerage holdings back into alignment with the portfolio's target allocations.

1. An admin (or a future automated trigger) calls `RebalanceService.trigger_rebalance(portfolio_id, triggered_by_id)`.
2. Current portfolio holdings are snapshotted into `rebalance_event_holdings`.
3. A `RebalanceEvent` is created with `status = pending_confirmation` and `expires_at = now + 72 hours`.
4. Push/email/SMS notifications fan out to all currently enrolled users with the deep link.
5. Each user sees the pending rebalance on their Dashboard. They can **Confirm** or **Reject** it. A newer rebalance of the same portfolio expires the older pending one, and a confirm is refused (`409 BATCH_EXPIRED`) once its event is no longer pending.
6. **Confirm**: `POST /trades/preview` (`kind: rebalance`, `rebalance_event_id`) then `POST /trades/confirm`. The user's decision is recorded when the batch is confirmed. If every copy already matches the new targets (all prices known, nothing dropped), the preview records the decision itself and returns an `ALREADY_ALIGNED` check with no orders; the app shows "Already lined up" and a Done button. The old `POST /rebalances/{id}/confirm` returns `410 PREVIEW_REQUIRED`.
7. **Reject** (`POST /rebalances/{id}/reject`): the user's decision → `rejected`. No trades are placed. Rejecting after confirming is `409`.
8. If neither action is taken within 72 hours, the `PendingRebalances` job sets status → `expired`.
9. The rebalance is per-portfolio but the confirmation/rejection is per-user — each enrolled user decides independently whether to participate.

### Brokerage Connection
1. User taps "Connect Brokerage" on the Settings screen.
2. App calls `POST /brokerages/oauth/initiate` with `{ brokerage_slug }`.
3. Backend generates an OAuth state token and returns the brokerage's `auth_url`.
4. App opens the URL in the device browser.
5. User authenticates with their brokerage account.
6. Brokerage redirects back to the app via deep link into `oauth/` screen.
7. App calls `POST /brokerages/oauth/callback` with the `code`, `state`, and `brokerage_slug`.
8. Backend exchanges the code for tokens, encrypts them with AES-256-GCM, and stores them in `brokerage_connections`.
9. The connection appears in Settings. User can disconnect at any time (`DELETE /brokerages/connections/{id}`).

### Trade Execution (swipe-to-commit, LEGAL.md C)
No order is ever placed without the user approving that exact batch.

1. **Preview** — `POST /trades/preview` plans the orders (`helper/OrderPlanning.py`, all `Decimal`), runs the checks (live-trading switch, shares held by this copy (less any already being sold), buying power less cash already set aside for confirmed buys still waiting in that account) and returns the orders, the checks, the disclaimer text and a single-use `batch_token` (120 s; `null` when a blocking check failed).
2. **Confirm** — `POST /trades/confirm { batch_token, acknowledged: true }` (approving the previewed batch is the control). The batch is claimed atomically (`previewed` and unexpired only), its payload hash re-checked, a `user_confirmations` row written, then handed to `OrderGateway`.
3. **Place** — `services/OrderGateway.py` is the **only** code allowed to call `adapter.place_order` (a test enforces this). It re-checks everything at placement time, places sells before buys (buys that need sale proceeds are `deferred` and retried by the job, or, in a user-present account, the next time the user approves a batch there), refuses short sales, writes each trade as `submitting` before the broker call, and audits every attempt in `brokerage_audit_logs`.
4. **Receipt** — `GET /trades/batches/{id}`.

Per-user trading settings: `sim_trading_enabled` (off by default; only an admin changes it, through `PATCH /admin/users/{id}`; without it the simulated broker is hidden and its orders are refused with `SIM_TRADING_OFF` / `sim_trading_off`), and `live_trading_enabled` (real-money brokers only; **on** for every user (default and migration `e9b1d3f5a7c9`), and only a site admin can turn it off, with the Live trading switch on admin Users (`PATCH /admin/users/{id}`; an `admin` gets `403`). The app's Settings → Trading only shows it; `PUT /users/me/trading` refuses a change with `403`). There are no per-order or daily dollar limits (removed in migration `f1a3c5e7b9d2`); approving each batch is the control. `GET/PUT /users/me/trading`. Adapters return `{ broker_order_id, status, filled_price }` and receive decrypted credentials from `build_creds`.

### Congress Trackers (`app/congress`)
1. `CongressFetch.fetch_congress` (every `CONGRESS_FETCH_HOURS`, only when `CONGRESS_FETCH_ENABLED`; Senate only when `CONGRESS_SENATE_ENABLED`) pulls new House (and Senate) filings, parses them, then `TrackerService.refresh_all` re-estimates every congress portfolio.
2. When the rounded allocation's hash changes, a draft is created and admins get a push.
3. An admin reviews it in `admin/congress.tsx` and publishes. Publishing goes through `AdminService.update_holdings`, which triggers the normal rebalance, so every follower must swipe-approve. Nothing trades automatically.
- All parsing of downloaded PDFs and XML runs in a separate process (`app/congress/Isolated.py`) with a timeout (plus memory and CPU limits on POSIX). XML uses `defusedxml`. Size and page caps from `Common.py` stay on. Never call the `_pdf_text` / `_parse_index` implementations directly.
- Weights are estimates (`Allocation.estimate`); `pcts_from_weights` turns them into targets that sum to exactly 100.00.
- Every tracker screen shows `TrackerInfo.disclaimer` and `data_limits` (the 45-day lag and dollar ranges). Never present a tracker as advice.

### Hedge-fund Trackers (`app/sec13f`)
1. `Sec13fFetch.fetch_13f` (every `SEC13F_FETCH_HOURS`, only when `SEC13F_FETCH_ENABLED` and `SEC_USER_AGENT` are set) stores the latest-quarter 13F filings of every fund with a tracker, then maps new CUSIPs through OpenFIGI, then `TrackerService.refresh_all(PortfolioSource.sec13f)` makes drafts.
2. Same review flow as congress: drafts appear on the admin Trackers screen, publishing triggers the followers' swipe-approved rebalance.
- EDGAR rules: every request sends `SEC_USER_AGENT` (name plus contact email) and waits 0.15 s between requests. `EdgarClient` and `FigiClient` refuse any host but `data.sec.gov`, `www.sec.gov` and `api.openfigi.com`, over https.
- XML is parsed in the isolated child (`Isolated.run("sec13f_info_table" | "sec13f_primary_doc")`) with defusedxml; CUSIP check digits are verified; rows are capped.
- Weights are each common-stock position's share of reported value (options, notes, preferreds and warrants are dropped), capped at `SEC13F_MAX_WEIGHT` and trimmed to `SEC13F_MAX_POSITIONS`. A RESTATEMENT amendment replaces the original; NEW HOLDINGS amendments add to it (`Parse.pick_filings`).
- Fund screens show `FUND_DISCLAIMER` (LEGAL.md template text) and `FUND_DATA_LIMITS` (quarterly, up to 45 days late, longs only).

### Performance vs SPY (`app/performance`, `app/prices`)
- Hypothetical only: $100 followed for the past year using only what was known each day. Congress trackers rebuild the estimate from each day's disclosures (groups rebalance at most weekly); 13F trackers follow each filing from its filing date (`SEC13F_HISTORY_QUARTERS` kept); curated portfolios follow their `portfolio_holding_history`, from creation only. Trades happen at the next trading day's close; no fees.
- Results under 80% price coverage are `reliable = false` and kept off the marketplace cards.
- Every screen that shows a figure must show the response's `label` ("Hypothetical, … past performance does not guarantee future results").
- Prices come from `PriceProvider` (`app/prices/Providers.py`): Alpaca Market Data (licensed) when keys are set; Yahoo's unofficial endpoint only outside production (`PRICE_PROVIDER=yahoo` refuses to start in production). Only ticker symbols are sent.
- Order previews for Robinhood and Fidelity price from **live** quotes (`PriceProvider.latest_prices`: Alpaca snapshots, latest trade first, then today's bar, then yesterday's close) through `app/prices/Quotes.py`: one cache per process, prices kept 60 s, unknown symbols remembered as unknown for 60 s, and one lock so concurrent previews share a single fetch (Alpaca's free plan allows about 200 requests a minute). A failed fetch is never cached or served stale: the preview fails with `503 PRICES_UNAVAILABLE` and the app offers Try again, instead of leaving orders out. With no provider configured that is every direct-broker preview, so production logs a startup warning when a direct broker is on without Alpaca data keys. Confirm Alpaca's data agreement allows showing these prices to app users before launch.

### Ticker logos (`app/prices/Logos.py`, `services/TickerLogoService.py`)
- Every brokerage shown in the app has its logo (`components/ui/BrokerLogo.tsx`): the images are bundled in `frontend/assets/brokerages/` (no network request), simulated gets a flask tile, unknown brokers a building icon. Previews (`PreviewOrder.brokerage_slug`) and copies (`MyCopy.brokerage_slug`) carry the slug for it. Account names on screen come from `helpers/brokerage.ts` (`connectionTitle`: nickname first).
- Every ticker shown in the app has its logo beside it (`components/ui/TickerLogo.tsx`, always next to the ticker text; letter monogram when there's no logo). The app loads logos only from our API, `GET /tickers/{symbol}/logo`, never from the provider.
- The server fetches each logo once (https, host allowlist, 6 s timeout, 200 KB cap, only the symbol is sent) and serves it with `nosniff`, a `default-src 'none'` CSP and a week's cache.
- `LOGO_PROVIDER`: `auto` uses Financial Modeling Prep's keyless images in `development` only; `fmp` is refused in production (unlicensed). Production serves no logos (monograms) until a licensed source is added.

### Direct connectors: Robinhood and Fidelity (`app/direct`, `app/brokerages/robinhood`, `app/brokerages/fidelity`)
Neither broker offers an official trading API for this app, so orders go through unofficial clients (ported from the desktop app, `JonathanEDressel/TwinTrades`) with the user's own sign-in, usable **only while the user is present**. SnapTrade is gone (migration `c9e1f3a5b7d2` switched its rows off and dropped its columns).
- Linking (`POST /brokerages/direct/{robinhood|fidelity}/link`, `X-Device-Key`): the app makes a 32-byte device key kept in the iOS Keychain behind Face ID / passcode, this device only (`services/deviceKey.ts`; the web build in development keeps one in `sessionStorage`). The server seals with `DataKeyService.seal_with_device` (HKDF over the user's data key and the device key) with a `context` of `"{broker}:{account_id}"` in the key derivation and associated data, so a sealed login opens only for its own account. Plaintext is padded to 512-byte blocks. The server never stores the device key or a broker cookie, and the device key never reaches the logs. Consent with the current `DIRECT_CONSENT_VERSION` is required and recorded in `direct_consents`.
- **Fidelity** stores the login (username, password, optional authenticator secret) because each approval signs in again. Whole shares only.
- **Robinhood** never stores the password. Sign-in runs step by step (`brokerages/robinhood/Auth.py`): password, then `409 DIRECT_CODE_REQUIRED` (`step`: `sms` | `email` | `app`) or `409 DIRECT_APPROVAL_REQUIRED` (approve in the Robinhood app), each with `pending` (the step state, sealed with the user's data key as `DIRECT_PENDING`, bound to the username, 10 minutes). The app sends `pending` back with the code. What's sealed is the session (access and refresh tokens); at each approval the child refreshes them if needed and `DirectLoginService.open_for` seals the new ones again (`session_state`). A refused refresh is `409 DIRECT_RELINK_REQUIRED`. Fractional: buys are dollar amounts (`order_buy_fractional_by_price`), sells fractional shares; market orders, good for the day. Buying power uses the desktop app's cash-only rule (`cash_buying_power`, never margin).
- Trading: the preview returns `needs_device_key`; at confirm the app sends the device key (and `direct_code` when the broker asks for one, `409 DIRECT_CODE_REQUIRED`). `TradeBatchService.confirm` opens the sessions **before** the batch is claimed and `OrderGateway` closes them when done. Without a session, an order is refused (`user_present_required`). Fills are reconciled while the session is open; afterwards the trade stays `submitted` until the user is next present.
- Each session (`DirectSession`) runs in a spawned child process that gets only the decrypted login, can resolve only the broker's hosts (`robinhood.com`, `fidelity.com`) and answers a fixed set of calls (`accounts`, `positions`, `buying_power`, `place`, `order_status`, `session_state`). Linking steps run there too. Never call a connector in the API process. Unexpected faults in the child are `unavailable`, never "wrong password".
- `USER_PRESENT = True` on both adapters (shared base `app/direct/Adapter.py`). Each is off unless `ROBINHOOD_DIRECT_ENABLED` / `FIDELITY_DIRECT_ENABLED` (kill switches). `robin-stocks` and `fidelity-trader-api` are pinned by hash in `poetry.lock`; review any upgrade before taking it.
- Error codes: `DEVICE_KEY_REQUIRED`, `DEVICE_KEY_INVALID`, `DIRECT_CODE_REQUIRED`, `DIRECT_APPROVAL_REQUIRED`, `DIRECT_RELINK_REQUIRED`, `DIRECT_PENDING_INVALID`, `DIRECT_SIGN_IN_FAILED`, `DIRECT_DISABLED`, `DIRECT_NOT_LINKED`, `DIRECT_UNAVAILABLE`, `DIRECT_BROKER_ERROR`, `PRICES_UNAVAILABLE` (preview: no live prices).

### Rebalance Notifications
Controlled by the user's `rebalance_confirmation` preference:
- `push` — Apple APNS push notification to the device identified by `apns_device_token`.
- `email` — Email via the `Mailer` integration.
- `sms` — SMS to the user's `phone_number`.

---

## Background Jobs

All jobs are scheduled via APScheduler and run server-side.

| Job | Schedule | Purpose |
|---|---|---|
| `PendingRebalances.expire_pending_rebalances` | Every 5 minutes | Marks rebalance events and previewed trade batches past `expires_at` as `expired`. |
| `ReconcileOrders.reconcile_orders` | Every 5 minutes | Updates `submitted` trades from the broker's order status; trades stuck in `submitting` for 10+ minutes become `failed` (`outcome_unknown_check_brokerage`); batches left `confirmed`/`executing` for 30+ minutes get their unsent orders failed (`not_placed`); deferred buys are retried (only batches that have some). |
| `PortfolioSync.sync_portfolio_returns` | Daily at 22:15 UTC | Refreshes price histories, then simulates each portfolio's past year against SPY (`PerformanceService`) and stores the result. Single-flight; off unless `PERFORMANCE_SYNC_ENABLED`. |
| `SnapshotValues.snapshot_portfolio_values` | Daily at 23:59 UTC | Computes end-of-day NAV for each active portfolio and inserts a `PortfolioSnapshot` record (used for performance charts). |
| `RefreshBrokerageTokens.refresh_expiring_tokens` | Every 6 hours | Refreshes OAuth tokens of linked (not revoked) connections expiring within 1 hour (`BrokerageService.refresh_expiring_tokens`); a failed refresh is logged and skipped. Single-flight. |
| `SubscriptionSync.sync_subscriptions` | Daily at midnight UTC | Asks the App Store Server API (signature-checked) and the Play Developer API about subscriptions expiring within a day and reconciles status, tier and expiry; acknowledges Google purchases still waiting. Single-flight; each store runs only once its keys are set. |
| `MonthlyReports.send_monthly_reports` | 1st of each month at 08:00 UTC | Compiles the previous month's portfolio performance and trades for each active subscriber and sends a report email. |
| `CongressFetch.fetch_congress` | Every `CONGRESS_FETCH_HOURS` (default 6) | Fetches new disclosures, refreshes tracker drafts and member photos. Single-flight (`JobLock`); off unless `CONGRESS_FETCH_ENABLED`. |
| `Sec13fFetch.fetch_13f` | Every `SEC13F_FETCH_HOURS` (default 24) | Fetches tracked funds' latest 13F filings, maps CUSIPs, refreshes fund drafts. Single-flight; off unless `SEC13F_FETCH_ENABLED` and `SEC_USER_AGENT`. |
| `SecurityAlerts.check_security_alerts` | Every 5 minutes | `SecurityAlertService`: `SECURITY_ALERT_IP_FAILURES` (20) failed logins from one IP or `SECURITY_ALERT_ACCOUNT_FAILURES` (10) against one account within 5 minutes logs `security_alert` and emails every active admin (counts, user id, masked IP; never an email). Same rule and key at most once an hour (`app_settings`). Single-flight; off when `SECURITY_ALERTS_ENABLED` is false; email only when `SMTP_HOST` is set. |

---

## Authentication & Security

### Token Flow
- **Access token**: JWT (HS256, PyJWT), 15-minute TTL. Claims: `{ sub, role, ver, sid, iss, aud, typ, jti, scope? }`. Rejected once `ver` no longer matches `users.token_version` or the session (`sid`, a refresh-token family) is revoked.
- **Refresh token**: 32-byte URL-safe random string, SHA-256 hashed before storage, 30-day TTL.
- Rotation: on every `/auth/refresh` call the old refresh token is revoked and a new pair is issued.
- Logout revokes all refresh tokens for the user.

### Admin two-factor and step-up (`services/MfaService.py`, `helper/Totp.py`)
- `GET /auth/mfa/status`; `POST /auth/mfa/totp/setup` (admin roles; returns the secret and otpauth URI once, to the account itself: the only time a TOTP secret leaves the server), `/auth/mfa/totp/confirm {code}` (turns it on, returns 10 recovery codes once and a new 2FA-verified session), `/auth/mfa/verify {code | recovery_code}` (new 2FA-verified session; the old one is revoked).
- `POST /auth/step-up {code}`: needs a 2FA-verified session and a fresh authenticator code (recovery codes are refused). Returns a 5-minute `typ=step_up` JWT bound to the user, session and token version. `require_admin(..., step_up=True)` checks it and records its `jti` in `used_step_up_tokens` (committed before the action), so each sensitive action needs a new code. Missing or reused: `403 STEP_UP_REQUIRED`.
- A code already used (same 30-second step) is `CODE_ALREADY_USED` and doesn't count as a failure. Wrong codes are `bad_totp` login failures (lockout above).
- Mobile sign-in is unchanged: an admin signing in on the phone gets a normal user session, which `/admin` refuses.

### `must_change_password` / Restricted Scope
When `must_change_password = true` the access token is issued with `scope: "change_password_only"`. The `get_current_user` dependency rejects these tokens with `403`. Only `get_current_user_any_scope` (used by `/auth/change-password`) accepts them. After a successful password change, `must_change_password` is reset to `false` and a normal full-access token is returned.

### Password Security
- Argon2id (RFC 9106 settings: 64 MiB memory, 3 passes, 4 lanes, 16-byte random salt, 32-byte hash) for passwords and OTP hashes (`Security.hash_password`).
- Optional pepper `PASSWORD_PEPPER` (32+ characters in production, kept outside the database): the password is HMAC-SHA256'd with it before Argon2id (stored with a `p1$` prefix). Changing or losing it makes every peppered password unusable.
- Legacy bcrypt hashes still verify and are rehashed at the next sign-in (`password_needs_rehash`).
- OTPs are 6-digit codes with a `used_at` timestamp to prevent replay.

### Encryption of stored secrets (envelope encryption)
- Every user has their own 256-bit data key in `users.dek_wrapped`, wrapped by a master key: AWS KMS when `KMS_KEY_ID` is set (production), else the local `BROKERAGE_ENCRYPTION_KEY` (exactly 64 hex chars; the app won't start otherwise). `users.dek_kek_id` records which master key wrapped it.
- Fields are AES-256-GCM with associated data `"{table}:{column}:{user_id}"`, stored as `v1:` + base64(nonce + ciphertext). Ciphertext moved to another user or column won't decrypt.
- Sealed fields: `users.phone_number`, `brokerage_connections.access_token_enc` / `refresh_token_enc`. `brokerage_connections.direct_login_enc` is sealed with the device key too (`seal_with_device`), so `rotate_keys` can't re-wrap it without the phone.
- `DataKeyService.seal` / `unseal` (app/services/DataKeyService.py) are the only entry points. Never call AES directly.
- Account numbers: only the last 4 characters are stored (`Security.mask_account_number`).
- Master-key rotation: `python -m scripts.rotate_keys` (see its docstring).

### Logging
- structlog everywhere (`app/helper/Logger.py`). Log events as `logger.warning("snake_case_event", key=value)`, never f-strings with exception text or user data.
- A redaction step drops values of keys that look sensitive (token, secret, password, otp, authorization, account, cookie, phone, email...) and masks bearer tokens, JWTs, sealed ciphertext and emails inside messages.
- Admin change log (`ChangeLogService.record`): every admin write, written in the same transaction as the change and **fail closed** (if the entry can't be written, the action rolls back). Includes congress/13F Fetch now, draft publish and discard. `detail` never holds passwords, tokens or emails.
- Every request gets an `X-Request-ID` (`middleware/RequestId.py`), bound to every log line. A database unique/foreign-key conflict returns `409 CONFLICT` with a generic message (never the database's text). A 500 returns only a generic message plus the request ID; `error_logs` stores the exception type and stack frames, never the exception message.
- SQL echo is off unless `DB_ECHO=1`.
- `user_id` is bound to the log context once a request is authenticated (`get_auth_context`).
- Security events, the things alerts and investigations search for (never with an email or password):
  - `auth_failed_login` (`user_id` or null, `ip`, `reason`)
  - `auth_change_password_failed`
  - `direct_sign_in_failed` (a broker refused a login through us)
  - `authz_denied` (every 403, from `app_error_handler`: `path`, `method`, `code`)
  - `rate_limited` (every 429, from `rate_limited_handler`: `ip`, `user_id`, `path`, `limit`)
  - `security_alert` (from the `SecurityAlerts` job)

### Backups and recovery
`python -m scripts.backup_db` (nightly: `mysqldump --single-transaction`, gzip + sha256, optional S3/R2 copy, keeps `BACKUP_KEEP`) and `python -m scripts.restore_db <dump> --target <other db>` (refuses the live `DB_NAME` without `--i-know`; prints revision and row counts). The master key / KMS key and `PASSWORD_PEPPER` must be backed up separately from the dumps, or the dumps are useless. Runbook, rehearsal log and rollback notes (which migration downgrades lose data): `docs/RECOVERY.md`.

### Supply chain
All three lockfiles are committed and CI installs exactly them (`poetry sync`, `npm ci`). `.github/workflows/ci.yml` runs the tests, `pip-audit` (fails on any known vulnerability), `tsc` and `npm audit` (mobile: fails on critical; the remaining highs ship with Expo SDK 54's tooling), and for `admin/`: typecheck, lint, tests, build (fails on source maps, inline scripts or secret-looking values, `scripts/check-dist.mjs`) and `npm audit --audit-level=high`. Never run `npm audit fix` in `frontend/`: it nests a second `react-native` (0.89) under `node_modules/react-native/` and breaks the bundle; upgrade through `npx expo install` instead. Dependabot (`.github/dependabot.yml`) opens weekly updates, except for `robin-stocks` and `fidelity-trader-api`, whose upgrades are reviewed by hand.

### Startup checks
- `Config.validate_settings` refuses to start on a short/weak `JWT_SECRET`, a missing or unknown `ENV` (it has no default), a `FRONTEND_URL` or `ADMIN_ORIGIN` that isn't an exact origin, or in production a weak `DB_PASSWORD`, `DB_ECHO` on, a non-https `API_BASE_URL` or `ADMIN_ORIGIN`, or `TRUSTED_PROXY_IPS` containing `*`.
- `scripts.seed_test_users` runs only with `ENV=development` and a local `DB_HOST` (`--i-know` overrides the host check): it creates a known-password admin.
- CORS (`Config.cors_origins`): exactly `FRONTEND_URL` and `ADMIN_ORIGIN` (plus localhost dev ports in development), no wildcards, no credentials (no cookies are used), only the methods and headers the apps send (`Authorization`, `Content-Type`, `Accept`, `X-Step-Up-Token`, `X-Request-ID`, `X-Device-Key`). Missing KMS, in-memory rate limits or no trusted proxies are logged as warnings in production.
- API docs (`/docs`, `/openapi.json`) exist only when `ENV=development`.
- `python -m scripts.seed_test_users` (development only, `--remove` to undo) adds `test_*` users at `@example.com` (password `TestUser!2026`) with subscriptions, placeholder linked accounts, portfolio copies and order batches for the admin screens; run `scripts.seed_demo_portfolios` first.
- `python -m scripts.seed_review_account --email ...` (safe in production; `--reset-password`, `--remove`) makes the app-store reviewer account: plain user, simulated trading on, live trading off, subscription-exempt, no forced password change; prints a random password once.
- `seed_admin.py --email ...` creates the first site admin with a random one-time password (must be changed at first sign-in).

### Store purchases
- Google: the service account key (`GOOGLE_SERVICE_ACCOUNT_FILE`) stays in `secrets/`; `GooglePlayClient` calls only `androidpublisher.googleapis.com` over https and never logs purchase tokens.
- `StorekitService.verify_transaction` verifies Apple's signature on the transaction (root certs in `APPLE_ROOT_CERTS_DIR`; fails closed without them) and rejects revoked or mismatched transactions.
- The plan comes from the signed `productId`; the `product_id` the app sends is ignored. An original transaction can belong to one account only.

### Mobile app
- Purchases go through `services/iap.ts` (expo-iap 6, pinned to the Play store in `app.json`): products, buying, restore and the launch-time pickup of unfinished purchases. `expo-in-app-purchases` is gone (it shipped Play Billing 4, which Play refuses).
- Android: the direct-broker device key is in SecureStore behind an Android Keystore key that needs a **strong biometric** (`services/deviceKey.ts` checks before linking; enrolling a new fingerprint or face invalidates it, so the account is linked again). The broker's one-time code is asked for inside the trade sheet (`CodePrompt`), not `Alert.prompt`. Wording that names Face ID / iPhone / App Store comes from `helpers/platformCopy.ts`. Android push isn't registered yet (no FCM sender); a `default` notification channel and `assets/notification-icon.png` exist. Release builds need `EXPO_PUBLIC_API_URL` (https) from the EAS environment (`eas.json`), or every request is refused.
- Tokens live in the iOS Keychain as `WHEN_UNLOCKED_THIS_DEVICE_ONLY` (`services/keychain.ts`; Android Keystore-backed SecureStore). The web build is for development only (admin tools are in `admin/`); outside development it keeps tokens in `sessionStorage`.
- Brokerage linking goes through `services/brokerageConnect.ts` only: an in-app auth session (`openAuthSessionAsync`), and a redirect is used only if it answers a connection started on this device in the last 10 minutes with the same `state`. The brokerage comes from what was started, never from the URL. Deep links are plain routes (`app/oauth/callback.tsx`, `app/rebalance/[id].tsx`); there is no global URL handler. A route opened while signed out opens after sign-in (`authStore.returnTo`). A tapped push opens only `twintrades://rebalance/{id}` links (`services/push.ts`; `push.web.ts` is a no-op so the web build never loads expo-notifications). The app registers the device's APNs token (`getDevicePushTokenAsync`), since the server talks to APNs directly; `integrations/ApnsClient.send_push` is still a stub, so no push is actually sent yet.
- The query cache (`services/queryClient.ts`) is cleared on sign-out and when a different user signs in. Zone-less timestamps from the API are read as UTC (`markTimestampsUtc` in the API client).
- Every order batch goes through `components/trade/TradeReviewSheet.tsx`: preview, unticked acknowledgement, Face ID / passcode, swipe ("Slide to confirm"), receipt. After the swipe the orders are shown one at a time in placement order: a large card (logo in a spinning ring, ticker, side, amount) that resolves to its real status, then drops into the list below, with one progress segment per order. While `/trades/confirm` runs, the app polls `GET /trades/batches/{batch_id}` (the preview returns `batch_id`) so each order resolves when the broker has answered; the confirm's receipt is final. Nothing shows as sent or filled before the server says so. The next order never comes on stage before the current one has its answer. Real accounts move on as soon as the brokerage answers (0.6 s minimum, 0.5 s to read the result); simulated orders (`PreviewOrder.simulated`) fill instantly, so they're paced at about 1.9 s each (whole run capped near 30 s). "Show all" skips the pauses but still waits for answers; Reduce Motion shows the list only.
- Portfolio images must be https (validated by the API schema and again in the app by `helpers/safeUrl.ts`).

### Login Auditing
Every login attempt (success or failure) is written to `login_audits` with IP address and user agent.

---

## API Route Map

### Auth — `/auth`
| Method | Path | Auth | Purpose |
|---|---|---|---|
| POST | `/auth/login` | — | Login, returns token pair |
| POST | `/auth/register` | — | Register new account |
| POST | `/auth/refresh` | — | Rotate refresh token |
| POST | `/auth/logout` | Bearer | Revoke refresh token |
| POST | `/auth/request-otp` | Bearer | Send OTP to user |
| POST | `/auth/verify-otp` | Bearer | Verify OTP |
| POST | `/auth/change-password` | Bearer (any scope) | Change password |
| POST | `/auth/forgot-password` | — | Trigger password reset OTP |
| POST | `/auth/reset-password` | — | Complete password reset |
| GET | `/auth/mfa/status` | Bearer | Admin 2FA: required, set up, verified this session, recovery codes left |
| POST | `/auth/mfa/totp/setup` | Bearer (admin roles) | Start authenticator setup (secret + otpauth URI, once) |
| POST | `/auth/mfa/totp/confirm` | Bearer | Turn it on with a code; returns recovery codes once and a 2FA-verified token pair |
| POST | `/auth/mfa/verify` | Bearer | Prove 2FA (code or recovery code); returns a 2FA-verified token pair |
| POST | `/auth/step-up` | Bearer (2FA-verified) | Fresh code → single-use 5-minute `X-Step-Up-Token` |

### Users — `/users`
| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/users/me` | Bearer | Fetch own profile |
| PATCH | `/users/me` | Bearer | Update own profile |
| GET | `/users/me/trading` | Bearer | Live-trading and simulated-trading switches |
| PUT | `/users/me/trading` | Bearer | No longer changes anything: sending a different live-trading value is `403` (site admins set it) |
| DELETE | `/users/me` | Bearer + `{current_password}` | Delete own account (a wrong password counts as a failed sign-in) |

### Portfolios — `/portfolios`
| Method | Path | Auth | Subscription? | Purpose |
|---|---|---|---|---|
| GET | `/portfolios/marketplace` | Bearer | Yes | List joinable portfolios |
| GET | `/portfolios/mine` | Bearer | No | List user's current portfolios |
| GET | `/portfolios/{id}` | Bearer | No | Portfolio detail, plus `min_investment`, the user's own copies (`my_copies`: amount put in, cost of shares held) and `community_invested` (over $50k only, nearest $1,000) |
| GET | `/portfolios/{id}/performance` | Bearer | No | Hypothetical past-year performance vs SPY with its label (404 until computed) |
| POST | `/portfolios/join` | Bearer | Yes | Join a portfolio |
| DELETE | `/portfolios/{id}/leave?membership_id=` | Bearer | No | Delete a portfolio without selling: one copy, or every copy without `membership_id` |

### Rebalances — `/rebalances`
| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/rebalances/pending` | Bearer | List pending rebalance events for user |
| POST | `/rebalances/{id}/confirm` | Bearer | Retired: returns `410 PREVIEW_REQUIRED` (use `/trades/preview`) |
| POST | `/rebalances/{id}/reject` | Bearer | Reject a rebalance |

### Subscriptions — `/subscriptions`
| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/subscriptions/status` | Bearer | Get current subscription (or synthetic lifetime for exempt users) |
| POST | `/subscriptions/verify-apple` | Bearer | Verify Apple IAP transaction and upsert subscription |
| POST | `/subscriptions/verify-google` | Bearer | Verify a Google Play purchase token, record it, then acknowledge it |
| GET | `/subscriptions/account-token` | Bearer | The per-user id passed to the stores at purchase |
| POST | `/subscriptions/cancel` | Bearer | Turn off renewal (cancelled at Google for Google rows) |
| GET | `/subscriptions/plans` | Bearer | Tiers on sale with their portfolio slots |
| GET | `/subscriptions/entitlement` | Bearer | Tier, slots, portfolios used, `over_limit`, pending downgrade |
| POST | `/subscriptions/keep` | Bearer | After a downgrade: keep these portfolios, stop following the rest (nothing sold) |

### Brokerages — `/brokerages`
| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/brokerages/connections` | Bearer | List user's brokerage connections |
| POST | `/brokerages/oauth/initiate` | Bearer | Start OAuth flow for a brokerage |
| POST | `/brokerages/oauth/callback` | Bearer | Complete OAuth flow |
| PATCH | `/brokerages/connections/{id}` | Bearer | Set or clear the account's nickname (`{ nickname }`, ≤40, trimmed) |
| DELETE | `/brokerages/connections/{id}` | Bearer | Disconnect a brokerage |
| GET | `/brokerages/direct/{broker}/consent` | Bearer | The notice to accept before linking a direct login (`enabled` mirrors the flag) |
| POST | `/brokerages/direct/{broker}/link` | Bearer + `X-Device-Key` | Sign in once, list accounts, store the login sealed with the device key |

### Trades — `/trades`
| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/trades/history` | Bearer | Paginated trade history for user (`page_size` ≤ 150; `action`, `status`, `ticker`, date filters) |
| POST | `/trades/preview` | Bearer | Plan a batch (`initial_buy`, `rebalance`, `full_sell` (optionally one account), `add_funds`) and get a single-use token; `withdraw` is refused |
| POST | `/trades/confirm` | Bearer | Confirm a previewed batch and place it |
| GET | `/trades/batches/{id}` | Bearer | Receipt for a batch |

### Admin — `/admin` (role: `admin` or `ultimate_admin`, 2FA-verified session; **step-up** marks routes that also need `X-Step-Up-Token`)
| Method | Path | Min Role | Purpose |
|---|---|---|---|
| GET | `/admin/users` | admin | Paginated user list with subscription (and its store) + portfolio stats (invested = `allocated_amount` of open copies, as in the portfolio lists). Emails masked (`j***@e***.com`); search still matches full emails |
| GET | `/admin/users/{id}` | admin | One account: full email and phone, followed portfolios |
| PATCH | `/admin/users/{id}` | admin, step-up | Update user (role, is_active, subscription_exempt, sim_trading_enabled; `live_trading_enabled` and `reset_mfa` site admins only) |
| DELETE | `/admin/users/{id}` | ultimate_admin, step-up | Soft-delete a user (cancels renewing Google subscriptions first) |
| GET | `/admin/users?deleted=true` | ultimate_admin | Deleted accounts only (privacy requests) |
| GET | `/admin/users/{id}/export` | ultimate_admin, step-up | Everything stored about the user as JSON, secrets left out (phone unsealed); logged in the changelog |
| POST | `/admin/users/{id}/erase` | ultimate_admin, step-up | For a deleted account: replace email/username, clear name, phone, push token, password, data key, brokerage secrets and nicknames, sign-in IPs and user agents, tokens; keep orders, approvals, purchases, the audit chain. Logged |
| GET | `/admin/portfolios` | admin | Paginated portfolio list |
| POST | `/admin/portfolios` | admin | Create a portfolio |
| PATCH | `/admin/portfolios/{id}` | admin | Update portfolio name/description |
| DELETE | `/admin/portfolios/{id}` | admin, step-up | Delete a portfolio nobody has followed (`409` otherwise) |
| PUT | `/admin/portfolios/{id}/holdings` | admin, step-up | Replace all holdings (must sum to 100%) |
| PATCH | `/admin/portfolios/{id}/toggle` | admin | Toggle `is_active` (public/private) |
| DELETE | `/admin/portfolios/{id}/users/{uid}` | admin, step-up | Remove a user from a portfolio |
| GET | `/admin/logs?page=&page_size=` | admin | Server error logs `{ logs, total, page, page_size }` (path, method, status, exception type, redacted frames) |
| GET | `/admin/revenue` | admin | Revenue stats (MRR, total, active subscriptions) |
| GET | `/admin/changelog?page=&page_size=` | admin | Admin action changelog `{ entries, total, page, page_size }` |
| GET | `/admin/users/{id}/billing-history` | admin | Billing events with their store (no transaction or order ids) |
| POST | `/admin/users/{id}/subscription/cancel` | admin, step-up | Cancel the user's subscription (at Google for Google rows; the message says what Apple still needs) |
| GET/PUT | `/admin/settings` | admin | The minimum amount to start a portfolio (`min_investment`, $10–$100,000) |
| GET | `/admin/trades/batches?status=&kind=&problems=&user_id=` | admin | Order batches across users, newest first (username and id, never email) |
| GET | `/admin/trades/batches/{id}` | admin | One batch with its orders, block reasons and trade status (reason codes only, never broker text) |
| GET | `/admin/trades/summary?days=` | admin | Batches by status, problem orders by reason, trades by status (1–90 days) |
| GET | `/admin/system` | admin | Database check, scheduled jobs, feature switches, price provider, headline counts (no secrets) |
| GET | `/admin/brokerages` | admin | Connections per brokerage and the latest 25 links/disconnects (masked last 4, no tokens or account names) |
| GET | `/admin/rebalances?open=` | admin | Portfolio updates, newest first: followers when sent, approved / skipped / no answer, traded, target changes |
| GET | `/admin/subscriptions?status=` | admin | Counts by status and plan, renewing within 7 days, exempt users, purchases list and the latest 25 App Store notices (no transaction ids) |

### Admin congress — `/admin/congress` (role: `admin` or `ultimate_admin`)
| Method | Path | Purpose |
|---|---|---|
| GET | `/admin/congress/status` | Fetch switches, last fetch, open drafts |
| POST | `/admin/congress/fetch` | Start a fetch in the background (202) |
| GET | `/admin/congress/members?search=` | Members with disclosed trades |
| GET | `/admin/congress/groups` | Group trackers (party, chamber, all) |
| POST | `/admin/congress/trackers` | Create a private tracker portfolio and its first draft |
| GET | `/admin/congress/drafts?status=` | Drafts by status |
| GET | `/admin/congress/drafts/{id}` | Draft detail with diff, warnings and method |
| POST | `/admin/congress/drafts/{id}/publish` | Publish (step-up); triggers followers' rebalance |
| POST | `/admin/congress/drafts/{id}/discard` | Discard |

### Admin 13F — `/admin/sec13f` (role: `admin` or `ultimate_admin`)
| Method | Path | Purpose |
|---|---|---|
| GET | `/admin/sec13f/status` | Fetch switch, configuration, last fetch, tracked funds |
| GET | `/admin/sec13f/presets` | Well-known funds and their CIKs |
| POST | `/admin/sec13f/fetch` | Start a 13F fetch in the background (202) |
| POST | `/admin/sec13f/trackers` | Create a private fund tracker (checks the CIK with EDGAR); its draft follows the fetch |

Fund drafts are reviewed through `/admin/congress/drafts`.

### Congress — `/congress`
| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/congress/photos/{bioguide_id}` | — (public-domain images, rate limited) | Member portrait (JPEG) |
| GET | `/tickers/{symbol}/logo` | — (`logo_limiter`) | Company logo (PNG/JPEG/WebP), 404 when there is none |

### Webhooks — `/webhooks`
| Method | Path | Auth | Purpose |
|---|---|---|---|
| POST | `/webhooks/apple` | Apple JWS signature (rate limited) | App Store Server Notifications V2; 400 when the signature doesn't verify |
| POST | `/webhooks/google` | Pub/Sub OIDC token (`webhook_limiter`) | Google Play real-time developer notifications; 401 without a valid token, 503 when Google can't be asked |

### Legal — `/legal` (public HTML, no scripts, strict CSP)
| Method | Path | Purpose |
|---|---|---|
| GET | `/legal/privacy` | Privacy policy (draft for legal review; `COMPANY_LEGAL_NAME`, `PRIVACY_CONTACT_EMAIL`) |
| GET | `/legal/delete-account` | How to delete an account, in the app or by email, and what is kept |

---

## Rate Limiting

slowapi (`middleware/RateLimiters.py`). Counters live in `RATE_LIMIT_STORAGE_URI`: `memory://` is per worker (development); production uses `redis://` so every worker shares them. The client IP comes from `X-Forwarded-For` only when the request comes from one of `TRUSTED_PROXY_IPS` (exact IPs, never `*`). Every route without its own limit gets 100/min per IP. The `*_user_limiter` twins count by user (`user_key` checks the token's signature, falling back to the IP), stacked on the per-IP limit, so one account can't spread calls across IPs. Each 429 logs `rate_limited`.

| Limiter | Limit | Applied to |
|---|---|---|
| `auth_limiter` | 10 req / 15 min per IP | `/auth/login`, `/auth/register`, `/auth/refresh` |
| `otp_limiter` | 5 req / 10 min per IP | `/auth/verify-otp`, `/auth/request-otp`, `/auth/change-password` (+ per user), `DELETE /users/me` (+ per user), `/auth/mfa/totp/setup`, `/auth/mfa/totp/confirm`, `/auth/mfa/verify` (+ per user) |
| `step_up_limiter` | 20 req / 10 min per IP and per user | `/auth/step-up` |
| `password_reset_limiter` | 5 req / hour per IP | `/auth/forgot-password`, `/auth/reset-password` |
| `api_limiter` | 100 req / min per IP | Congress photos, `/webhooks/apple` |
| `admin_limiter` | 200 req / min per IP | Every `/admin/*` route |
| `brokerage_auth_limiter` | 10 req / hour per IP and per user | `/brokerages/oauth/initiate`, `/brokerages/oauth/callback`, `/brokerages/direct/{broker}/link` |
| `preview_limiter` | 60 req / hour per IP and per user | `/trades/preview` (each one fetches live quotes) |
| `trade_limiter` | 20 req / hour per IP and per user | `/trades/confirm` |
| `apple_verify_limiter` | 20 req / hour per IP and per user | `/subscriptions/verify-apple` (calls Apple) |
| `google_verify_limiter` | 20 req / hour per IP and per user | `/subscriptions/verify-google` (calls Google) |
| `webhook_limiter` | 600 req / min per IP | `/webhooks/google` |
| `logo_limiter` | 600 req / min per IP | `/tickers/{symbol}/logo` |

---

## Brokerage Integrations

All integrations implement `IBrokerageAdapter` (see `brokerages/Base.py`). Supported slugs: `robinhood` and `fidelity` (direct, user-present; see Direct connectors), `alpaca`, `schwab`, `webull` (registered, not offered) and `simulated` (`IS_SIMULATED`: offered only to users whose `sim_trading_enabled` an admin turned on; no real money, so the live-trading switch doesn't apply; fills at $100 and holds the account's own filled trades, so what it bought can be sold). The `BrokerageFactory` selects the correct adapter at runtime.

Each adapter must implement:
- `get_auth_url(state)` — returns the OAuth URL
- `exchange_code(code)` — code → token dict (`access_token`, `refresh_token`, `expires_in`, `account_id`)
- `refresh_token(token)` — refreshes using the decrypted refresh token
- `revoke_token(access_token_enc)` — revokes at the brokerage
- `place_order(access_token_enc, ticker, action, quantity)` → `{ broker_order_id, status, filled_price }`
- `get_positions(access_token_enc)` → `[{ ticker, quantity, market_value }]`

Direct adapters have no OAuth (`get_auth_url` and friends refuse); they get the batch's open `DirectSession` in `BrokerageCreds.direct`.

Secrets are decrypted by `build_creds` (app/brokerages/Credentials.py) with the owner's data key and handed to the adapter in a short-lived `BrokerageCreds` (secret fields are excluded from `repr`). Adapters never handle keys or ciphertext; `refresh_token(token)` receives the decrypted refresh token. Monetary values must use `Decimal`, never `float`.
