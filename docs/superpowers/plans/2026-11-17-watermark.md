# Watermark Integration Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans inline, with one final independent review.

**Goal:** Every new production output receives a verified invisible TrustMark watermark.
**Architecture:** Existing serial worker invokes zgb's CPU CLI in a separate environment,
then publishes unchanged verified PNG bytes and provenance metadata.
**Tech Stack:** FastAPI, SQLAlchemy, Alembic, PostgreSQL/SQLite, React/TS, CPU TrustMark.
**Spec:** docs/superpowers/specs/2026-11-17-watermark-design.md

## Global Constraints

- Preserve full4096×4096 PNG, private owner checks and existing image limits.
- Data disk only for new environment, weights, temp, cache and logs.
- Do not install Torch into the web environment or change unrelated model jobs.
- Keep old records intact; migration0005 adds columns, not tables.
- No redundant approvals: user approved the preceding concrete integration proposal.

## Review Focus

- Stored bytes/hash must match the watermark tool's verified output exactly.
- Verification failure, timeout or cancellation must not publish an unmarked image.
- Stable 61-bit IDs must survive restart/retry and remain strings in JSON.
- Old attachments and idempotent publication must remain valid after migration.
- Long CPU work must not hold DB locks or expose subprocess errors/credentials.

## Tasks

- [x] Write failing publication/metadata/claim tests. Implement migration0005,
  typed proof, decode-only verified-PNG validation and publication checks.
- [x] Write subprocess tests for real CLI contract, altered/missing/wrong-ID
  outputs, timeout/cancellation and failure-without-publication. Implement bounded
  process runner, watermark adapter/config and worker integration.
- [x] Test UI verified label and update capability/API/integration docs/env example.
- [x] Run complete checks and one independent review; fix material issues.
- [x] Fetch/preserve teammate changes, commit/push main. Prepare dedicated CPU
  environment and checked weights on data disk, run real4K watermark tests.
- [x] Stage and test disposable PostgreSQL; exercise actual CLI and final saved
  bytes/decode. Back up production, activate migration/release/config, verify public
  health, old data, supervised worker and database backup; record evidence.

Ledger: current main a809a3c matches GitHub. Only unrelated frontend/.vite cache
is untracked. zgb branch is already an ancestor of main; preserve its tool.

Completed: local102 tests passed (2 platform skips); frontend23 passed; server
disposable PostgreSQL104 passed; original zgb4 tests passed with checked weights.
Independent review found no required fixes; added cancellation coverage.
Feature e06339e pushed to main, CI43911423708 all green. Actual preserved H3 4K
image passed CPU tool and final stored-byte independent decode/hash checks in
16.8s including independent decode. Isolated DB removed. Production backup,
migration0005, unchanged existing row counts/image bytes, five supervised
services and public health200 verified. New environment/weights/temp/cache on
data disk; no Torch in web venv. No new tables, no old image modifications.
