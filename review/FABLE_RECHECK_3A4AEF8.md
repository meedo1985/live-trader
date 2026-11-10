# Fable re-check of live-trader 3a4aef8 (repairs of LT10-F-1,2,3,4,5,8)

- Reviewer model ID: `claude-fable-5-2` (Claude Fable 5.2), subagent, read-only. Date 2026-11-10.
- Diff range: `git diff aa275ca 3a4aef8` (`trader.py`, `tests/test_trader.py`, `README.md`,
  `review/FABLE_REVIEW_E0AB515_ADJUDICATION.md`), plus the code it touches: all of `trader.py`
  at 3a4aef8 and `deploy/live-trader.service`.
- HEAD was `3a4aef89ab8b76c1adca37e73e79929de93c0332`, working tree clean. No file in the
  repository changed, no commit, no network, no Binance call.

## Commands run (from `D:\PMP-programs-for-sharawi\live-trader`)

| Command | Result |
|---|---|
| `D:/PMP-programs-for-sharawi/autonomous-quant-trader/.venv/Scripts/python -m pytest -q -p no:cacheprovider` | 67 passed, 2 skipped (the two Linux-only lock tests) |
| `D:/PMP-programs-for-sharawi/autonomous-quant-trader/.venv/Scripts/ruff check --line-length 120 --no-cache .` | All checks passed |
| `git diff aa275ca 3a4aef8`, `git rev-parse HEAD`, `git status --short` | read; clean |

Not run / not verified: the two Linux-only lock tests; the root refusal on a real POSIX
system (the test fakes `os.geteuid`); anything on the server (installed unit, env-file
permissions, the owner's actual command lines); any Binance behaviour (taken from the code
and earlier records). The timing and lot-boundary figures below are worked by hand from the
code, not measured.

## Verdict: GO WITH CONDITIONS

Every one of the six repairs closes its finding. No blocker and no new path to a duplicate
order was found. The conditions are operational, not code:

1. After deploying 3a4aef8, run `trader.py status` once on the server exactly the way the
   owner will run `resume` and `clear` (as user `trader`, with the env file). See LT11-F-2.
2. Unchanged from the e0ab515 review: USDT-only sub-account, fresh state directory,
   `START_EQUITY` = the real balance, clock synced, Telegram test from the live env file.

## Repairs checked

| Finding | Closed? | Evidence |
|---|---|---|
| LT10-F-1 | yes | `trader.py:106-117`. Only `method == "GET"` gets 3 tries; POST and DELETE get exactly 1. All seven GET callers are pure reads (klines, exchangeInfo, ticker/price, avgPrice, account, openOrders, order). Only `Ambiguous` is retried, so 4xx (429, 418, -1021, -2013) is not. Each try is re-signed with a fresh timestamp (`:120`). README gap text is accurate. |
| LT10-F-2 | yes | `trader.py:130-133, 140`. `HTTPException` and a lost error body both become `Ambiguous`. Message carries only the code and exception type, no request text. |
| LT10-F-3 | yes for the case reported | `trader.py:467`. Now matches the "real qty" model of the e0ab515 probe (lots, fee, lots). The 6.50 USDT at 76,000 test fails before the repair and passes after. Residual: LT11-F-1. |
| LT10-F-4 | yes | `trader.py:698-706`. `[]` is in `COMMANDS`, so the timer run (`ExecStart` with no arguments) is not blocked. Refusal happens before env, exchange or state are touched. |
| LT10-F-5 | yes | `trader.py:707-709`. The unit runs as `User=trader`, so the timer is not blocked. Refusal raises `TraderError`, so the owner also gets a Telegram alert. |
| LT10-F-8 | yes | `trader.py:491`. Alert sent after the intent is cleared and saved; the text is Binance's error body (max 300 bytes), no secret. |

Questions asked by the caller:

- Can the GET retry repeat a non-idempotent call? No. See LT10-F-1 row.
- Can it delay the step badly? Only in theory; see LT11-F-3.
- Can the root/unknown-argument refusal block the systemd run? No. See F-4 and F-5 rows.
- Is the gate correct at the edges? Zero spend gives quantity 0 and is refused. One-lot
  residual when the fill price is above the last price: LT11-F-1.
