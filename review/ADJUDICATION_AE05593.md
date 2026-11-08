# Adjudication of the final pre-live checks of ae05593 (2026-11-08)

Records: FABLE_CHECK_AE05593.md, SECURITY_AUDIT_AE05593.md,
BINANCE_CHECK_AE05593.md (committed 12f25b2). Adjudicated and repaired by
Claude Opus 5.5 (claude-opus-5-5). Validation after repair: `pytest -q tests`
53 passed, 2 skipped (Linux-only lock tests); `ruff check --line-length 120 .`
clean. `ruff format --check` was already not clean at ae05593; not a gate here.

| ID | Decision | What was done |
|----|----------|---------------|
| LT6-F-1 | ACCEPTED (operational) | README: sub-account with ONLY the bot's USDT and NO BTC; bot spends 20% of all free USDT. Owner switch steps. |
| LT6-F-2 | ACCEPTED (operational) | README + switch steps: stop timer, move state aside, MODE=live, START_EQUITY = real balance. |
| LT6-F-3 | REPAIRED | Ambiguous buy: wait RECHECK_S, settle, protect at once; if still unknown, alert. Two unconfirmed OCO tries now alert. |
| LT6-F-4 / LT6-BN-4 | REPAIRED | `_held_after_fill`: balance read once more if below min notional. Sizing from fills not added: the re-read covers the lag, balance stays the single source. |
| LT6-F-5 | REPAIRED | `save` fsyncs the temp file before replace. |
| LT6-F-6 / LT6-BN-1 | REPAIRED | -1006/-1007 map to Ambiguous at any HTTP status. |
| LT6-F-7 | REPAIRED (doc) | README: lower START_EQUITY, then resume. |
| LT6-SEC-1 | REPAIRED | Telegram `send` catches Exception, prints type only. Test added. |
| LT6-SEC-2 | ACCEPTED (operational) | README: put TRADER_HOME in the env file. |
| LT6-SEC-3, -4, -6 | ACCEPTED (operational) | Server checks given to owner (no-login trader user, root-owned code, env not world-readable, deploy key held by root). |
| LT6-SEC-5 | REPAIRED (partly) | TimeoutStartSec=15min + low-risk hardening. NOT added: MemoryDenyWriteExecute, SystemCallFilter, ProtectProc (small gain, untested risk of breaking the step on this server). One manual run after install verifies. |
| LT6-SEC-7 / LT6-BN-2 | ACCEPTED (operational) | `timedatectl` synced is a switch condition. |
| LT6-SEC-8 | REPAIRED (doc) | README now matches code: 429 is a rejection (Binance does not execute it). |
| LT6-BN-3 | DECLINED | Non-5xx OCO error -> sell + block is fail-safe; costs ~0.2% and a `resume`. Treating 429/403 as Ambiguous would leave BTC without exits longer. Documented in README. |
| LT6-BN-5 | DECLINED | Reference vs average price differs ~0.01%; bounds are 2x/0.8x against +10%/-5%. No effect. |
| LT6-BN-6 | DECLINED | "could not be protected" needs < ~$30 free; with START_EQUITY ~50 the 80% halt (alerted) fires first. |
| LT6-BN-7 | ACCEPTED AS IS | A partly expired stop/sell leftover is handled at the next hourly step (protect or sell, with alert). Up to 1 h for a small leftover is accepted. |

Added (owner-visible, testnet only): `trader.py testnet-cycle` runs one real
$10 buy -> `_protect` (the bot's own OCO code) -> checks the OCO on Binance ->
cancel -> flatten, under the real lock, with a temporary state dir. Refused in
live mode. Reason: in 25 h of testnet the signal never fired, so the buy/OCO path
had never run against Binance (Fable condition 5).
