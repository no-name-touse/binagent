# H3 generation integration

Connect the existing authenticated chat API to the user's installed `h3_engine generate`
CLI on the data disk. The CLI has no HTTP server, reference-image or size arguments.
The user chose only 1:1, retaining the full 4096×4096 output. Prompt enhancement,
reference understanding and watermarking remain separate future integrations.

New text requests enter a durable database queue when H3 is enabled. Existing
awaiting_service messages remain untouched. A separate Linux worker serializes
GPU work under a data-disk flock, checks external GPU usage, claims jobs in short
transactions and publishes private output through the existing history API.
Each account may have at most three outstanding jobs. No web process loads model weights.

The worker uses fixed operator-configured executable/repository/model paths and
argument arrays, isolated data-disk temporary directories, process groups and a
bounded timeout. Interrupted processing jobs fail on restart; queued jobs survive.
Raw process errors/prompts are not returned to clients. Output PNGs are validated
with a separate 64 MiB bound so original 4K pixels need not be resized; reference
upload limits remain 8 MiB. Unsupported input is rejected without saving a partial turn.

Deploy using the current data-disk release/supervisor/database/tunnel configuration,
preserve SMTP and all existing data, test against disposable PostgreSQL first,
then perform a real inference using an isolated smoke-test database.
