# Security review: admin web dashboard (`feature/admin-web`)

Covers moving the admin tools out of the mobile app into `admin/`, and the backend changes
that came with it. Date: 2026-12-12.

## What was checked

| Area | How | Result |
|---|---|---|
| Server-side role checks | `tests/integration/test_admin_route_sweep.py` walks every route under `/admin` (41 today) from `app.routes` | Every route: 401 without a token, 403 for the `user` role; site-admin actions 403 for `admin` |
| 2FA gate | `require_admin` on every `/admin*` route; MFA tests | No 2FA set up → `403 MFA_ENROLL_REQUIRED`; not proven this session (or older than 12 h) → `403 MFA_REQUIRED` |
| Step-up | Step-up tests | Missing, reused or other-session tokens → `403 STEP_UP_REQUIRED` |
| Admin response data | `test_admin_data_exposure.py` scans every `/admin` `response_model` for forbidden fields (tokens, hashes, TOTP secrets, step-up tokens, keys, store ids) | None present; billing history no longer returns Apple transaction or Google order ids |
| Change log | Tests for fetch, publish and discard; fail-closed test | Every admin write is logged in the same transaction; a failed log write rolls the action back |
| Mobile app | `tsc`; `expo export` for Android and web; grep of both bundles | Builds; no `/admin/` endpoint strings, admin routes or "Admin dashboard" entry left |
| Admin bundle | `npm run build` → `scripts/check-dist.mjs` | No source maps, no inline scripts or styles, noindex present, no secret-looking strings; only `VITE_API_URL` / `VITE_APP_ENV` |
| Browser storage | ESLint bans `localStorage`, `sessionStorage`, `indexedDB`, `document.cookie`, `dangerouslySetInnerHTML`, `innerHTML`, `insertAdjacentHTML` | Lint clean; tokens are in a module-scoped memory store |
| Secrets in git | Pattern scan of the working tree and all history; this branch's diff | No real secrets. CI hard-codes throwaway test values; a test fixture uses the well-known demo TOTP secret `JBSWY3DPEHPK3PXP` |
| `.gitignore` | `git check-ignore` | `.env*` ignored at the root, in `frontend/` and `admin/` (`.env.example` kept); `admin/dist` and `node_modules` ignored |
| Dependencies | `npm audit`, `pip-audit` (against an environment matching `poetry.lock` exactly) | admin: 0. backend: no known vulnerabilities. mobile: 0 critical, 6 high (see risks) |
| Tests | backend `pytest`, admin `vitest` | 746 and 27 passing |

## What changed

**Backend**
- CORS: allowed origins are exactly `FRONTEND_URL` and `ADMIN_ORIGIN` (localhost dev ports only in development). No wildcards, no credentials, only the methods and headers the apps send. `ADMIN_ORIGIN` must be an exact origin and https in production, or the server refuses to start. Added to `.env.example`.
- Admin 2FA: authenticator app (TOTP) plus 10 one-time recovery codes, required for every `admin` and `ultimate_admin` before any `/admin` route answers. The secret is sealed with the user's data key. Each 30-second code works once. The 2FA proof is stored on the session (refresh-token family) and lasts 12 hours.
- Step-up: `POST /auth/step-up` with a fresh code returns a 5-minute, single-use token bound to user, session and token version. Required for user edit/delete/export/erase/2FA reset, portfolio delete, holdings replace, removing a user from a portfolio, draft publish and subscription cancel.
- Lockout: admin roles lock after 5 failures in 15 minutes (users stay at 10). Wrong authenticator and recovery codes count.
- Rate limits: `/auth/mfa/*` use `otp_limiter` (5 per 10 min, per IP and per user); `/auth/step-up` uses the new `step_up_limiter` (20 per 10 min, per IP and per user); every `/admin/*` route uses `admin_limiter`.
- Data exposure: emails masked in the user list (search still matches full emails), full email and phone only on the new `GET /admin/users/{id}`, no store ids in billing history.
- Audit: the change log fails closed, and now also covers congress/13F Fetch now, draft publish and draft discard.
- Recovery: `python -m scripts.reset_mfa` for a site admin locked out with no other site admin.

