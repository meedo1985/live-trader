# Sol re-check 4 of live-trader 350b8cc (prompt at e24e2f0)

- Reviewer: Codex `gpt-6-sol`, reasoning effort high, `codex exec -s read-only` (run log model line: `model: gpt-6-sol`; session 01a1b585-1378-7872-9932-7e761c690c81; 104,072 tokens), 2026-11-07.
- Prompt: review/SOL_RECHECK4_PROMPT_350B8CC.md. Finding IDs LT4-S-1..2 (both BLOCKER). Verdict: **FIX**.
- Adjudication and repairs: review/ADJUDICATION_350B8CC.md.

## Report (verbatim)

What this change does: It records uncertain orders as pending intents, keeps checking held BTC for protection, and stops new trades after a forced sale. **Verdict: FIX before live trading.**

1. **LT4-S-1 — BLOCKER — Existing state is ignored after upgrade** ([trader.py](/D:/PMP-programs-for-sharawi/live-trader/trader.py:325)). The previous version saved `pending_buy`, `pending_sell`, and `halted`; this version reads only `pending` and `block`. If an old buy is still uncertain when the code is upgraded, the next step can submit a second buy before the first appears. An old halt can also cease to block trading. **Correction:** migrate those keys when loading state, treating old pending orders as unresolved, and test an upgrade with an outstanding order.

2. **LT4-S-2 — BLOCKER — A nonfinal market-order response clears its intent** ([trader.py](/D:/PMP-programs-for-sharawi/live-trader/trader.py:442), [trader.py](/D:/PMP-programs-for-sharawi/live-trader/trader.py:540)). Both buy and emergency-sell paths call `_done()` for every successful `FULL` response. `FULL` specifies the response format; Binance also defines `NEW` and `PARTIALLY_FILLED` as nonfinal order statuses. If either is returned, the next hourly step can place another order while the first remains active. **Correction:** retain the intent until a terminal status, then reconcile by order ID. [Binance order statuses](https://developers.binance.com/en/docs/products/spot/enums).

The other LT3 recovery paths reviewed preserve pending intents on uncertain queries and continue checking balances and open orders. `status` makes read calls only; `testnet-flatten` refuses `MODE=live`. The [current BTCUSDT filters](https://data-api.binance.vision/api/v3/exchangeInfo?symbol=BTCUSDT) show a 5 USDT minimum and a 0.00001 BTC lot step; at the code’s 100,000 USDT example price, a 10 USDT buy leaves about 8.55 USDT on the stop leg after BTC fee and lot rounding. BNB-paid fees leave more sellable BTC. The working tree is unchanged.

**Not verified:** `pytest` is unavailable here, so the suite did not run. I did not place authenticated testnet or live orders or run the systemd unit on Linux. Exact Claude Opus 5.1 was unavailable in this interface.
