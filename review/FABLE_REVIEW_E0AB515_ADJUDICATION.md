# Adjudication of the Fable 5.2 review of e0ab515 (LT10-F-1..11)

Review record: `review/FABLE_REVIEW_LIVE_TRADER_E0AB515.md` (reviewer model `claude-fable-5-2`, verdict GO WITH CONDITIONS).
Adjudicated and repaired by Claude Opus 5.5 (`claude-opus-5-5`) on 2026-11-10, on the owner's "yes go ahead".

| ID | Decision | What changed |
|---|---|---|
| LT10-F-1 | repaired | `_call` retries GETs up to 3 times, 2 s apart, on an ambiguous outcome (timeout, 5xx, cut reply). POST and DELETE are never retried. README gap text updated. The optional `Restart=on-failure` unit change was **not** made: one hourly retry layer plus the in-call retries is enough for now. |
| LT10-F-2 | repaired | `http.client.HTTPException` maps to `Ambiguous`. An error body that cannot be read also maps to `Ambiguous`, not a crash. |
| LT10-F-3 | repaired | The pre-buy gate floors the quantity to whole lots before the fee margin, as the fill does. |
| LT10-F-4 | repaired | Unknown arguments (and `clear` without an id) are refused with exit 2 before anything else runs. |
| LT10-F-5 | repaired | Refuses to run as root (POSIX). README says so. |
| LT10-F-6 | not repaired | Narrow window (state write fails during protection). It already gives an hourly crash alert, and placing an OCO the state does not record would add a new path. Revisit if it ever occurs. |
| LT10-F-7 | not repaired | Needs the dust-after-own-cancel case plus a same-step buy. The consequence is a false block or a wrong alert text, not lost money. Left for a later change, so this repair stays small before live. |
| LT10-F-8 | repaired | A definite buy rejection now sends a Telegram alert with Binance's error text. |
| LT10-F-9 | not repaired (note) | Stale-candle check. Binance serves the latest closed candle; the server clock is synced. Accepted as a note. |
| LT10-F-10 | not repaired (note) | Exponent notation is not reachable with BTCUSDT's current filters. |
| LT10-F-11 | not repaired (note) | Operational: the owner sets `START_EQUITY` to the real balance at the live switch, per the README. |

Tests: `pytest -q -p no:cacheprovider` gave 67 passed, 2 skipped (Linux-only lock tests). `ruff check --line-length 120 --no-cache .` passed.
New tests cover GET retry and POST no-retry, the cut reply, an unreadable error body, the gate at 6.50 USDT and 76,000, unknown commands, root refusal and the rejection alert.
`ruff format --check` reports 2 files. It reported the same 2 at e0ab515, so formatting is not enforced in this repo.
