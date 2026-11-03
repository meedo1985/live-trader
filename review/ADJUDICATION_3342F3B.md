# Adjudication of the Sol re-check of 3342f3b (`SOL_RECHECK_3342F3B.md`)

Author: Claude Opus 5.5 (`claude-opus-5-5`), 2026-11-03. All 8 findings accepted.

| ID | Verdict | Repair |
|---|---|---|
| LT2-S-1 | AGREE | `_call` separates a definite rejection (HTTP 4xx -> `TraderError`) from an unknown outcome (HTTP 5xx, timeout, reset -> `Ambiguous`). An ambiguous buy is saved `ambiguous: true`; `_settle` keeps it pending while Binance answers -2013 for under `SETTLE_AFTER_S` (1 h), and no new buy is sent while it is pending. Protection of BTC that arrives still runs. Tests: `test_ambiguous_buy_not_yet_visible_blocks_new_buys`, `..._unknown_after_an_hour_is_settled_as_none`. |
| LT2-S-2 | AGREE | `classify`: a lone or partly filled bot leg is not protection; the bot cancels its own leg (Binance cancels the list) and protects the remaining BTC. Test: `test_partly_filled_take_profit_is_cancelled_and_rest_protected`. |
| LT2-S-3 | AGREE | `Bot.log` is best effort (prints first, never raises on a write failure); `main` alerts before logging. Test: `test_unwritable_log_does_not_stop_protection`. |
| LT2-S-4 | AGREE | A complete OCO (same list, same tag, equal `origQty`, nothing executed) counts only if free BTC is below the minimum order; otherwise the bot cancels it and protects everything held. Test: `test_uncovered_btc_beside_an_oco_is_re_protected_in_full`. |
| LT2-S-5 | AGREE | `deploy/live-trader.service`: `StateDirectory=live-trader`, `StateDirectoryMode=0700` (replaces `ReadWritePaths=`). |
| LT2-S-6 | AGREE | Emergency sells are saved as `pending_sell` before sending and settled like buys; while unresolved no second sell is sent. Test: `test_ambiguous_sell_is_not_repeated_while_unresolved`. |
| LT2-S-7 | AGREE | `problems(e, f, last, avg)`: `maxQty`, `maxNotional`, `PERCENT_PRICE` and `PERCENT_PRICE_BY_SIDE` against `GET /api/v3/avgPrice`; the pre-buy check stays a gate, the post-fill check and market-sell fallback stay. Test: Sol's 100/105/0.95 example. |
| LT2-S-8 | AGREE | One fault-injection test per path above, plus `test_call_places_params_and_maps_errors` (GET in URL, POST body and key header, 4xx/-2013/5xx/timeout mapping). |

Not changed: LT1-S-10 secrets stay in the root:trader 0640 env file (no systemd credentials), as before.

Validation (Windows, Python 3.14): `python -m pytest tests` 30 passed, 1 skipped (flock test, Linux only); ruff E,F,B clean.
