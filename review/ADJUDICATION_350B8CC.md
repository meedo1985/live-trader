# Adjudication of the Sol re-check 4 of 350b8cc (`SOL_RECHECK4_350B8CC.md`)

Author: Claude Opus 5.5 (`claude-opus-5-5`), 2026-11-07. Both findings accepted.

| ID | Verdict | Repair |
|---|---|---|
| LT4-S-1 | AGREE (low practical exposure: the server was first deployed at 350b8cc and its state has only new-format keys, but the migration is three lines) | `Bot.state()` converts pre-8d8f7c0 `pending_buy` / `pending_sell` into unresolved `pending` intents and `halted` into `block`. Test: `test_old_state_keys_are_migrated` (no buy while the old intents are unresolved). |
| LT4-S-2 | AGREE | `NOT_FINAL = (NEW, PARTIALLY_FILLED, PENDING_NEW)` shared with `_settle`. A market buy or emergency sell whose reply carries a non-final status keeps its intent pending; the next step settles it through `GET /api/v3/order` (any BTC already filled is protected by the normal protection pass meanwhile). Tests: `test_non_final_buy_reply_stays_pending_and_blocks_a_second_buy`, `test_non_final_sell_reply_stays_pending`. |

Sol's notes accepted without change: `status` is read-only; `testnet-flatten` refuses `MODE=live`; at current filters (5 USDT minimum, 0.00001 BTC step) a 10 USDT buy leaves about 8.55 USDT on the stop leg after BTC fee and rounding, above the minimum.

Validation (Windows, Python 3.14, autonomous-quant-trader .venv): `python -m pytest tests -q -p no:cacheprovider` 43 passed, 1 skipped (flock test, Linux only); `ruff check --select E,F,B --line-length 120 trader.py tests` clean (at the default 88 only the 47 pre-existing E501 plus 3 new long lines in the same style). Not run: authenticated testnet/live orders from this laptop (the server runs the hourly testnet step).
