# Security

## 1. Threat model summary

Context: internal tool for a single team, run on a development VDI and reachable over the corporate network. Users
sign in with an `@pfizer.com` email and a password; there is one Admin account. Data is operational and
non-confidential (A-33). Local password sign-in remains in scope for this release; SSO and MFA are out of scope.
The design focuses on **traceability, integrity, availability and safe
defaults**.

| Threat | Control | Residual risk |
|---|---|---|
| Impersonation | Email + password sign-in; Argon2id hashes; audit of every sign-in, failure, lockout and account change; self-review blocked; client IP recorded directly (no proxy) | Low once signed in. Self-registration has no email verification: the Admin must confirm each pending registration before activating it. |
| Password guessing | Lockout for 30 minutes after 10 failures per account (configurable); additional throttle after 60 failures from one client IP in 15 minutes; minimum 12 characters; password must differ from the email | Distributed guessing remains possible. Sign-in messages continue to distinguish account and password failures per the existing development decision. |
| Password interception (HTTP) | No certificate is available in development: passwords cross the network in plain text. Users are told not to reuse their Pfizer network password | **Accepted for development only.** Production must use HTTPS. |
| Stolen database file or credentials | Passwords stored only as salted Argon2id hashes (`user_credentials`); NTFS ACLs on `.env`, `archive`, `backups`, and SQLite `.db` files | An attacker with database access can read operational data; an attacker with a database copy can attempt offline cracking of weak passwords. |
| Known or default Admin password | **Production:** none; `create-admin` / `reset-admin-password` issue random one-time passwords (forced change at first sign-in). **Development:** `seed-dev-admin` creates `admin` / `admin` with forced change at first sign-in (only `seed-demo` keeps `admin` / `admin` and creates the four `demo.*@pfizer.com` accounts with `Demo-Pass-123` ready without forced change); dev seeders refuse in production | Medium in development, low in production. |
| Privilege escalation | Admin-only permissions are granted only to the Admin role; the role can't be requested at registration or assigned through any screen; the Admin can't change their own status or role | Low. |
| Unauthenticated network read access | Every page and API requires sign-in; optional `ALLOWED_CLIENT_NETWORKS` CIDR allowlist; bind Uvicorn to the corporate address only | Anyone on an allowed network can reach the sign-in page. |
| SQL injection | SQLAlchemy Core/ORM with bound parameters only; sort/filter fields whitelisted; no string-built SQL from user input | Low |
| XSS | Jinja2 autoescape on; no `|safe` on user data; CSP `default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'` (inline styles are required by the bundled chart tooltip); chart and form data passed as escaped JSON in `<script type="application/json">` blocks; dynamic form rows built with DOM APIs (`textContent`), never `innerHTML` | Low |
| CSRF | Synchronizer token stored in signed session; required on all unsafe methods including sign-in, registration, password change and sign-out (form field or `X-CSRF-Token`); `SameSite=Lax` cookies | Low |
| CORS | No CORS middleware → cross-origin browser calls blocked by default | Low |
| Clickjacking | `X-Frame-Options: DENY`, CSP `frame-ancestors 'none'` | Low |
| Duplicate submissions | Mandatory one-time form tokens on create forms; optional `Idempotency-Key` on API writes; optimistic concurrency; unique constraints | Low |
| Lost updates | `version` columns → 409 | Low |
| Large payload DoS | Body size limit 1 MiB (enforced for both `Content-Length` and chunked/streaming bodies); pagination caps; report date-range cap | Low |
| Data loss | Single-file SQLite online backup (includes audit history); retention; restore takes a pre-restore backup | Host disk failure → copy `backups/` to another location (documented). |
| Information leakage | Production mode: generic error pages with request id; stack traces only in logs; logs exclude form bodies; passwords never logged, audited or echoed into retry pages | Low |
| Supply chain | Pinned versions; licenses reviewed ([open-source-dependencies.md](./open-source-dependencies.md)); AI-prohibition scanner; vendored static assets with recorded versions; no CDN at runtime (Swagger UI disabled) | Low |

## 2. Cookies and session

- Starlette `SessionMiddleware` (itsdangerous-signed), cookie `dt_session`: `HttpOnly`, `SameSite=Lax`,
  `Secure` when `APP_ENV=production`, a 12-hour maximum age and a 60-minute inactivity timeout. Sign-in redirects
  with `?reason=expired` display `"Your session expired"` on `/login`.
