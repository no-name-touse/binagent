# H3 integration execution plan

1. Add failing API tests for opt-in queuing, replay, input capabilities, ownership
   and per-account outstanding-work limits; implement settings and admission.
2. Add worker tests using a real fake CLI subprocess, including publication,
   timeout, errors, restart recovery and deleted conversations. Implement serial
   claims, Linux singleton lock and bounded CLI execution. Validate full 4K PNGs.
3. Add frontend capability tests. Restrict active H3 to 1:1 and text only; display
   current limitations and preserve existing history/polling behavior.
4. Run complete backend/frontend checks and a fresh independent code review.
   Update integration/operator docs and environment examples.
5. Fetch teammate updates, integrate safely, commit/push main. Stage immutable
   release and disposable PostgreSQL tests. Back up production DB, activate a
   fifth supervised worker on the data disk, preserving original rows and secrets.
6. Run real generation through the worker in an isolated database, verify private
   stored PNG/history plus public health, and record actual evidence.

Execution ledger: user selected only 1:1. Existing checkout is clean except an
unrelated untracked frontend/.vite cache. Existing authorization covers pushing
main and deploying this backend. Use inline execution and one final reviewer.

Completed: API admission, CLI worker, capability UI and documentation implemented.
Reviewer findings fixed with regression tests. Local backend 86 passed (two
platform skips after adding Linux-only descendant cleanup); frontend 22 passed.
Disposable server PostgreSQL suite 87 passed; Linux process-group test separately
passed. Feature commit 2bd71c4 pushed to main; all three CI jobs passed.
Real authenticated API → H3 CLI → private history/PNG smoke passed in 133.4s,
4096×4096, 22,743,089 bytes. Isolated DB removed. Existing GPU experiment finished
on its own; no processes were paused. Production backup, preserved table counts,
data-disk activation, five supervised services and public HTTPS health verified.
