# Fable adversarial review of live-trader e0ab515 (whole repo, pre-live)

- Reviewer model ID: `claude-fable-5-2` (Claude Fable 5.2), subagent, read-only. Date 2026-11-10.
- Commit reviewed: `e0ab515` (HEAD, working tree clean before and after).
- Scope: `trader.py` (749 lines), `deploy/live-trader.service`, `deploy/live-trader.timer`,
  `README.md`, `.gitignore`, all records in `review/` (LT1..LT9, AS, SEC, BN). Tests read
  only where a claim needed checking.
- No network, no Binance call, no credentials, no file in the repository changed.
  Binance behaviour is taken from the code and the repo's own records, not re-verified.

## Commands run

| Command (from `D:\PMP-programs-for-sharawi\live-trader`) | Result |
|---|---|
| `.venv/Scripts/python -m pytest -q -p no:cacheprovider` | 60 passed, 2 skipped (the two Linux-only flock tests) |
| `.venv/Scripts/python -m ruff check --line-length 120 --no-cache` | All checks passed |
| `python -B lt10_probe.py` (throwaway, scratchpad, imports `trader`, no network) | output below |
| `git status --short`, `git rev-parse --short HEAD` | clean, `e0ab515` |

Probe output (filters as in BINANCE_CHECK_AE05593: step 0.00001, tick 0.01, min notional 5;
"real qty" = lot-rounded market buy, minus 0.1% BTC fee, lot-rounded again):

```
spend 10.00 price 76000: gate qty 0.00013 -> PASS; real qty 0.00012 stop-leg 8.66 -> ok; sellable 9.12
spend 8.00 price 76000: gate qty 0.00010 -> PASS; real qty 0.00009 stop-leg 6.50 -> ok; sellable 6.84
spend 6.50 price 76000: gate qty 0.00008 -> PASS; real qty 0.00007 stop-leg 5.05 -> ['stop leg 5.05 USDT too close to minimum order']; sellable 5.32
spend 6.50 price 100000: gate qty 0.00006 -> PASS; real qty 0.00005 stop-leg 4.75 -> ['stop leg 4.75 USDT too close to minimum order']; sellable 5.00
spend 8.00 price 133400: gate qty 0.00005 -> PASS; real qty 0.00004 stop-leg 5.07 -> ['stop leg 5.07 USDT too close to minimum order']; sellable 5.34
spend 8.00 price 137000: gate qty 0.00005 -> PASS; real qty 0.00004 stop-leg 5.21 -> ['stop leg 5.21 USDT too close to minimum order']; sellable 5.48
spend 10.00 price 167000: gate qty 0.00005 -> PASS; real qty 0.00004 stop-leg 6.35 -> ok; sellable 6.68
spend 10.00 price 190000: gate qty 0.00005 -> PASS; real qty 0.00004 stop-leg 7.22 -> ok; sellable 7.60
IncompleteRead is OSError: False | BadStatusLine: False
get_order with truncated body raises: IncompleteRead | TraderError? False
str of tiny qty: 9E-7 | step 10 -> 2E+1
```

Not run / not verified: the two Linux-only lock tests; anything on the server (unit as
installed, file modes, env file, clock, Telegram delivery); any real or testnet order;
any Binance documentation.

## Verdict: GO WITH CONDITIONS

No blocker found. No path to a duplicate buy, and no path where an OCO-protected
position loses its exits without the bot noticing at the next step. The remaining
defects are all "BTC without exits for up to one hour" or "a buy followed by a forced
sale and a stop until `resume`", on a position of about 10 USDT.

Conditions before `MODE=live`:

1. Repair LT10-F-1 and LT10-F-2 (a few lines each), or accept in writing that one failed
   read after a buy leaves that buy without exits until the next hourly step.
2. Repair LT10-F-4 (refuse unknown arguments), or accept that a mistyped command runs a
   real trading step.
3. Run owner commands only as user `trader` (LT10-F-5), never as root.
4. Unchanged from earlier reviews and still required: sub-account with USDT only, fresh
   state directory, `START_EQUITY` = the real balance (about 50; see LT10-F-3 for why a
   much lower value matters), clock synced, Telegram test from the live env file.

## Findings

