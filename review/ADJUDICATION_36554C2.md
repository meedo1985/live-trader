# Adjudication of the Sol re-check 5 of 36554c2 (`SOL_RECHECK5_36554C2.md`)

Author: Claude Opus 5.5 (`claude-opus-5-5`), 2026-11-07. LT5-S-1 accepted, LT5-S-2 not repaired (reason below).

| ID | Verdict | Repair / reason |
|---|---|---|
| LT5-S-1 | AGREE | `_step` pauses only for open orders that are neither the bot's OCO legs nor an order id the bot is itself waiting for (`st["pending"]`). An own buy or emergency sell still open (`PARTIALLY_FILLED`) no longer stops protection of the free BTC; it stays pending, so no new buy. Later fills are free BTC beside the OCO and trigger the existing cancel-and-re-protect (LT3-S-1). Tests: `test_own_open_partial_buy_does_not_stop_protection` (fails without the repair), `test_unknown_open_buy_id_still_pauses`. |
| LT5-S-2 | DISAGREE, not repaired | This is the documented leftover-BTC behaviour (README: "Leftover BTC below Binance's minimum order ... stays in the account and is included in the next trade's exits"). In Sol's trace the second buy is followed in the same step by an OCO on ALL free BTC (`_protect` uses the post-buy free balance), so the 4 USDT is then protected; if the signal is off, at most one sub-minimum amount (< 5 USDT) waits unprotected because Binance cannot sell it. The proposed correction (block new buys while any unsellable BTC remains) would stop the bot permanently, because lot-rounding leftovers below the minimum remain after normal exits. A terminal market buy filling less than 5 USDT of a 10 USDT order is also unlikely on BTCUSDT liquidity. Residual risk accepted by design: < 5 USDT of BTC can be without exits. |

Validation (Windows, Python 3.14, autonomous-quant-trader .venv): `python -m pytest tests -q -p no:cacheprovider` 45 passed, 1 skipped (flock, Linux only); with trader.py reverted the new LT5-S-1 test fails (1 failed, 44 passed); `ruff check --select E,F,B --line-length 120 trader.py tests` clean.
