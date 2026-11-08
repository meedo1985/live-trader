# Fable re-check of the LT6 repair diff (12f25b2..fe262f5), 2026-11-08

Reviewer: Claude Fable 5.1 (claude-fable-5-1), general-purpose subagent, read-only,
no keyed calls. Tests: 53 passed, 2 skipped (Linux-only). Verified by reading: no
double buy on the ambiguous-buy path (intent saved first, cleared only on a final
status); `_settle` errors propagate with the intent kept (safe); testnet-cycle
refused in live before any call or lock, never touches the real state.json.

## Findings

- **LT7-F-1 NON-BLOCKING** trader.py:452-456. `_settle` can return a final no-fill
  (EXPIRED/REJECTED, executedQty 0): pending cleared, no entry, but the code still
  alerts "outcome unknown. New trades paused" (false). Fix: return "flat; buy did not
  fill" when the intent is gone and no entry.
- **LT7-F-2 NON-BLOCKING** trader.py:472-479 -> 512-547 -> 549-553. Balance still lags
  after both reads -> dust qty -> problems -> block + "unprotected dust"; next step
  protects (step 5) but new trades stop until resume. Fail-safe; README "protects the
  fill at once" not always true. Fix: accept and document, or defer without block.
- **LT7-F-3 NON-BLOCKING** trader.py:336-343. No directory fsync after replace; power
  loss can lose the rename (old state back). Double buy still prevented (step 5 runs
  first). Fix: fsync the directory.
- **LT7-F-4 NON-BLOCKING (testnet only)** trader.py:616-643. No try/finally in
  testnet-cycle: an error after the buy can leave testnet BTC or an open OCO; flatten
  right after cancel may sell only part. Fix: try/finally (cancel ours, flatten);
  owner runs `status` after.
- **LT7-F-5 NON-BLOCKING** lock. Without TRADER_HOME in the env, manual commands use
  /opt/live-trader: lock does not exclude the timer and mkdir fails. README says to set
  it (condition b).
- **LT7-F-6 OK** -1006/-1007 byte match sufficient (compact JSON, code first); other
  forms fall back to fail-safe rejection.
- **LT7-F-7 QUESTION** service. Additions should not break python3 urllib/flock/fsync/
  StateDirectory on Ubuntu 24.04; AF_NETLINK not allowed (glibc getaddrinfo falls back).
  Unverified on the server: run one manual start and check the journal (condition a).

Verdict: **GO WITH CONDITIONS**: (a) one manual start under the hardened unit with a
normal step line; (b) TRADER_HOME in /etc/live-trader/env; (c) `status` after
testnet-cycle shows no open orders and no BTC, or fix LT7-F-4.

Adjudication: see ADJUDICATION_FE262F5.md.
