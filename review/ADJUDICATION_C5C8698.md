# Adjudication of the Sol re-check 3 of c5c8698 (`SOL_RECHECK3_C5C8698.md`)

Author: Claude Opus 5.5 (`claude-opus-5-5`), 2026-11-03. All 6 findings accepted.

Design change behind the repairs: when an order's outcome is uncertain the bot no
longer infers it. Every submitted order is a `pending` intent until Binance returns a
final status; uncertain intents block NEW trades only (protection of held BTC always
runs); after an hour the owner is asked to check Binance and run `trader.py clear <id>`.
A forced liquidation stops new trades until `trader.py resume`.

| ID | Verdict | Repair |
|---|---|---|
| LT3-S-1 | AGREE | Coverage is judged on total BTC: with a complete OCO open, free BTC of at least one lot step that brings the total to a sellable amount makes the bot cancel and protect everything; below one lot step it is rounding dust and left. Tests: `test_small_btc_beside_an_oco_is_added_to_the_protection`, `test_rounding_dust_beside_an_oco_is_left_alone`. |
| LT3-S-2 | AGREE | `_maybe_enter` refuses while ANY intent is pending (buy, sell or OCO). Test: `test_unresolved_sell_blocks_a_new_buy`. |
| LT3-S-3 | AGREE | -2013 never clears an intent; a buy's own FULL response, a definite 4xx rejection, or a final status from `GET /api/v3/order` does. After `SETTLE_AFTER_S` the owner is alerted once; `clear` removes it. Test: `test_crash_after_submit_unknown_order_stays_pending_until_owner_clears`. |
| LT3-S-4 | AGREE | `_settle` keeps the intent on any query error (429, 5xx, timeout, -2013) and the step continues to orders, balances and protection. Test: `test_query_errors_do_not_stop_protection`. |
| LT3-S-5 | AGREE | An OCO is an intent too. After an ambiguous placement the bot re-reads open orders: visible -> protected; not visible -> one retry with a new tag (the first intent stays pending until confirmed or cleared). After a cancel, whatever its reply, open orders and balances are re-read before re-protecting. Tests: ambiguous-not-accepted retried; ambiguous-accepted counts; cancel with lost reply still re-protects. |
| LT3-S-6 | AGREE | A protection failure that forces a market sell sets `block`; new trades stay stopped until `resume`. Test: `test_forced_sell_stops_new_trades_until_resume`. |

Also repaired: the test fake unlocked an OCO's quantity once per leg (Sol's note); it now unlocks once per list.

Author correction during repair (not a Sol finding): the first draft refused to protect free BTC while a sell was pending. A market order fills at once or not at all, so free BTC is not claimed by any unconfirmed sell; protecting it is safe and now always happens. Only a second emergency sell waits for the first to be confirmed.

Validation (Windows, Python 3.14): `python -m pytest tests` 38 passed, 1 skipped (flock test, Linux only); ruff E,F,B clean.
