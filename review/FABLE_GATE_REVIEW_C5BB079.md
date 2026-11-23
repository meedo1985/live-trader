# Adversarial review: BTC regime gate, commit c5bb079

- Reviewer model: Fable 5.2, exact model ID `claude-fable-5-2` (independent, read-only; nothing in the repo was edited or committed).
- Repo: `D:\PMP-programs-for-sharawi\live-trader`, commit `c5bb079ac6bc85e6d22a193ddf306b7898cbfe27` (HEAD, tree clean), reviewed against `trader.py` as a whole.
- Date: 2026-11-15.
- Tests run: `.venv/Scripts/python.exe -m pytest tests -q` -> 182 passed, 2 skipped.

## Verdict: GO WITH CONDITIONS

The live (real-money) path is correct and matches backtest rule A3. The one condition is BG1-F-1: on testnet the gate cannot work today and turns every hourly step into an error. Decide how to handle that before deploying this commit to the server that is running the testnet trial.

## What was verified, and how

Official docs (developers.binance.com, Spot REST market-data page, `GET /api/v3/klines`):
- Request weight 2; `limit` default 500, max 1000.
- "If startTime and endTime are not sent, the most recent klines are returned."
- "Klines are uniquely identified by their open time."
- The docs do NOT say whether `endTime` filters on open time or whether it is inclusive. That part is not documented.

Measured on the public endpoints (unauthenticated GETs, 2026-11-15, BTCUSDT 1h), using exactly the two requests `btc_gate` makes:

| Endpoint | page 1 | page 2 | hours between pages | duplicates | gaps in 2000 | weight used |
|---|---|---|---|---|---|---|
| api.binance.com | 1000 | 1000 | 1.0 | 0 | 0 | 2 then 4 |
| data-api.binance.vision | 1000 | 1000 | 1.0 | 0 | 0 | 2 per call |
| testnet.binance.vision | 935 | 0 | n/a | 0 | 0 | 2 then 4 |

- `endTime` equal to a candle's open time returns that candle: it filters on open time, inclusive. So `endTime = new[0][0] - 1` gives the 1000 candles just before page 1, with no overlap and no missing hour. It would also be correct if the bound were exclusive.
- Testnet history starts 2026-10-07 10:00Z for all four coins (935 candles, 934 closed).

Assumed, not verified: that the undocumented `endTime` behaviour stays as measured; behaviour of the authenticated server host (same endpoints, not run there).

## Findings

### BG1-F-1 (major): on testnet the gate errors every hour until about 2026-11-26, and again after every testnet reset
Testnet has 934 closed BTC candles; the gate needs 1200. `signal()` raises `only 934 closed candles, need 1200`, which leaves `_maybe_enter` as a `TraderError`.

Failure scenario: deploy c5bb079 to the server now running the 5-7 day testnet trial. Every hourly step that reaches the entry stage (fewer than 3 trades open, everything protected, no block/STOP, exposure under 50%) ends with a Telegram "Trader error (testnet): only 934 closed candles, need 1200", exit code 1, a failed systemd unit, and no morning/evening summary (the summary is sent only after a successful step). No testnet buy can happen for about 266 more hours (until about 2026-11-26 11:00Z). The trial then tests neither buys nor the gate, and the hourly error alert trains the owner to ignore alerts just before going live. Binance resets testnet about monthly, so after each reset the gate is dead for 50 days; in practice it may never be exercised on testnet.

Protection is not affected: guard/protect runs before the error.

