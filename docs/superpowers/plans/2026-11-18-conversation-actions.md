# Conversation actions

- Persist pinned state and whether a title was customized via additive migration 0008. List pinned conversations first, with recent activity sorting within both groups.
- Add owner-only `PATCH /api/conversations/{id}` for a trimmed 1–80 character title and/or a strict boolean pin. Keep custom titles on the first message. Validate ownership, pagination and persistence through API tests.
- Add an always-visible actions button in the sidebar with pin/unpin, rename, and the existing delete confirmation. Test the browser flow with titles, order and PATCH payloads.
- Build and test against the actual server source snapshot so the existing queue and prompt-enhancement changes are preserved. Back up the database, apply the additive migration, and verify the authenticated routes in an isolated database before the rollout. Verify the deployed frontend and health afterward.
