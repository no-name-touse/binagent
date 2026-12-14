# TrustMark integration

The user approved connecting zgb's existing CPU TrustMark Q/BCH_5 tool to the
existing backend generation worker, followed by GitHub submission and deployment.
New images must be watermarked and decoded successfully before publication.
This adds invisible provenance, not visible branding. Old images remain intact.

Use a dedicated data-disk CPU Python environment and invoke the existing tool's
CLI with argument arrays. A bounded, cancellable subprocess per image keeps
Torch out of the web environment; cold startup adds a few seconds per job.
Assign each job a nonzero 61-bit watermark ID durably when claimed; store and
return IDs as decimal strings to avoid JavaScript integer precision loss.

Add nullable watermark_id to generation_jobs, and watermark_id,
watermark_verified (default false), output_sha256 to chat_attachments through
additive migration 0005. No new tables. IDs are unique within each table.
Only successfully marked output attachments have verified=true and metadata.

The tool embeds, saves, reopens and verifies its PNG. Validate its JSON, payload
ID, dimensions, format, byte size and SHA-256. Publish the exact verified PNG
bytes using a decode-only validation path, preserving its sRGB profile. Never
re-encode verified bytes or trust a hash of an intermediate image. Normal user
uploads keep existing decoding, metadata stripping and limits. Publication
checks the reserved job ID, proof/byte hash and result count in a short transaction.
Failures never publish unmarked originals; retries retain their reserved IDs.

Frontend shows a small verified invisible-watermark label for marked outputs.
History, download and owner checks keep the existing interfaces. Capability API
reports whether new generation is configured to use watermarking.

Prepare weights on the data disk with zgb's pinned SHA-256 checks. Test real H3
4K imagery with the actual CPU watermark tool and final stored bytes in an
isolated database. Preserve production records/SMTP/tunnel; back up the database,
stop the generation worker during migration/release activation, and roll back
code/config on failure. Older attachments receive null IDs/hash and false status.
