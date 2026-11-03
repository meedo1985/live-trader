# Sol re-check of live-trader 3342f3b (prompt at b2553db)

- Reviewer: Codex `gpt-6-sol`, reasoning effort high, `codex exec -s read-only` (run log model line: `model: gpt-6-sol`; session 01a1a089-3c5e-7e21-aea1-cce94b6c0066; 100,577 tokens), 2026-11-03.
- Prompt: review/SOL_RECHECK_PROMPT_3342F3B.md. Finding IDs LT2-S-1..8 (S-1..5 BLOCKER). Verdict: **FIX**.
- Adjudication and repairs: review/ADJUDICATION_3342F3B.md.

## Report (verbatim)

## Read-only re-check of `b2553db`

**What this change does:** It saves a buy ID before submission, reconciles that buy, checks for the bot’s OCO, then protects free BTC before considering a new entry. The Linux file lock prevents two instances of this bot from running a step together.

**Verdict: FIX before live trading.** The step order is better, but several paths can still leave BTC without a stop. Binance’s API also treats timed-out order submissions as having an unknown outcome; an immediate query is not proof that the order will never appear. [Binance REST rules](https://developers.binance.com/en/docs/products/spot/rest-api).

### Must fix

1. **LT2-S-1 — BLOCKER — Clear a buy intent only after its outcome is settled** ([trader.py](/D:/PMP-programs-for-sharawi/live-trader/trader.py:350)). If a market buy times out and the immediate `GET /api/v3/order` returns `-2013` before the order is visible, `_settle_buy` removes `pending_buy` and reports no fill. The buy can later execute; the next step can submit another buy, leaving the first BTC untracked. Keep the intent unresolved after an ambiguous submission and `-2013`; reconcile it against later order and balance data before allowing another entry. The query parameters and `executedQty`/`cummulativeQuoteQty` field names themselves match the [Spot order API](https://developers.binance.com/en/docs/catalog/core-trading-spot-trading/api/rest-api/account).

2. **LT2-S-2 — BLOCKER — Recover a partially filled OCO** ([trader.py](/D:/PMP-programs-for-sharawi/live-trader/trader.py:298)). Binance says a partial fill of one OCO leg cancels the other. If the take-profit sell partly fills, the remaining limit sell may stay open without its stop. `own_protection` correctly rejects a lone leg, but `_step` then pauses indefinitely, leaving the residual BTC without a loss exit. Reconcile the leg’s `executedQty`, cancel any remaining lone order, then protect or sell the residual. [Binance OCO guidance](https://www.binance.com/en/academy/articles/how-to-place-an-oco-order-with-the-binance-api).

3. **LT2-S-3 — BLOCKER — A log failure still interrupts the buy-to-OCO handoff** ([trader.py](/D:/PMP-programs-for-sharawi/live-trader/trader.py:359)). If `logs/` is unwritable while `state/` is writable, a filled buy reaches `self.log("BUY")`, raises `OSError`, and never calls `_protect`; even the error handler tries to log before alerting. BTC remains unprotected until a later step. Make logging best effort on this path and continue directly to protection; ensure the error alert does not depend on a successful log write.

4. **LT2-S-4 — BLOCKER — Two bot-shaped orders do not prove the BTC is covered** ([trader.py](/D:/PMP-programs-for-sharawi/live-trader/trader.py:225)). With a valid two-leg OCO for 0.00009 BTC open, depositing another 0.00010 BTC leaves roughly 10 USDT of free BTC without exits. `own_protection` returns `None` without checking leg quantities or the free balance, and `_step` skips recovery on every run. Verify matching leg IDs, prices, and covered quantity against balances; handle any uncovered free BTC.

5. **LT2-S-5 — BLOCKER — The shipped unit does not provision its state directory** ([live-trader.service](/D:/PMP-programs-for-sharawi/live-trader/deploy/live-trader.service:11)). On a clean server where `/var/lib/live-trader` does not exist or is root-owned, the `trader` user cannot create `state/lock`, so every timer run fails. The adjudication cites a setup step, but no such setup file is in this repository. Add `StateDirectory=live-trader` with a restrictive mode, or ship the required ownership setup. `ReadWritePaths=` does not grant Unix ownership. [systemd directory and path rules](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html).

### Should fix

6. **LT2-S-6 — NON-BLOCKING — Keep an ambiguous emergency sell ID for reconciliation** ([trader.py](/D:/PMP-programs-for-sharawi/live-trader/trader.py:388)). If the sell response is lost and its immediate query returns `-2013`, the bot reports “incomplete” but discards the ID. A later step judges the balance alone and can submit another sell while the first outcome is unresolved. Spot balance checks should prevent selling more BTC than held, but this is not a verified sale. Persist and settle the sell ID before retrying. [Binance timeout rules](https://developers.binance.com/en/docs/products/spot/rest-api).

7. **LT2-S-7 — NON-BLOCKING — `problems()` is not a complete OCO filter check** ([trader.py](/D:/PMP-programs-for-sharawi/live-trader/trader.py:199)). The stop leg’s lower price makes its minimum-notional check sufficient for both legs’ *minimum* when both use the same quantity. The function still omits `NOTIONAL.maxNotional`, `LOT_SIZE.maxQty`, and any `PERCENT_PRICE` filter; its `PERCENT_PRICE_BY_SIDE` check uses last trade rather than Binance’s reference or weighted average price. For example, a last price of 100 with a reference price of 105 and `askMultiplierDown=0.95` lets a stop at 95 pass locally, while Binance requires at least 99.75. An OCO rejection then forces an avoidable market exit; the fixed pre-buy fee and price estimate cannot guarantee the eventual fill is protectable. Check both legs against applicable current filters and treat the estimate as a gate, with the post-fill fallback retained. [Binance filters](https://developers.binance.com/en/docs/products/spot/filters).

8. **LT2-S-8 — NON-BLOCKING — Add regressions for the remaining safety paths** ([test_trader.py](/D:/PMP-programs-for-sharawi/live-trader/tests/test_trader.py:216)). The fake returns a filled order immediately after a lost buy reply, so it misses delayed `-2013`; it also does not exercise a partial OCO, uncovered BTC beside an OCO, an ambiguous OCO or sell, or a post-buy log failure. Add one fault-injection case per recovery path above. The new `query()` test checks signing, but does not check `_call`’s HTTP method, body, or error parsing.

### LT1 repair disposition

| Prior finding | Re-check |
|---|---|
| LT1-S-1 | **Incomplete:** post-buy logging can still interrupt protection (LT2-S-3). |
| LT1-S-2 | **Incomplete:** immediate `-2013` can clear an unsettled buy (LT2-S-1). |
| LT1-S-3 | **Partial:** fee and rounding margin added; filter and fill estimates remain limited (LT2-S-7). |
| LT1-S-4 | **Incomplete:** two legs are recognized, but coverage and partial-OCO recovery are missing (LT2-S-2, 4). |
| LT1-S-5 | **Correct:** STOP and equity halt now gate entries after recovery. |
| LT1-S-6 | **Correct for Linux:** `flock` covers the whole step; Windows deliberately has no lock. |
| LT1-S-7 | **Partial:** full-fill verification was added; ambiguous sells are not persisted (LT2-S-6). |
| LT1-S-8 | **Incomplete:** pre-buy state write helps, but deployment ownership and post-buy log failure remain (LT2-S-3, 5). |
| LT1-S-9 | **Partial:** ordinary lot-rounding dust is disclosed; partial exits can leave a larger residual (LT2-S-2). |
| LT1-S-10 | **Partial:** restrictive umask added; the unit still passes secrets through `EnvironmentFile`. [systemd credential guidance](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html). |
| LT1-S-11 | **Partial:** useful fault tests added; the cases in LT2-S-8 remain. |
| LT1-S-12 | **Correct under the documented dedicated BTC/USDT account assumption:** positive baseline is enforced. |

**Verification limits:** The working tree remained clean and no file was modified. I checked the code and current official API documentation, but could not run the test suite because this environment has no `pytest`; I did not verify authenticated testnet/live behavior, current BTCUSDT filters, or the unit on Linux. Exact Claude Opus 5.1 was unavailable in this session, so this is not a Claude review.