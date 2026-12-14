# Password registration and ratio plan

Execute inline in the existing task-only wzh checkout; base e4cc6c1. User has
authorized implementation and selected ratios only. Preserve .env and local data.

1. Backend account flow (models, schemas, auth.py, security.py, new passwords.py,
   migration 0003, tests/test_passwords.py): write failing tests for restricted OTP
   session, setup + rotation, password login, generic failures/rate limit, OTP
   bypass and concurrency. Argon2 hash outside locks, compare latest state inside
   transaction; shared current_user(require_password=True), me/setup opt out.
   Update test login helper to complete initial setup and existing auth expectations.
2. Ratio persistence (chat routes/service/pipeline and 0003): test multipart ratio
   validation, default1:1, retry retains original, context exposes ratio. Add
   aspect_ratio to save_turn and GenerationContext, API/job output. No generation.
3. Frontend (App, new auth/PasswordSetup, API user types, Composer/types/job cards):
   RED tests for default password login without email code, registration/setup
   before chat, restore mandatory setup, ratio selection transmitted with draft.
   Implement modes + password confirmation, visible submit errors, accessible
   ratio selector, preserved per-chat drafts. Keep account settings text accurate.
4. Update migration tests and HTTP smoke (register/setup/password/restart/chat
   ratio), docs and team API contract. Full pytest, ruff, frontend tests/build/
   formatter/audit. Independent final review; fix important issues with regression
   tests. Upgrade local DB with counts intact; restart, health. Commit and push
   wzh; await current-commit SQLite/Postgres/frontend CI and verify remote SHA.

Review focus: passwordless sessions cannot use chat, OTP cannot bypass set
password, concurrent setup wins once, hashes/secrets never returned/logged,
unknown-account login costs bounded and rate-limited; ratio survives reload,
context and retries, old migrations preserve data.