### LT10-F-1 — major — reads between the buy and its OCO are not retried
`trader.py:466, 478, 483-486, 521, 524` (also `411, 414` after the bot's own cancel).

After a filled buy the bot makes three plain GETs before it sends the OCO: balances
(`_held_after_fill`), `price()` and `avg_price()`. Each goes through `_call` once. One
timeout or HTTP 5xx on any of them raises `Ambiguous`, which nothing on this path
catches, so the step ends with `Trader error (live): GET /api/v3/...`. The BTC just
bought has no exits until the next step, up to one hour later, and the alert text does
not say so. The same happens after the bot cancels its own OCO to re-protect
(`411-414`): there the bot itself removed the protection. 5xx and timeouts cluster in
fast markets, which is when an unprotected hour costs most. The README describes this
window as a crash "normally under a second"; it is in fact any single failed read.
LT1-S-1 named the balance request; its repair covered the OCO request only.

Repair: in `_call`, retry GET requests two or three times with a short sleep when the
outcome is `Ambiguous` (GETs are idempotent, so this is safe; never retry POST/DELETE).
Optional second layer: `Restart=on-failure`, `RestartSec=60` and a start limit in the
unit, so a failed step is repeated after a minute instead of an hour (a step is already
safe to repeat). One test: first `balances()` after a filled buy raises `Ambiguous`,
the OCO is still placed.

### LT10-F-2 — minor — some transport failures escape `_call` as neither `Ambiguous` nor `TraderError`
`trader.py:109-122`.

`_call` maps `OSError` and `ValueError` to `Ambiguous`. `http.client.IncompleteRead`
(truncated body) and `http.client.BadStatusLine` are `HTTPException`, not `OSError`
(probe above), and `urlopen` does not wrap them. A timeout inside `e.read()` at line
113 is raised from inside the `except HTTPError` block, so the next `except` clause
does not see it either. Effects:
- in `_settle` (`501-505`, catches `TraderError` only) the step crashes before open
  orders, balances and protection: the LT3-S-4 repair does not hold for this class;
- on the buy (`454-470`) the reply to a buy that did fill is lost, the immediate
  re-check from LT6-F-3 is skipped, the step crashes, and the fill waits an hour;
- on the OCO (`532-543`) the open-orders re-read is skipped.
No double buy follows (the intent is saved first) and a crash alert is sent, so this is
fail-safe but leaves BTC without exits for an hour.

Repair: `except (OSError, ValueError, http.client.HTTPException)` at line 120, and read
the error body inside its own `try` (on failure treat as `Ambiguous`). Extend
`test_call_places_params_and_maps_errors` with an `IncompleteRead`.

### LT10-F-3 — minor — the pre-buy gate overstates the exit quantity by one lot step
`trader.py:446`.

The gate computes `floor(spend / price * 0.998)`. The real quantity is floored twice:
the market buy fills whole lots, then the 0.1% BTC fee is taken, then the OCO quantity
is floored again, which normally costs one further lot. So on a first trade the real
OCO is one step (about 0.76 USDT at 76,000) smaller than the gate assumed. The gate
passes trades whose real stop leg then fails the 5.25 USDT check in `_protect`; the bot
buys, sells at once at market, and stops until `resume` (fees and spread lost). In one
probed case (6.50 USDT at 100,000) the sellable amount is exactly 5.00 USDT, so a small
price fall leaves it as "unprotected and below Binance's minimum to sell".

Not reachable with `START_EQUITY` 50 at today's price: the 80% halt keeps the spend at
8 USDT or more, which is fine up to about 133,000 USDT per BTC. It becomes reachable
(a) after the README's own restart procedure "lower `START_EQUITY`, then `resume`"
(spend near 6.5 USDT), or (b) with the spend near 8 USDT and BTC between about 133,400
and 138,000. Earlier records (FABLE_CHECK_AE05593, LT6-BN-6) checked where the gate
refuses, not whether a passing gate guarantees a placeable OCO.

Repair: `guess = exits(price, floor_to(spend / price, step) * (1 - FEE_MARGIN), f)`.
One test with spend 6.50 at 76,000: no buy is sent.

### LT10-F-4 — minor — an unknown or mistyped argument runs a real trading step
`trader.py:685-707`.

Only exact matches are commands. `trader.py clear` (id forgotten), `trader.py stauts`,
`trader.py stop`, `trader.py --help` all fall through to `bot.step()`. In live mode
with the signal on and the account flat, that is a real market buy at a moment the
owner did not intend, from a command he believed was harmless.

Repair: if `sys.argv[1:]` is non-empty and not a known command, print the usage and
return 2. One test.

### LT10-F-5 — minor — an owner command run as root breaks the state file for the bot
`trader.py:336-343, 682`.

`save` writes a new file and renames it over `state.json`. Run as root (the natural
mistake on a server where `trader` has no login), `resume` or `clear` leaves
`state.json` owned by root with mode 0600. Every later timer step then fails at
`self.state()` with `PermissionError`, which is not a `TraderError`: hourly "Trader
crashed" alerts and no settle, no protection and no trading until the owner fixes the
owner of the file. An open OCO on Binance keeps working; BTC waiting for protection
does not get it.

Repair: at the top of `_run`, refuse when `os.geteuid() == 0` (POSIX only), or when the
state directory exists and belongs to another uid. Say it in the README.

### LT10-F-6 — minor — a failed state write stops protection
`trader.py:495, 530-531, 569-570`.

LT2-S-3 made the log best effort so that "a log failure never stops protection". The
state write is not: `_protect` saves the OCO intent before sending, `_done` saves after
a fill, and an `OSError` there (disk full, read-only remount; the server is shared with
another service) ends the step. If it happens after the buy intent was saved, every
later step crashes at the same save and the BTC is never protected until the disk is
fixed. The window is narrow (the disk must fail between the pre-buy save and the
post-fill save), and the owner gets an hourly crash alert.

Repair: in `_protect` only, catch `OSError` around the intent save, alert, and place the
OCO anyway. That is safe: the bot recognises its OCO by the `lt-tp-`/`lt-sl-` prefix,
not by the saved intent. Buys must keep refusing without a saved intent.

### LT10-F-7 — minor — stale order list and stale `entry` after the bot cancels its own OCO
`trader.py:398-423, 460-466, 476-478`.

After a confirmed cancel, `free` is re-read but `orders` and `bal` are not. If the BTC
left is below the minimum (a take-profit leg that filled almost completely), line 419
still sees the old `orders.ours`, so `entry` is not removed and "trade closed" is not
reported; the step goes on to `_maybe_enter` and may buy in the same step. If that buy
fills, `entry` is overwritten and all is well. If it does not fill, or its outcome is
unknown, lines 460, 462 and 476 read the old `entry` as "this buy filled": `_protect`
runs on dust, sets a false `block`, sends "unprotected and below Binance's minimum",
and the "buy outcome unknown" alert is never sent. No money is lost; the owner gets a
wrong message at the moment he most needs a right one. LT7-F-1 holds otherwise.

Repair (smallest): after a confirmed cancel, if `free * price < min_notional`, return
"exits cancelled; checking again next step" instead of falling through.

### LT10-F-8 — minor — a definite buy rejection is silent
`trader.py:467-470`.

A rejected buy is logged and returns "flat; buy rejected" with no alert. A live key
without the Spot-trading permission, or with a symbol restriction, passes every signed
GET and fails only on the order: the bot then looks alive (three summaries a day) and
never trades. The owner sees it only if a rejection falls in a 06/12/18 UTC step.
No money at risk.

Repair: `self.alert(...)` with the error text on this branch (the text is Binance's
error body, at most 300 bytes, no secret).

### LT10-F-9 — note — the signal does not check that the last closed candle is recent
`trader.py:193-201`.

`signal` requires 168 closed candles but not that the newest one closed within the last
hour, nor that the series has no gap. After an exchange outage or a stale kline reply
the bot would buy on an old close. Repair if wanted: raise `TraderError` unless
`now_ms - closed[-1][6] < 3_600_000`.

### LT10-F-10 — note — `str(Decimal)` can produce exponent notation in order parameters
`trader.py:162, 167, 172-176, 183-190`.

`floor_to(25, "10")` gives `2E+1` and a quantity below 0.000001 gives `9E-7` (probe).
Binance would reject such a parameter. Not reachable with BTCUSDT's filters (step
0.00001, tick 0.01); it matters only if filters change or the symbol does. Repair if
wanted: `format(x, "f")` where order parameters are built.

