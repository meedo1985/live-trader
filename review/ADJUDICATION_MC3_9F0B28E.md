# Adjudication of the Fable review of S4-S5 at 9f0b28e (`FABLE_REVIEW_MULTI_S4_S5_9F0B28E.md`)

Author: Claude Opus 5.5 (`claude-opus-5-5`), 2026-11-13. Verdict reviewed: GO WITH CONDITIONS
(reviewer `claude-fable-5-2`), no blocker, no major. All 10 findings accepted; 6 repaired now,
4 left unrepaired with the reason below.

| ID | Verdict | Repair / reason |
|---|---|---|
| MC3-F-1 | AGREE, repaired | (a) Halted/unpriced branch of `_guard`: without a price, a coin with no order of ours and no `pos` entry is "nothing held" (dust no longer alerts hourly or blocks entries). (b) `_maybe_enter`: a coin with a `pos` entry and no price returns "cannot value the account (X has no price), no new trade" before the 80% test, so no false `block`. Dust without a price is left out of equity (worth under the minimum order). Tests: `test_unpriced_dust_neither_alerts_nor_blocks`, `test_unpriced_held_coin_never_sets_a_false_halt`. |
| MC3-F-2 | AGREE, repaired now (not deferred to S6) | `status` catches the `TraderError` from `signal()` and prints `"buy_signal": null` with `"signal_error"`; balances and open orders are still printed. Test: `test_status_survives_stale_candles`. |
| MC3-F-3 | AGREE, repaired | The klines read, the signal and the pre-buy gate (including `avg_price`) are in one per-coin `try`; an error skips that coin, is alerted if another coin is bought, and fails the step if no coin is bought. Test: `test_gate_error_skips_only_that_coin`. |
| MC3-F-4 | AGREE, repaired | Tests for the four surviving mutants (M13 `test_coin_in_a_trade_without_a_record_is_not_bought_again`, M14 `test_recorded_trade_worth_little_is_not_bought_again`, M22 `test_deadline_counts_from_the_start_of_the_step`, M30 `test_halted_coin_with_only_dust_is_ignored`); `oco_sell` and `cancel` crash isolation (`test_order_crash_on_one_coin_still_protects_another`); `block` with two unprotected coins (`test_block_still_protects_every_coin`); exposure cap alone (`test_exposure_cap_alone`). The fake now has per-coin filters (`Fake.f`) and `market_buy` floors to the coin's own step; `test_xrp_trade_uses_its_own_step_and_tick` uses XRP's real step 0.1 and tick 0.0001 from `BINANCE_CHECK_MULTI_C050A3A.md`. Mutation check (throwaway copies, scratch script): M13, M14, M22, M30 and the F-1a, F-1b, F-3 and exposure repairs each reverted -> the named test fails (8 of 8 caught). Not done: USDT credit on `market_sell` and simulated OCO fills in the fake (no bug found that needs them; reviewer found none by reading). |
| MC3-F-5 | AGREE, condition kept | Deploy condition stands: before this branch runs on the server (even BTC only), confirm no open order on any symbol in the account. S6 will make `status` list open orders of all symbols, so the server check can show it; until then the owner checks in the Binance app. |
| MC3-F-6 | AGREE, repaired | Before re-raising a crash, the other coins' error texts are written to the log (`ERROR` record). The crash alert itself is unchanged (type only, AS-1). |
| MC3-F-7 | AGREE, repaired | The flat/open message is built from its non-empty parts: no "; ;" when every listed coin is held. |
| MC3-F-8 | AGREE, deferred to S7 | `TimeoutStartSec` is a deploy-file change, planned in S7 (plan 2.7) before several coins are enabled. The BTC-only server is unaffected (one coin, the old timeout was sized for it). |
| MC3-F-9 | AGREE, no change | A halted coin with a complete OCO is reported protected without the coverage check. While halted, Binance refuses any new order, so a re-protection could not be placed anyway; the coverage check runs again on the first step after trading resumes. Needs a deposit during a halt. |
| MC3-F-10 | AGREE, no code change; README in S7 | If `exchangeInfo` answers -1121 for a delisted pair, the step errors every hour (loud, other coins still protected), as the plan says. README (S7): remove the coin from `COINS`; for an exit-only coin with a `pos` entry, check Binance and remove its `pos` entry by hand. |

Conditions after this repair:
1. MC3-F-5 (no open orders on any symbol) before the branch runs on the server.
2. MC3-F-8 (`TimeoutStartSec`) and the MC3-F-10 README text in S7, before several coins are enabled.
3. The BTC-only env guard stays until S6.

Validation (Windows, venv Python): `python -m pytest -q -p no:cacheprovider tests` = 152 passed,
2 skipped (Linux-only fcntl tests); `python -m ruff check --line-length 120 .` = all checks passed.
