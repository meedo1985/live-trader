# Fable adversarial check of ae05593 (final pre-live check, 2026-11-08)

Reviewer: Claude Fable 5.1 (claude-fable-5-1), general-purpose subagent, read-only,
no keyed Binance calls. Ran tests (47 passed, 2 skipped Linux-only) and a throwaway
check with live-like filters (tick 0.01, step 0.00001, minNotional 5, BTC 100k):
50 USDT -> 10.00 buy, stop leg 8.55 passes; 40 USDT -> 8.00 buy passes; below ~29 USDT
free the pre-buy check refuses (no order sent); 80% halt at 40 fires first.
Verified by reading: crash recovery at each buy->OCO point, no double buy, wrong-qty
OCO cancelled and replaced, closed candles only, testnet-flatten refuses live.

## Findings

- **LT6-F-1 BLOCKER (operational)** trader.py:402-405, 493; README.md:41. Any BTC in the
  live account (owner's own) is treated as an unprotected position: OCO on all of it with
  -5% stop, or market sell. Bot spends 20% of all free USDT (no 50 cap).
  Fix: dedicated sub-account, ~50 USDT, zero BTC; README wording.
- **LT6-F-2 BLOCKER (operational)** trader.py:312; service (same TRADER_HOME both modes).
  Testnet state.json carries into live: testnet pending ids -> -2013 forever, testnet
  block kept, testnet entry + live BTC -> exits from a testnet price.
  Fix: stop timer, move state aside, MODE=live, START_EQUITY = real balance, start.
- **LT6-F-3 NON-BLOCKING (strongly recommended)** trader.py:443-445, 520-521. Ambiguous
  buy reply only logs BUY_UNCLEAR; two ambiguous OCO attempts return "protection outcome
  unknown" with no alert; up to ~1 h without exits, owner not told. Fix: alert on both.
- **LT6-F-4 NON-BLOCKING (assumption)** trader.py:457. Balance read right after FULL may
  lag; held 0 -> problems -> block + misleading "dust" alert. Fix: retry balances once.
- **LT6-F-5 NON-BLOCKING** trader.py:328, 332-336. No fsync before replace; power loss
  can leave state.json empty -> every step crashes before protection. Fix: fsync.
- **LT6-F-6 QUESTION** trader.py:112-115. A -1007 ("execution status unknown") with a 4xx
  status would mark a filled buy REJECTED (next step protects it; no double buy).
  Fix: map -1007 to Ambiguous.
- **LT6-F-7 NON-BLOCKING** README.md:38 vs trader.py:347-353, 421. README says the 80%
  halt holds "until you edit state.json"; code: `resume`, but it re-halts unless
  START_EQUITY is lowered. Fix: document.

Verdict: **GO WITH CONDITIONS**: (1) dedicated account ~50 USDT, zero BTC, no other
BTCUSDT orders; (2) fresh state dir, START_EQUITY = real balance; (3) Telegram test from
the live env; (4) clock synced; (5) one full testnet buy -> OCO -> close cycle seen.

Adjudication: see ADJUDICATION_AE05593.md.
