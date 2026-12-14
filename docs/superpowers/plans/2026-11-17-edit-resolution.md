# Edit and resolution integration plan

**Goal:** Repair HTTP entry and connect existing reference/dimension H3 CLI features.
**Spec:** `docs/superpowers/specs/2026-11-17-edit-resolution-design.md`.
**Architecture:** Existing FastAPI/PostgreSQL queue and serial CPU-supervised CLI subprocesses; existing TypeScript composer.

## Tasks

- [x] Add failing integration tests for reference image persistence/order, dimension presets, invalid resolution, paused queue and non-square verified watermark publication; run them to confirm failure.
- [x] Add shared dimension preset mapping, job resolution and attachment position columns via migration 0006. Modify form parsing, capabilities and serialization while keeping 4K defaults.
- [x] Extend CLI adapter keyword arguments `references`, `width`, `height`, write private temporary image files, validate requested dimensions, and extend watermark size validation. Worker loads only current job references in persisted order and releases DB before subprocess work.
- [x] Extend TypeScript draft, selector, form data and image settings display. Test real form selection/submission and a public HTTP-to-HTTPS entry helper, then build.
- [x] Run full backend and frontend suites plus lint/type/build checks; review changes for unsafe path input, idempotency, old-job compatibility, cancellation and altered watermark size.
- [x] Commit/push main. Stage pinned model in a separate data-disk directory and app release; run full disposable PostgreSQL tests and real CPU watermark smoke with non-square fixtures.
- [x] Back up and activate additive migration, preserve existing record counts/hashes, enable GPU pause, configure canonical HTTPS redirect, verify public HTTP/HTTPS and five services. Report real inference limitation clearly.
