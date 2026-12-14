# History preview optimization plan

**Spec:** `docs/superpowers/specs/2026-11-17-history-previews-design.md`.
**Goal:** Stop retransferring full4K images for ordinary history views.
**Architecture:** Existing private attachment rows/API, persisted JPEG derivatives,
authenticated conditional GET, React original download links.

- [x] Write failing tests for small preview plus original preservation, conditional GET after auth/ownership/logout/deletion, expired sessions, metadata no-store and idempotent backfill. Add frontend thumbnail/link assertion.
- [x] Add migration0007 preview_data nullable/deferred column; bounded preview helper and one-row-at-a-time CLI backfill with commit per row and byte-preserving originals.
- [x] Build previews during attach; add preview_url metadata/private route; original and preview versioned ETags returned only after ownership checks. Use Cache-Control setdefault in middleware.
- [x] Change history img source to preview_url with legacy fallback; original open/download remains originalURL, async decode and known aspect ratio.
- [x] Run all local tests/lint/build, independent review, commit/pushmain.
- [x] Stage data-disk release and full disposablePostgreSQL tests; back upproduction; stopappworker during migration/backfill; confirm original counts/hashes/jobstates unchanged; activate and verify publichealth, services, image-size improvement and GitHubCI.