- Does `HTTPException` -> `Ambiguous` misclassify a definite rejection? It can (a 4xx whose
  body is lost, or `InvalidURL` before anything is sent), but always in the safe direction:
  the intent stays pending, new trades stop, the owner is asked to check and `clear`. This is
  the same handling a timeout already had. On the OCO path it costs one extra OCO attempt;
  on the sell path it blocks a second sell until the owner clears. No guess, no duplicate.

## Findings

### LT11-F-1 - low - the gate can still be one lot high when the buy fills above the last price
`trader.py:467` (uses `price` read at `:414`).

Scenario: the gate floors `spend / price` with the last trade price. A market buy by
`quoteOrderQty` fills at the ask, and `price` may be seconds old (longer now that reads can
retry). If `spend / price` sits just above a lot boundary, the real fill is one lot fewer
than the gate assumed. Where the gate's margin over 5.25 USDT is under one lot, `_protect`
then refuses the exits and the bot sells at market and stops until `resume`, or reports
unsellable dust if the amount is under 5 USDT.

Not reachable at a ~$50 start at 76,000: spend is 8 to 10 USDT, the stop leg is 6.50 to
8.66 USDT, and one lot is about 0.72 USDT, so there is more than one lot of margin. It
becomes reachable with the spend near 8 USDT and BTC above roughly 120,000, or after
lowering `START_EQUITY`.

Repair (not needed before a ~$50 start): gate on one lot fewer,
`floor_to(spend / price, step) - Decimal(step)`, plus one test at a lot boundary.

### LT11-F-2 - low, operational - the root refusal turns a root-run owner command into a hard failure
`trader.py:707-709`, `README.md:36-40`.

Scenario: the README gives no exact command line for owner commands, and
`/etc/live-trader/env` is read by systemd as root. If the owner's saved command runs
python as root (for example sourcing the env file under `sudo`), then from 3a4aef8 on
`status`, `resume` and `clear` all exit 1 with a Telegram "do not run as root" alert. That
is the intended behaviour, but the first time he finds out should not be the moment he
needs `resume` or `clear`. It also requires the env file to be readable by `trader` for a
`sudo -u trader` command to work at all; not verified here.

Repair: no code change. Run `status` once on the server after deploy with the real command;
if it is refused, fix the saved command (and the env-file group/mode) before going live.

### LT11-F-3 - info - worst-case step time is now close to `TimeoutStartSec=15min`
`trader.py:84, 110-117, 127`; `deploy/live-trader.service:22`.

Scenario: each GET can now take 3 x 20 s + 2 x 2 s = 64 s. A buy step where every read
times out twice and then succeeds adds up to roughly 14 to 15 minutes by hand count
(about 14 reads, 3 orders, the 3 s re-checks), and the summary adds three more reads.
systemd would then kill the step. This needs a very specific failure pattern; a real outage
fails at the first read after 64 s. A kill is the same as a crash, which the design already
handles (intent saved before the order, next step protects first).

Repair: none needed. If wanted later, lower `GET_TRIES` to 2 or the timeout to 10 s.

### LT11-F-4 - info - a persistent rejection alerts every hour
`trader.py:488-492`.

Scenario: a key without Spot permission is rejected on every hourly step while the signal
is on, so the owner gets one Telegram message per hour. Acceptable: it is the fault he must
fix, and no money moves. No repair.

## "Not repaired" decisions for a ~$50 live start

No disagreement with any of them.

- LT10-F-6 (state write fails during protection): agree. Narrow window, hourly crash alert.
- LT10-F-7 (stale order list after own cancel): agree. Wrong message, no money lost.
- LT10-F-9 (stale candle): agree as a note. A one-line guard is cheap if the file is opened again.
- LT10-F-10 (exponent notation): agree. Not reachable with BTCUSDT's filters.
- LT10-F-11 (`START_EQUITY` trusted): agree, as long as it stays on the go-live checklist.
- `Restart=on-failure` not added: agree. In-call retries plus the hourly step are enough.