Options (owner's choice, none applied):
1. Read the gate's BTC candles from the live public endpoint in both modes (public data, no keys). Testnet then exercises the real gate with real values. Smallest change that keeps testnet meaningful.
2. Leave as is and go live without a testnet trial of the gate, accepting hourly errors on testnet until then.
3. Report short history on testnet as "gate closed" instead of an error. Quiet, but still no testnet buys and the gate is still untested.

### BG1-F-2 (minor): a gate read failure fails the whole step even when nothing would be bought
The gate runs before the coin loop, so a timeout or 429 on either of its two requests raises before any coin is checked.

Failure scenario: BTC klines time out at 03:02 while no coin has a 168h signal. Before this commit the step printed a normal "flat; ..." line; now the owner gets an error alert, exit 1, and loses that hour's summary if it was a summary hour. Nothing unsafe: held coins were already protected, and no buy is the safe outcome. Consistent with the existing "never silent" rule for per-coin read errors, so acceptable; noted because it adds two more requests that can fail each hour.

### BG1-F-3 (minor): the tests never run the real gate through the bot
The autouse fixture replaces `t.btc_gate` for every test, and `Fake.klines(symbol, limit)` has no `end_ms` parameter. The real `btc_gate` is tested only against `GateEx`, and `Bot` only against a stub.

Failure scenario: a later change calls the gate with different arguments or changes what it returns; all 182 tests still pass because the stub accepts anything, and the first real run crashes with a non-`TraderError` ("Trader crashed") or misreads the tuple. One test running a step with the real gate against a fake that serves 1200+ BTC candles would close this.

### BG1-F-4 (minor): no test for the equality case of the gate
The rule is "at or below the average blocks". `test_btc_gate_uses_two_pages...` checks only clearly above and clearly below.

Failure scenario: someone changes `>` to `>=` in `signal()`; if the 168h tests also lack an exact-equality case, the suite stays green. Low practical impact (exact equality of a close and a 1200-value mean is rare), but it is the stated rule.

### BG1-F-5 (minor): `status` catches only `TraderError` from the gate
Failure scenario: Binance returns a malformed kline row (short list, non-numeric field). `signal()` raises `IndexError`/`ValueError`/`decimal.InvalidOperation`, which `status` does not catch, so `status` prints a traceback instead of balances and open orders, at the moment the owner most needs them. The existing per-coin signal in `status` has the same limit, so this is not new behaviour, but the gate adds one more unguarded place and the commit's own test claims "status still prints balances and orders".

### BG1-F-6 (info): the gate takes its clock before the requests, the coin signal after
`btc_gate(self.ex, int(time.time() * 1000))` reads the time before the two HTTP calls; the per-coin code deliberately reads it after the reply. Effect: the staleness check understates the age by the request time (seconds). With the timer at minute :02 there is no realistic failure; it is an inconsistency only.

### BG1-F-7 (info): no contiguity check inside the 1200 window
`signal()` checks only the age of the newest closed candle. If Binance has missing hours inside the window, the "1200-hour" mean silently spans more than 1200 hours. This matches the backtest, which also drops missing hours (10 gaps in 6 years), so parity holds and no change is recommended. One small difference: the backtest drops an hour if ANY of the four coins lacks it, live only if BTC lacks it. Negligible.

### BG1-F-8 (info): README figure "about 54 without"
`LONG_RESULTS.txt` has two baseline figures for 2020-11..2026-11: 54.2 (no halt) and 40.9 (with the 80% halt that the live bot has). The README quotes the more favourable-to-baseline one, which understates the gate's measured benefit rather than overstating it. Correct, but the halt variant is the one that matches the live bot.

## Checked and found correct

1. Parity with A3: `long_test.py`/`fable_alt.py` use `C["BTC"][i] > sma(C["BTC"], 1200)[i]`, where the mean covers rows i-1199..i. Live: last 1200 closed closes, current close included, strict `>`, closed candles only (`close time < now`). Same rule.
2. Paging: `limit=1000` is the documented maximum; two pages, no overlap, no missing hour (measured). Extra weight 4 per step, negligible against the 6000/min limit. A short or empty second page falls through to the "need 1200" error, never to a mean over fewer values.
3. Placement: the gate is called only at the end of `_maybe_enter`, after pending/block/STOP/equity-halt/exposure checks. `_maybe_enter` is reached only after every coin's `_guard` ran without error. The gate cannot block protecting a held coin, re-protecting, CLOSED bookkeeping, or the 80% halt. It never sells or cancels anything.
4. Gate error: one `Trader error (<mode>): ...` alert per failed hourly step, an ERROR log line, exit 1. Skipped as a result: that hour's buy (intended) and the summary (see BG1-F-1, BG1-F-2). Nothing protective is skipped.
5. Stale data: the "newest closed candle is N min old" check applies to the gate, since it shares `signal()`.
6. Status/README: `btc_gate` in `status` shows open/close/sma1200 or the error; README text matches the code. On testnet today it will show the "need 1200" error.
7. Tests: the paging assertion (`asked[1][2] == k[-1000][0] - 1`) catches an off-by-one in `endTime`; swapped page order is caught by the stale check; removing the gate fails `test_closed_btc_gate_buys_nothing`; protection-before-gate is covered.

## Not checked
- No run on the server or with credentials; testnet/live behaviour was measured on public endpoints only.
- The backtest's own validity (covered by the earlier BT1 review) was not re-reviewed.
- mypy/ruff were not re-run.
