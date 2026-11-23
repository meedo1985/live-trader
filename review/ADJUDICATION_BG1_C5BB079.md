# Adjudication of Fable review BG1 (claude-fable-5-2) of c5bb079, BTC regime gate

Record: `FABLE_GATE_REVIEW_C5BB079.md` (GO WITH CONDITIONS). Adjudicated and repaired by
claude-opus-5-5, 2026-11-15.

| ID | Decision | Repair |
|---|---|---|
| BG1-F-1 major | Accepted | gate reads BTC candles from `PUBLIC` = unsigned live market data (api.binance.com, no key) in every mode; testnet has only ~934 h of history |
| BG1-F-2 minor | Accepted | gate read only when a coin would actually be bought (after its signal and exit checks), once per step |
| BG1-F-3 minor | Accepted | new test runs the real gate through `Bot` with a paging fake `PUBLIC`; asserts the trading account is asked only for the coin's SMA168 candles |
| BG1-F-4 minor | Accepted | test: close equal to the 1200 h average = closed |
| BG1-F-5 minor | Accepted | `status` catches any exception from the gate |
| BG1-F-6 info | Accepted, not repaired | clock read after the replies is the same ordering as the per-coin signal; stale check still applies |
| BG1-F-7 info | Accepted, not repaired | no contiguity check, same as the backtest that justified the rule |
| BG1-F-8 info | Accepted | README now also gives the with-halt baseline (40.9) |

Checks after repair: `python -m pytest tests -q` 185 passed, 2 skipped; `ruff check trader.py tests`
clean; `mypy --strict trader.py` 11 errors, identical to before c5bb079 (pre-existing).
Live smoke (2026-11-15, public data): `btc_gate(PUBLIC, now)` = (False, 64012.6, 80275.14365): closed.
