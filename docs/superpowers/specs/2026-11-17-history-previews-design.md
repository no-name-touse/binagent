# Fast private history image loading

User reports historical conversation images load slowly on every login.
Observed production: six 4096×4096 PNG outputs total96,092,934bytes, maximum20,232,081;
logs show repeated full200 transfers of10–18MiB. Metadata query took15.1ms. Current
React img uses original URL and HTTP middleware forces no-store.

## Approach

Use an at-most768px-long-edge JPEG preview (quality78, bounded to256KiB) in message
thumbnails for both reference/output attachments. Store it as a separate nullable
deferred binary column in the same private attachment row. Keep original PNG bytes,
watermark proof, dimensions and original open/download URL unchanged. JPEG preview
is only a visual derivative; the existing verified-watermark label refers to the
stored original. Preview is not used as an image-editing reference.

Produce new previews at attachment creation outside expensive inference, and backfill
existing rows using an explicit bounded-memory operator command before activation.
For a historical row still lacking a preview, the endpoint returns a transient
preview without writing on GET. No client-controlled dimensions/paths. No new table.

Both preview and original use private,no-cache,must-revalidate with separate
versioned ETags. Each request authenticates and checks attachment ownership before
conditional304, including logout/session expiry/account switch/deletion. Metadata
and auth endpoints retain no-store. CDN must not cache private images. Explicit
response Cache-Control must survive the global security middleware. Vary Cookie.
Requesting a cached original with matching ETag must not load original binary bytes.

## Alternatives and constraints

Caching originals alone leaves first views transferring tens of megabytes; previews
alone still repeat transfers on return. Public/CDN image caching would bypass private
ownership checks. Combine previews with authenticated browser revalidation instead.
No image deletion/expiry, object storage migration, GPU workload or new visible controls.
Keep code, backups, temporary/cache files and deployments on the server data disk.

## Proof

Test preview content/size/aspect/EXIF removal; original bytes/hash unchanged; foreign,
logged-out, expired and deleted access rejected even with matching ETags;304bodyempty;
metadata remains no-store; backfill idempotent. Full SQLite/PostgreSQL and frontend
tests; production backfill content preservation and transfer-size before/after.
