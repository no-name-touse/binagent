# Password Recovery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement task-by-task.

**Goal:** Explain existing-account registration correctly, support email password recovery, and display BinAgent as sender.
**Architecture:** Separate reset code persistence and purpose; existing email-row lock serializes all password changes; isolated recovery form uses existing API helper.
**Tech Stack:** React/TypeScript, FastAPI, SQLAlchemy, Alembic, PostgreSQL/SQLite.
**Spec:** docs/superpowers/specs/2026-11-16-password-recovery-design.md

## Global Constraints

- Preserve QQ-only signup, user-chosen passwords and existing user/chat/image data.
- Password policy remains internally 8–128; UI only says to set a password.
- Sender name BinAgent; existing SMTP mailbox and credentials unchanged.
- Code lifetime 300s, attempts5, cooldown60s; email/IP send quota5/20 per hour shared across purposes.
- Hash after quota commit, outside DB locks; reset atomically revokes all sessions.
- Deploy artifacts/data only under /root/autodl-tmp/binagent; keep public HTTPS security.

## Review Focus

- Resend or another password change during hashing must invalidate stale reset submission.
- A registration code must never work as a recovery code, including identical digits.
- Repeated unknown/existing account submissions must commit quota counters.
- User leaves recovery or changes email during a request: no stale success or lost login email.
- Migration must work on populated production DB; rollback must retain original users and service.

### Task 1: Auth backend and recovery persistence

**Files:** backend/app/{auth.py,models.py,schemas.py,security.py,main.py,cli.py}; backend/app/password_recovery.py; backend/migrations/versions/0004_password_recovery.py; backend/tests/{test_auth.py,test_passwords.py,test_password_recovery.py,test_cleanup.py,test_foundation.py}.
**Interfaces:** reset router prefix `/api/auth/password`; reset-code EmailInput; reset PasswordResetInput(LoginInput + password SecretStr 8–128); mail state.reset_mailer(settings,email,code).

- [x] Write behavioral tests asserting 409/no mail for configured signup and full reset success, session revocation, preserved account/conversation, isolation and invalid code cases; verify RED.
- [x] Add PasswordResetCode model/migration and purpose HMAC; implement send and reset endpoints using lock_email, rate_pair and two-phase hash/recheck; adjust signup feedback, health and cleanup.
- [x] Run complete pytest, SQLite migration round trip and ruff; commit task1.

### Task 2: Mail identity and distinct message purposes

**Files:** backend/app/{config.py,mail.py,main.py}; backend/tests/test_mail.py; backend/.env.example; docs/api.md; README.md.
**Interfaces:** Settings.smtp_sender_name defaults BinAgent; send_reset_code(settings,email,code); send_code retains existing three-argument contract.

- [x] Test constructed messages and outbox purposes/subjects; reject header injection; verify RED.
- [x] Construct named From header, explicit bare envelope sender and purpose-specific mail bodies, retaining SSL/STARTTLS authentication and existing SMTP config.
- [x] Run complete backend tests and formatting; commit task2.

### Task 3: Frontend registration feedback and recovery

**Files:** frontend/src/{App.tsx,App.test.tsx}; frontend/src/auth/{PasswordReset.tsx,auth.css}; docs/api.md; docs/verification.md.
**Interfaces:** PasswordReset initialEmail and onBack(email,message?) callback; reset-code POST, reset POST; no automatic login on reset.

- [x] Add tests for existing-email409 switches to login, forgot-password flow with confirmed password, mismatch and mail errors; verify RED.
- [x] Add recovery UI using existing field styles/API helper; preserve email and clear secrets on back/success. Use registered-email conflict message with no fake sent notice.
- [x] Run full frontend suite, build and formatting plus complete backend checks; commit task3.

### Task 4: Review and release

- [x] Fresh review against spec/plan; fix significant findings with regression tests.
- [x] Run backend suite against disposable PostgreSQL DB on data disk; verify migration against original schema and production settings without touching live user data.
- [x] Publish to existing main repository, backup live database, deploy additive release on data disk, migrate and restart backend/web only. Preserve cloudflared, secrets and DB.
- [x] Verify actual HTTPS page/assets/health/new routes and secure cookies, with no real test mail sent; update operations documentation.
