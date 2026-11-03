# Adjudication of the Sol review of 66bf476 (`SOL_REVIEW_66BF476.md`)

Author: Claude Opus 5.5 (`claude-opus-5-5`), 2026-11-03. All 12 findings accepted; none left unrepaired except where stated.

| ID | Verdict | Repair |
|---|---|---|
| LT1-S-1 | AGREE | `_protect`: if the OCO is not placeable (`problems`) or Binance rejects it, `_sell_all` sells at market. The crash gap between two requests remains and is stated in the README. Test: `test_rejected_oco_sells_at_market_and_verifies`. |
| LT1-S-2 | AGREE | A unique `lt-buy-<uuid>` id is saved as `pending_buy` before the buy is sent; after any buy error, and at the start of every step, `_settle_buy` asks Binance for that order (`GET /api/v3/order`, `origClientOrderId`) and records its fill. OCO and sells carry `lt-tp-`/`lt-sl-`/`lt-sell-` ids. Tests: lost reply, crash with pending buy, rejected buy. |
| LT1-S-3 | AGREE | Before buying, the exits the buy would need (after a 0.2% fee margin and lot rounding) must pass `problems`: price ordering, `minQty`, stop-leg notional >= 1.05 x min notional, `PRICE_FILTER` bounds, `PERCENT_PRICE_BY_SIDE` (against last price, an approximation of the weighted average, stated in code). After the fill the real exits are checked again. Tests: 5.60 USDT buy refused; `problems` cases. |
| LT1-S-4 | AGREE | `own_protection`: open orders count as protection only if they are exactly this bot's two SELL legs (LIMIT_MAKER + STOP_LOSS, same order list, bot ids); otherwise the bot pauses and alerts without acting. Tests: foreign order, lone take-profit. |
| LT1-S-5 | AGREE | STOP and the 80% halt now only gate NEW trades (`_maybe_enter`); settling and protecting run first every step. Tests: STOP and halt with unprotected BTC still protect. |
| LT1-S-6 | AGREE | `single_instance`: `fcntl.flock` on `state/lock` for the whole step (no-op on Windows development, stated as a shortcut). Test (Linux only): a second step is refused. |
| LT1-S-7 | AGREE | `_sell_all` queries the sell by its id and reports "closed" only for `FILLED` with the full quantity; otherwise it alerts and the next step retries. Test: partial sell, then retry. |
| LT1-S-8 | AGREE | The setup file creates `/var/lib/live-trader` owned by `trader` (step A2); the state file is written (`pending_buy`) before any buy, so an unwritable state stops before money moves. Test: unwritable state means no buy. |
| LT1-S-9 | AGREE | README: crash gap stated (the "never" claim removed); leftover below Binance's minimum stays and is covered by the next trade's OCO. No separate residual ledger [kept simple]. |
| LT1-S-10 | PARTLY | `os.umask(0o077)` for state and logs; the env file is root:trader 0640 (setup B2). systemd credentials not adopted [left as is: the env file is not readable by other users, and the code never prints request bodies or keys]. |
| LT1-S-11 | AGREE | Fault-injection tests added for every path above; `Binance.query` request construction tested (unsigned, signed, signature over exactly the sent body). |
| LT1-S-12 | AGREE | `START_EQUITY` must be positive (refused otherwise). README: use an account holding only USDT and BTC. |

Validation (Windows, Python 3.14): `python -m pytest tests` 23 passed, 1 skipped (the flock test, Linux only); ruff E,F,B clean. A testing finding during repair: a partial emergency sale whose remainder is below Binance's minimum leaves unsellable dust, which the next OCO covers (now in the README).