**Admin app (`admin/`)**
- Tokens are kept in memory only, so a reload signs out. Sign-out calls `/auth/logout`, which revokes the session on the server. Idle sign-out after 15 minutes, with a warning a minute before.
- Fetch uses `credentials: 'omit'`, `referrerPolicy: 'no-referrer'`, `redirect: 'error'` and a timeout.
- Errors in the UI are the server's 4xx message or a generic message with the request id. Stack traces never reach the browser.
- The QR code is drawn locally as SVG; the secret is not sent to any third party.
- Hosting (`admin/deploy/cloudfront.yml`, `docs/ADMIN_DEPLOY.md`):
  - private S3 bucket behind Origin Access Control, HTTPS only, TLS 1.2+
  - response headers policy: strict CSP (`script-src 'self'`, `connect-src` = the API origin only, `frame-ancestors 'none'`), HSTS, nosniff, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `X-Robots-Tag: noindex`, Permissions-Policy, COOP/CORP
  - optional WAF IP allowlist
- CI job: typecheck, lint, tests, build checks, `npm audit --audit-level=high`.

**Mobile app**: every admin screen, service, model and the Account-tab entry removed. Mobile sign-in is unchanged; an admin signing in on the phone gets a session that `/admin` refuses.

## Changes from the approved plan
- Recovery codes are stored as SHA-256 hashes rather than Argon2id. They are random 80-bit values, so a slow hash adds nothing against guessing.
- The JWT has no `mfa` claim. The 2FA check reads the session row on every admin request instead, which means revoking a session takes effect immediately.
- Dialogs use the native `<dialog>` element instead of Radix, because Radix injects `<style>` tags that the CSP blocks.
- The admin app has its own small fetch client. Only models, `services/api/errors.ts` and `services/api/timestamps.ts` are shared with the mobile app, through the `@shared` alias; ESLint enforces that limit. The mobile client depends on Expo modules.

## Remaining risks
1. **No end-to-end run against a real backend.** The local MySQL database is at `f1a3c5e7b9d2`, behind the new migrations, and the backend tests run on SQLite. Before deploying: `alembic upgrade head`, then walk through the steps in the plan's Verification section.
2. **Mobile npm audit: 6 high.**
   - 4 need an Expo SDK major upgrade: `expo-router` → `query-string` → `decode-uri-component`, and `postcss` via `@expo/metro-config`. CI already allows highs for mobile.
   - 2 (`image-size`, `tar`) are reported as fixable, but `npm audit fix` changed nothing, because the lockfile's dependency tree conflicts.
   - Related: the lockfile from commit `aadabfc` installs a stray `react-native@0.89.0` under `node_modules/react-native/node_modules/`, pulled in by `@react-native/virtualized-lists`. Bundling fails with it present; I moved it aside to verify the build, then put it back. That needs fixing in `frontend/package-lock.json` (pin `@react-native/virtualized-lists` or regenerate the lockfile) before the next release build.
3. **The API's `/admin` routes are reachable from any IP.** The WAF allowlist protects only the static dashboard. Anyone with an admin's password and authenticator could call the API from anywhere.
4. **HSTS `preload` is on** in the template. Once the domain is submitted to the preload list, removing it is slow.
5. **Job error text on the System page.** Congress and 13F fetch errors store exception text (capped at 160 to 300 characters). This text can include source URLs, but it has no credentials: the OpenFIGI key goes in a header.
6. **Trusted Types is not enforced.** It would be optional hardening on top of the lint rules and CSP.
7. **One admin session per tab, in memory.** This is the intended trade-off (no cookies, so no CSRF surface), but every reload means signing in again with a 2FA code.
8. **Local DB password.** During development the local MySQL password appeared once in a test failure in this session's output. It is a local development credential, but rotate it if it is reused anywhere.

## Decisions needed
1. **HSTS preload:** keep it, or remove `Preload` until the whole domain is HTTPS-only?
2. **WAF on the API:** restrict `/admin/*` (and `/auth/mfa/*`, `/auth/step-up`) on the API to the same IP set as the dashboard?
3. **Mobile lockfile:** regenerate `frontend/package-lock.json` to fix the nested `react-native@0.89.0` and the two fixable highs, or wait for the Expo SDK upgrade?
4. **Local Node:** upgrade from 22.16 to at least 22.22. react-router 8's engines field asks for it; CI already uses Node 22.
5. **Existing admins:** at their next dashboard sign-in, every current admin has to set up an authenticator app. Tell them before deploying.
