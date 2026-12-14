# Registration feedback and password recovery

The user wants registered users to be directed to password login, a forgotten
password flow using their QQ mailbox, and sender display name `BinAgent`.
Keep the existing React/TypeScript + FastAPI/PostgreSQL architecture and all
existing account/chat data. Never generate a password for a user.

## Approach

Use a dedicated password-reset code table and endpoints. Sharing registration
codes would make it easier to accidentally allow registration/login to reset a
password; a separate table and HMAC purpose keep the capabilities distinct.
Use the existing database email lock to serialize sends, setup and reset.
Use a dedicated reset form alongside the existing login/registration screen.
Use an SMTP display-name setting while retaining the authenticated 163 address.
These implementation choices are the implementer's defaults; the user chose
the display name `BinAgent` and the recovery behavior.

## Behavior and contracts

- `POST /api/auth/email-code` returns 409 with `该邮箱已有账号，请使用密码登录`
  for an account with a password. It sends no email, even during send cooldown.
  Passwordless accounts may finish their existing registration. Apply quotas
  before returning the account-exists response.
- Registration frontend recognizes 409, switches to password login, preserves
  email, shows the message, and does not show sent/code countdown feedback.
- Login has a `忘记密码？` action. Recovery asks for QQ email, reset code,
  `新密码` and `确认密码`; retain internal 8–128 password validation without
  displaying the numeric limit, matching the existing product preference.
- `POST /api/auth/password/reset-code` accepts EmailInput. A completed account
  receives a purpose-specific reset email. An unknown/passwordless account gets
  404 `该邮箱尚未完成注册，请先注册并设置密码` and no email/account creation.
- `POST /api/auth/password/reset` accepts `{email, code, password}` and returns
  a message. Validate code before hashing, commit quotas/failed attempts, hash
  outside DB locks, then reacquire email lock and recheck the exact code,
  validity and password state. Consume once, change password, revoke all sessions,
  and invalidate any pending registration code in the same transaction.
- On success, expire the caller's cookie, return to normal password login with
  email preserved and success message. Do not auto-login or clear conversations.
- Reset codes: random six digits; HMAC with `password-reset` purpose, email and
  code, never store plaintext; expire after 300 seconds; 5 attempts; 60-second
  resend cooldown; resend invalidates old code; failed mail preserves old code.
- Reset sends use existing email/IP send quotas shared with registration (5/20
  per hour); reset verification uses separate verify scopes (20/60 per hour).
  Quotas include delivery failures/invalid codes and are committed before errors
  and password hashing. Repeated/concurrent use of a valid code wins once.
- Store a fingerprint of the password at reset-code issuance so another password
  change invalidates an outstanding reset code. Recheck this and the digest
  after hashing, including resend while hashing. Concurrent login must not create
  a session using the superseded password (existing final hash check retained).
- Add migration 0004 for `password_reset_codes`; health detects an unmigrated
  database. Cleanup purges expired reset rows using the existing retention policy.
- `SMTP_SENDER_NAME=BinAgent`, header-safe, default `BinAgent`. Both mail types
  use the display name and existing SMTP sender/envelope address. Subjects and
  bodies distinguish registration and password reset; outbox data includes purpose.
  Display name does not hide or replace the actual 163 email address.

## Verification and delivery

Regression tests cover registered-email feedback, reset success and revoked
sessions, code isolation/expiry/attempts/resend/cooldown/failure, password privacy,
hash outside locks, concurrent consumption, migration and header construction.
Frontend tests cover duplicate registration, recovery success, mismatch and
delivery errors without false-success/countdown feedback. Run complete backend
and frontend suites, lint, formatting and production build, plus PostgreSQL checks.
Publish the approved existing main deployment after validation, preserving all
secrets/data and keeping all release artifacts, venv, logs, backups and DB data on
`/root/autodl-tmp/binagent`. Backup before applying additive migration. Verify
public HTTPS and production cookies without sending unsolicited test mail.
