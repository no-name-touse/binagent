# BinAgent Auth Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Deliver a runnable TypeScript frontend and Python backend with QQ email-code login, persistent user profiles, and team integration documentation on `wzh`.

**Architecture:** Same-origin React client calls FastAPI; SQLAlchemy models and Alembic migrations support SQLite development and PostgreSQL deployment. Opaque database sessions use HttpOnly cookies. External inference remains a documented integration boundary.

**Tech Stack:** React, TypeScript, Vite, Vitest, FastAPI, SQLAlchemy, Alembic, pytest, PostgreSQL.

**Spec:** `docs/superpowers/specs/2026-11-16-auth-foundation-design.md` (approved 2026-11-16).

## Global Constraints

- Frontend TypeScript; QQ email verification codes; first successful login creates the account.
- Codes: 6 digits, 5 minutes, 60-second resend interval, 5 verification attempts.
- Sessions: 7 days, hashed tokens in database, HttpOnly and SameSite=Lax cookies; Secure in production.
- Production rejects missing/default secrets and development mail delivery.
- No model inference dependencies, fabricated image responses, secrets, local mail or database files in Git.
- Work and push only on existing `wzh`; never merge `main`.

## Review Focus

- Concurrent first-login and code consumption must yield one successful consumption and one account.
- Failed mail delivery must preserve the preceding valid code and retain abuse counters.
- Missing/untrusted Origin and spoofed forwarding headers must not bypass protections.
- Persistent cooldowns and attempt limits must survive service recreation.
- Network failures and expired sessions must give actionable frontend errors without losing form usability.

### Task 1: Database and application foundation

**Files:** `backend/pyproject.toml`, `backend/app/config.py`, `backend/app/db.py`, `backend/app/models.py`, `backend/app/main.py`, `backend/alembic.ini`, `backend/migrations/`, `backend/tests/conftest.py`, `backend/tests/test_foundation.py`, `.gitignore`.

**Interfaces:** Produces `Settings`, `create_app(settings) -> FastAPI`, `app.state.engine`, SQLAlchemy models `User`, `EmailCode`, `AuthSession`, `RateLimit`; `/api/health`.

- [x] Write tests asserting healthy migrated database, readiness failure without tables, and rejected unsafe production settings.
- [x] Run `python -m pytest tests/test_foundation.py -q` in backend; observe missing implementation.
- [x] Implement settings, engine configuration, models and initial explicit migration; install into local virtualenv.
- [x] Run foundation tests and Alembic upgrade/downgrade/upgrade; expect success.
- [x] Commit foundation.

### Task 2: Authentication and user profiles

**Files:** `backend/app/auth.py`, `backend/app/mail.py`, `backend/app/schemas.py`, `backend/app/security.py`, `backend/app/cli.py`, `backend/tests/test_auth.py`.

**Interfaces:** Consumes Task 1 engine/settings/models. Produces POST `/api/auth/email-code`, POST `/api/auth/login`, GET `/api/auth/me`, POST `/api/auth/logout`, PATCH `/api/users/me`. Errors use `{detail: string}`. Login/me/profile responses use `{id,email,nickname,created_at,updated_at,last_login_at}`; code-send returns `{message,retry_after_seconds}`.

- [x] Write API integration tests: outbox login, normalization, rejects non-QQ, wrong/expired codes, five-attempt exhaustion, resend, SMTP failure, persistent email/IP quotas, concurrent consumption/registration, profile isolation, expired/revoked cookies, Origin enforcement and forwarded IP spoofing.
- [x] Run auth tests before routes exist; expect failing HTTP status assertions.
- [x] Implement database-serialized code operations, HMAC code digests, SMTP/local-outbox delivery, persistent counters, session cookies, user APIs and cleanup CLI.
- [x] Run complete backend suite; expect all passing for SQLite and PostgreSQL when supplied via `TEST_DATABASE_URL`.
- [x] Commit backend authentication.

### Task 3: TypeScript frontend

**Files:** `frontend/package.json`, lockfile, TS/Vite config, `frontend/src/api.ts`, `frontend/src/App.tsx`, `frontend/src/styles.css`, `frontend/src/main.tsx`, `frontend/src/App.test.tsx`, `frontend/index.html`.

**Interfaces:** Consumes Task 2 JSON contracts using relative `/api`; Vite proxies to `127.0.0.1:8000`. Produces login and authenticated account workspace.

- [x] Write UI tests for initial identity restore, sending/verification, profile update/logout, expired sessions and recoverable server/network errors.
- [x] Run `npm test -- --run`; observe missing UI implementation.
- [x] Implement Chinese responsive login/workspace, resend timer, typed client and accessible form feedback. No image-generation controls pretending to work.
- [x] Run frontend tests and `npm run build`; expect passing tests, TypeScript and production bundle.
- [x] Commit frontend.

### Task 4: Team handoff and whole-stack verification

**Files:** `README.md`, `docs/api.md`, `docs/collaboration.md`, `backend/.env.example`, `compose.yaml`, `.github/workflows/ci.yml`.

**Interfaces:** Documents existing APIs; database service and CI run the same migrations/tests. No new inference API is invented.

- [x] Write concise Windows/Linux setup, SMTP and outbox instructions, production same-origin deployment, migrations, cleanup, collaborator module ownership and external-model contract checklist.
- [x] Configure PostgreSQL CI service; run migrations and backend suite, frontend tests/build.
- [x] Run actual local servers and HTTP cookie-login smoke flow using outbox, update profile, restart backend, verify persisted identity and logout.
- [x] Obtain independent branch review; reproduce and fix important issues with regression tests.
- [x] Check no sensitive/untracked generated files staged, run final tests and build, commit, fetch and push `wzh` without force; verify remote SHA.

## Execution decisions

The user explicitly authorized execution after approving the design. Execute inline without an additional approval round. The freshly cloned checkout on `wzh` contains only this task and is already separate from other projects; reuse it rather than create an additional worktree. Windows-native commands and a local progress ledger replace shell-only helper scripts.