### LT10-F-11 — note — `START_EQUITY` is trusted as typed
`trader.py:312-314, 434, 699`.

Only "positive" is checked. A value left far too low (for example 1) switches the 80%
halt off; a value left from testnet halts at once (safe). Together with LT10-F-3 a
low value also opens the buy-then-forced-sale case. Operational: the owner sets it to
the real balance at the switch and after any deposit. A cheap code guard would be to
refuse the first step if `START_EQUITY` is below half or above twice the account value.

## Earlier repairs re-checked

Hold as recorded (by reading; the tests named in the adjudications pass):
LT1-S-2/S-8 (intent saved before the buy), LT2-S-2/S-4 and LT3-S-1 (incomplete OCO or
uncovered BTC is cancelled and re-protected), LT3-S-2/S-3 (any pending intent blocks new
trades; -2013 never clears one), LT3-S-6 (forced sale sets `block`), LT4-S-2 (non-final
replies stay pending), LT5-S-1 (own open market order does not pause protection),
LT6-F-5 and LT7-F-3 (fsync of file and directory), LT6-F-6/BN-1 (-1006/-1007 are
ambiguous), LT6-SEC-1 and AS-2 (no token or key in error text), AS-1 (start-up failures
alerted), LT8-OWN-1 (live refuses without Telegram), LT9-R-1 (summary trusts only a
complete covering OCO), testnet-only commands refuse live.

Hold only in part:
- LT3-S-4 ("a query error never stops recovery") and LT6-F-3 ("ask again at once")
  cover `TraderError` only; see LT10-F-2.
- LT1-S-1 (failures between buy and OCO): the read failures it named are still not
  handled; see LT10-F-1.
- LT7-F-1: wrong again when `entry` is stale; see LT10-F-7.

Not re-reported (accepted or declined earlier, unchanged): LT5-S-2 leftover below the
minimum, LT6-BN-3 OCO 4xx means sell and stop, LT6-BN-5, LT6-BN-7, LT7-F-2 balance lag,
LT1-S-10 env-file secrets, the service hardening left out in LT6-SEC-5.

## Checked and found sound

Signing and request construction; 4xx vs 5xx split; single-instance lock on Linux
(including owner commands); closed-candle selection at :02 with a synced clock; tick
rounding direction (take down, stop up); quantity strings for BTCUSDT; `classify`
(two legs, one list, one tag, equal quantity, nothing executed); no secret in logs,
alerts, state or `status`; unit runs as `trader` with `ProtectSystem=strict`,
`StateDirectory`, `UMask=0077`, `TimeoutStartSec`; timer cannot start a second step
while one runs.
