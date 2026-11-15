# Adjudication of Fable review BT1 (claude-fable-5-2, at d8cba30)

Record: `FABLE_BACKTEST_REVIEW.md` (verdict ACCEPT WITH NOTES); Fable's scratch script `fable_alt.py`.
Adjudicated by claude-opus-5-5, 2026-11-15.

| ID | Decision | Action |
|---|---|---|
| BT1-F-1 | Accepted (pass) | none |
| BT1-F-2 | Accepted | README now states the account-level result (50 USDT -> ~42.9 year 1, ~39.7 year 2 with the halt) |
| BT1-F-3 | Accepted | none; conclusion "small steps lose" holds even TP-first |
| BT1-F-4 | Accepted | README now says the current rule loses even without fees; the backtest supports "do not shorten", not "current rule is fine" |
| BT1-F-5 | Accepted, not repaired | gap effect minor at 10/5; would only make results worse, conclusion unchanged |
| BT1-F-6 | Accepted, not repaired | start-date sensitivity is noted; a longer (4-6 year) test is the real fix, owner's choice |
| BT1-F-7 | Accepted, not repaired | understated drawdown/trade count do not change any ranking or sign |
| BT1-F-8 | Accepted, not repaired | dust makes small trades worse; conclusion unchanged; step sizes unverified |
| BT1-F-9 | Accepted, not repaired | data hashes allow exact reproduction; pinning only matters for a new test |
| BT1-F-10 | Accepted (info) | none |
| BT1-F-11 | Accepted (info) | none |

Fable's recommendation (do not go live with the current rule; testnet-test only a "BTC above its
1200-hour average" gate; run a 4-6 year backtest first) is a proposal. The live decision is the owner's.