- Contents: `user_id`, `session_version`, `csrf_token`, session start time and last-activity time. No secrets, no passwords.
- Signing in clears the old session and issues a new CSRF token. Each request checks that the account is still active
  and that `session_version` matches `user_credentials.session_version`; a password change or reset, lockout,
  deactivation or rejection bumps the version and ends every other session.
- `SESSION_SECRET` (≥ 32 random bytes) is set in `.env` (copied from `.env.example`). Production mode refuses to
  start with a missing, short or placeholder secret.
- `LOGIN_IP_FAILURE_LIMIT` / `LOGIN_IP_WINDOW_MINUTES` configure the IP failure window. The database stores only a
  keyed hash of the client IP, not the address itself. `SESSION_IDLE_TIMEOUT_MINUTES` configures inactivity expiry.
- One-time form tokens (`form_submission_tokens`) are required for entry, onboarding, follow-up and RAID creation
  forms and reject a second submission; the browser also disables submit buttons after the first click.

## 3. Password handling

- Hashing: Argon2id via `argon2-cffi` with the library's default parameters; hashes are upgraded automatically at the
  next sign-in if the parameters change. Unknown accounts still incur a comparable hash-verification cost.
- Rules: 12–128 characters, not equal to the email, and different from the current password when changing it.
- Temporary passwords (Admin reset, `create-user`, `create-admin`, `reset-admin-password`) are 16 random URL-safe
  characters, shown once, and force a change at the next sign-in. They're never stored in plain text or logged.
- The explicit development bootstrap (`seed-dev-admin`) uses `admin` / `admin` only under `APP_ENV=development` and
  forces a change at first sign-in. It is Argon2id-hashed, audited as `development_admin_seeded`, idempotent, never overwrites an existing password, and refuses to run in production.
- A production Admin is created by an authorized host operator running `create-admin`; startup remains in restricted
  bootstrap mode long enough for that Admin to use `/login` and `/account/password`, while every other page and API remains blocked until the one-time password is changed.
- Passwords are never written to audit records, request logs or the "Change not saved" retry page.
- Azure AD migration: keep `users` as the profile table and link each profile to its Azure AD object ID (not only the
  email, which can change); then retire `user_credentials` and the password pages.

## 4. Headers

`Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
`Referrer-Policy: same-origin`, `Cache-Control: no-store` on HTML responses with user data.

## 5. Logging and audit

Key=value logs to the console: timestamp, level, request id, method, path, status, duration, plus warnings and
exceptions with the request id. Never logged: request bodies, cookies, session contents, passwords, free-text fields.
Audit rows exclude passwords, tokens and CSRF values. Request activity older than 30 days is exported to `ARCHIVE_DIR`
and removed; change and account history is permanent and append-only.

## 6. Database file and credential protection

- Keep `.env`, `archive`, `backups`, and SQLite `.db` files outside sync folders. Recommended NTFS ACL: application host
  user Full Control, remove broad `Users` write access (`icacls` commands in the admin guide).
- WAL files (`data.db-wal`, `data.db-shm`) must be kept with `data.db`; backups use SQLite's online
  backup API, never a raw file copy while running.

## 7. Network

Uvicorn serves HTTP directly. Bind it to the corporate address (not `0.0.0.0`) so the WorkSpaces management network
isn't exposed, keep `--no-proxy-headers` so clients can't spoof their address, and set `ALLOWED_CLIENT_NETWORKS`.
On the development VDI, Windows Firewall is disabled by Group Policy; reachability from other VDIs depends on AWS
security groups, network ACLs and corporate segmentation (see the README).

## 8. Policy notice

This development setup uses application-managed passwords over plain HTTP by stakeholder decision, pending Azure AD
and HTTPS in production. Before wider use, confirm with IT/security that this interim design and its
non-confidential data scope meet organizational policy. Publication or redistribution is subject to the owning
organization's policies.

## 9. Security review checklist

Reviewed for this release: SQL is built only with SQLAlchemy expressions and bound parameters (sort fields are
whitelisted); `|safe` is used only for escaped JSON script blocks and trusted macro attributes; every unsafe route
verifies CSRF; every page route calls `Access`; admin-only permissions can't be granted to other roles; no default
credentials exist in production; passwords are hashed with Argon2id and never logged; dependency licenses reviewed; AI-prohibition
scan clean. Automated evidence: `tests/integration/test_auth.py`, `tests/integration/test_pages.py`,
`test_platform.py::test_admin_user_role_and_settings_management`, `tests/e2e/test_browser_*.py` (no CSP violations).
