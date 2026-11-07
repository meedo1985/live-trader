# Sol re-check 5 of live-trader 36554c2 (prompt at 8eacecf)

- Reviewer: Codex `gpt-6-sol`, reasoning effort high, `codex exec -s read-only` (run log model line: `model: gpt-6-sol`; session 01a1b592-a2ef-7e32-a719-c08c2679db3a; 62,822 tokens), 2026-11-07.
- Prompt: review/SOL_RECHECK5_PROMPT_36554C2.md. Finding IDs LT5-S-1..2 (both BLOCKER). Verdict: **FIX**.
- Adjudication and repairs: review/ADJUDICATION_36554C2.md.

## Report (verbatim)

What this change does: It migrates old state keys and keeps nonfinal buy and emergency-sell replies pending. **LT4-S-1 is repaired. LT4-S-2 retains the intents, but two recovery paths still need fixes. Verdict: FIX before live trading.**

1. **LT5-S-1 — BLOCKER — An open pending order stops protection** ([trader.py:375](/D:/PMP-programs-for-sharawi/live-trader/trader.py:375), [trader.py:266](/D:/PMP-programs-for-sharawi/live-trader/trader.py:266)). If a partially filled buy is still open at the next hourly step, `openOrders` can include its `lt-buy-` ID. `classify()` calls it foreign, so the step returns before checking the filled BTC or placing an OCO. The same path skips protection of BTC left after a partially filled emergency sell. Repeating that state leaves BTC without exits for multiple steps; an in-memory trace returned the pause on both paths. **Minimal correction:** recognize open market orders by their exact pending IDs and expected side, reconcile them, then continue protecting free BTC. Keep genuinely unrelated orders as a reason to pause. [Binance’s open-orders documentation](https://developers.binance.com/en/docs/catalog/core-trading-spot-trading/api/ws-api/account) includes `PARTIALLY_FILLED` orders.

2. **LT5-S-2 — BLOCKER — A small partial buy can trigger a second buy** ([trader.py:401](/D:/PMP-programs-for-sharawi/live-trader/trader.py:401), [trader.py:405](/D:/PMP-programs-for-sharawi/live-trader/trader.py:405)). In an in-memory trace, a 10 USDT buy settled as `EXPIRED` after filling 4 USDT of BTC. Because that BTC was below the 5 USDT minimum, the bot recorded the trade as closed and submitted another 9.20 USDT buy, despite still holding BTC without exits. **Minimal correction:** retain the position and block new buys while any unsellable BTC remains; alert the owner for manual resolution. Add a test for a terminal partial fill below the minimum.

The emergency-sell reply does keep its pending intent, send an immediate alert, and set a block; its pending-sell guard prevents another emergency sell. A terminal buy with a positive fill sets entry price to cumulative quote spent divided by executed BTC. When protection runs, OCO quantity is the **free BTC at that step, rounded down to the lot size**; later fills need protection on a later step, which LT5-S-1 currently prevents if the buy remains open. I found no other regression in the LT1–LT3 paths inspected.

All three new tests would fail without their respective LT4 repairs. Their fake changes the reply status while recording a fully settled order, so they do not exercise either finding above.

**Not verified:** I did not run the file-writing test suite, place authenticated orders, or run the Linux timer. The repository is unchanged.
