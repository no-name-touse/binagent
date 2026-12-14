# Reference images, output sizes and HTTPS entry

The user requests fixing WeChat registration and connecting the completed H3 image editing / resolution implementation. Existing authorization covers implementation, main push and data-disk deployment.

## Findings and approach

Access logs at 01:34–01:35 show the affected WeChat requests came from `http://zzuabin.com/`. Production correctly trusts only `https://zzuabin.com`. Redirect the public HTTP entry at Nginx and normalize cached HTTP pages before rendering React. Do not weaken Origin validation or accept HTTP credentials.

Use the existing serial CLI worker with model revision `d1bffc12610453f815f56c2454c0b457c440e8e4`, rather than adding another model API service. Send sanitized current-message reference images as repeated `--reference` paths, with explicit `--width` / `--height`. Never read reference paths from clients. Keep four images, 8MiB each. Persist attachment order. Do not implicitly reuse all historical reference images.

My interface choice: five existing aspect ratios, resolution presets 1K / 2K / 4K representing the long edge (1024 / 2048 / 4096 pixels). Defaults stay 4K square, including historical jobs. Show exact dimensions beside the selector. Persist resolution on each job, and validate model/watermark output against its requested dimensions. Keep watermark verification mandatory and byte-preserving.

No GPU is available on this instance. Add an operator pause flag, expose paused status and its explanation to users, keep accepted jobs queued, and never invoke inference while paused. Resume explicitly after GPU provisioning. CPU subprocess/DB/watermark tests do not establish real model inference quality or GPU compatibility.

## Alternatives

Relaxing trusted origins would leave Secure cookies unusable on HTTP. Cropping square output would discard the model's implemented dimensions. Both fail the requested behavior. A separate model HTTP server adds unnecessary lifecycle and authentication work to the existing CLI integration.

## Preservation and verification

Additive migration only; old data and image bytes remain unchanged. Pin a separate model checkout on the data disk to preserve the user's modified original model repository. Back up the production database/configuration before activation. Verify HTTP redirect, HTTPS registration validation without sending mail, private references/history, parameter order, non-square watermark bytes, invalid inputs, migration round trip, and paused queue behavior. Genuine GPU inference remains unverified until GPU access returns.
