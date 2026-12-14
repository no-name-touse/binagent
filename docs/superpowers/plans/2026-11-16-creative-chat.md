# Creative Chat Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans inline; independent final review.

**Goal:** Login opens a persisted multimodal creation conversation; no simulated AI output.
**Architecture:** Existing account/session backend gains conversation/message/attachment/job tables. A React chat workspace uses authenticated APIs; internal generation contracts let future worker integrations publish real image results.
**Tech Stack:** Existing React/TypeScript/Vite + FastAPI/SQLAlchemy/Alembic; Pillow and python-multipart.
**Spec:** `docs/superpowers/specs/2026-11-16-creative-chat-design.md`.

## Global Constraints

- Keep wzh, SMTP .env and existing account data; do not merge main.
- At most 4 images/message, 8 MiB/image, 25MP/image, 6000 characters/message; validate decoded image bytes.
- Empty text allowed only with reference images. No AI text/images fabricated when services unavailable.
- Owner-only APIs, Origin checks and early request-size/auth checks, transaction-scoped data operations.
- Same-origin authenticated resources, repeatable migrations for SQLite/PostgreSQL, unique message idempotency keys.

## Review Focus

- Reload/network retries and concurrent sends must not duplicate message groups or reorder them.
- Foreign-user IDs and resource URLs must never disclose another user's images/history.
- Malformed/oversized image batches must not partially save messages or exhaust parser memory.
- Switching conversations during requests must not mix messages/drafts/results.
- Pending service status must be honest; later result publication must render real images and remain idempotent.

### Task 1: Persisted conversations and images

Files: `backend/app/chat/`, models, settings, `migrations/versions/0002_chat.py`, `tests/test_chat.py`.
Produces `/api/conversations`, `/api/conversations/{id}`, `/messages`, `/api/attachments/{id}`, `/api/generation/jobs/{id}`. Message has id, sequence, role, text, created_at, attachments and optional job. Pages use before sequence/offset and bounded limits.

- [x] Add failing backend tests for owners, text/image submissions, image validation, limits, stable pagination, idempotent/concurrent sends and request authentication.
- [x] Run tests RED before adding route/model implementation.
- [x] Implement models, explicit migration, bounded upload handling, owner checks and atomic message/job saving.
- [x] Run full SQLite suite, migrations and lint; commit.

### Task 2: Future generation contract

Files: `backend/app/chat/pipeline.py`, `tests/test_pipeline.py`, docs.
Consumes task/user/conversation records; produces `load_context(engine, job_id)`, `set_job_state(...)`, `publish_result(engine, job_id, text, images, enhanced_prompt)` for trusted internal adapters. Context excludes later turns; publish only real validated images, no network calls. Failed jobs can be examined via query; successful publication idempotent.

- [x] Write/run failing tests for context isolation, earlier turns/images, truthful unavailable state, output validation and atomic/idempotent result publication.
- [x] Implement typed contracts and internal helpers, transaction-safe transitions without holding locks across network/model calls.
- [x] Run backend suite, commit.

### Task 3: Conversation-first frontend

Files: `frontend/src/chat/`, shared components, App/account extraction, API types/client, tests and styles.
Consumes Task 1/2 responses. Produces recent conversation navigation, welcome/composer, attach preview/remove, persisted turns, job/result cards, account secondary view, mobile navigation.

- [x] Update login tests to assert chat landing; add chat interaction tests and run RED.
- [x] Implement component boundaries, FormData client, Chinese accessible interaction, IME-safe keyboard, stale-request suppression and safe polling.
- [x] Run tests, typecheck/build, formatter and audit; commit.

### Task 4: Handoff, runtime, review and push

- [x] Update API/team docs, storage/image-input limitations and generation worker sample usage.
- [x] Run actual HTTP upload/history/download/result fixture flow using isolated outbox settings without real SMTP send.
- [x] Independent review; reproduce/fix important findings; final whole suite.
- [x] Apply migration to local database without destroying users; restart backend, preserve session, verify health.
- [x] Push wzh without force; wait for SQLite/PostgreSQL/frontend CI, resolve failures and verify remote SHA. Code head a9b3aea passed run 43826227021.

Execution authorized by the user's selection of the precise scope. Reuse current task checkout and run inline. Scratch ledger: `.superpowers/creative-chat/progress.md`.
