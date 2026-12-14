# Password registration and image ratios

User scope: verify QQ email once, prompt to set a password before entering chat,
then use email + password for normal login. Preserve existing users, sessions and
history; existing users without a password complete the same setup. Only aspect
ratios are requested (not file format selection). External image APIs still do not exist.

Approach: retain the existing OTP route as registration/bootstrap for passwordless
accounts, add password-login and authenticated first-password setup, and gate
protected chat/profile access until setup is complete. This extends the current
sessions without introducing a separate registration-token system. Do not retain
OTP login as a bypass once a password exists. No new usernames or password reset
flow in this change. Passwords: 8–128 characters, no trimming, Argon2id hashes only.
Rate limits cover password attempts including unknown accounts; use a dummy hash
for missing accounts and generic credential failures. Hash work happens outside
DB write locks; recheck password state in a short locked transaction. Initial
password setup rotates the session and invalidates every previous session.

User output gains has_password. Initial email verification yields a restricted
session and frontend password setup screen; /auth/me restores that screen on
reload. Both API and UI enforce setup. Existing authenticated sessions can set
their initial password without losing data. Setting an existing password again
is forbidden. Password-bearing request fields must not be echoed in validation
responses/logs. Keep SMTP .env untouched and all tests in isolated outbox mode.

Ratios: 1:1 (default), 16:9, 9:16, 4:3, 3:4. A composer selector with small ratio
previews updates each conversation's draft. FormData aspect_ratio is validated
and persisted on GenerationJob; job responses and GenerationContext expose it.
Existing jobs migrate to 1:1. A retry client_message_id retains its original
ratio; editing ratio generates a new client_message_id. Display ratio on saved
job cards. No fake image generation, cropping existing images, or promised exact
pixel sizes; adapters must map the ratio to actual supported model dimensions.

Migration 0003 adds nullable users.password_hash and generation_jobs.aspect_ratio
with a 1:1 default/check constraint. SQLite/Postgres upgrade/downgrade tested with
existing users/sessions/conversations. Keep current task branch wzh, push there
without merging main or force. Reference https://pai.video/creation/image read
via public HTTP: unauthenticated page shows verification/password login; actual
creation UI is gated. Browser automation tools are not exposed in this session.

Validation: registration -> mandatory setup -> logout -> password login with no
mailer calls; wrong/unknown passwords, missing setup access, old OTP/session
bypass, concurrent setup, validation redaction, default/invalid/custom ratios,
idempotency/context, UI flow, build/lint and isolated actual HTTP smoke. Independent
review before push and SQLite/Postgres/frontend CI afterwards.
