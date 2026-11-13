# Fable review of multi-coin slices S4 and S5 at 9f0b28e

- Reviewer model: Claude Fable 5.2, model ID `claude-fable-5-2` (independent adversarial reviewer; the author is Claude Opus 5.5).
- Date: 2026-11-13.
- Diff range: `git diff e8529e7..9f0b28e -- trader.py tests` (S4 = a9a737f, S5 = 9f0b28e), read with the whole `trader.py` (1092 lines) and against `git show main:trader.py`.
- Branch `claude/gallant-clarke-0nme36`, HEAD 9f0b28e, working tree clean at the start. Nothing in the repository was changed except this file. No network, Binance or server contact.

## Commands run and results

| Command | Result |
|---|---|
| `python -m pytest -q -p no:cacheprovider tests` (Windows, project venv) | 139 passed, 2 skipped (the Linux-only fcntl lock tests) |
| `python -m ruff check --line-length 120 .` | All checks passed |
| Mutation probe: 32 single-line wrong versions of `trader.py`, each run against the unchanged tests on a scratch copy (outside the repository) | 28 caught, 4 not caught (M13, M14, M22, M30; see MC3-F-4) |
| Behaviour probes A to P against the tests' own `Fake`/`Multi` exchange (scratch folder) | outputs quoted in the findings |

Probe scripts were written only in the session scratch folder and are not part of the repository.

## What I could not verify

- Anything on the real exchange: the response shapes of `ticker/price` and `openOrders` without a symbol, and of `exchangeInfo`, are inferred from the code, the tests and `BINANCE_CHECK_MULTI_C050A3A.md`. They match what the code reads (`symbol`, `price`, `status`, `ocoAllowed`, `filters[].filterType`). No real filter type is named `SYMBOL`, so the pseudo-filter key does not collide with any filter I know of.
- What Binance returns for a delisted pair (absent from `ticker/price`? `exchangeInfo` answering -1121?). The record itself lists this as not checked. MC3-F-1 and MC3-F-10 depend on it.
- Whether the testnet or live account has open orders on symbols other than BTCUSDT: `status` shows BTCUSDT orders only (MC3-F-5).
- Whether Binance (testnet especially) omits hourly candles for hours without trades. If it does, the new stale-candle check would raise errors on quiet testnet pairs.
- The two Linux-only lock tests (skipped here) and behaviour under real timeouts.

## Verdict: GO WITH CONDITIONS

No blocker and no major finding. I found no path that buys twice, exceeds the trade cap or the 50% cap, sends an order to a halted coin, or lets one coin's error skip another coin's protection. The claim "the balances read at the start are still current at buy time" holds on every path I traced.

Conditions:

1. Before this branch runs on the server (still BTC only): check that the account has no open order on any symbol, not only BTCUSDT (MC3-F-5). Otherwise the bot pauses new trades and alerts every hour.
2. Before the BTC-only env guard is removed (S6): repair MC3-F-1, MC3-F-2 and MC3-F-3, and add the tests in MC3-F-4.
3. Before several coins are enabled: raise `TimeoutStartSec` as the plan's S7 says (MC3-F-8).

## Findings

| ID | Severity | Where | One line |
|---|---|---|---|
| MC3-F-1 | minor | trader.py:659-666, 711 | A coin with no price: dust of it alerts every hour and blocks all new trades; a held one counts as 0 and can trigger a false 80% halt |
| MC3-F-2 | minor | trader.py:1028 (with 389-391) | `status` now fails with an error alert when the newest candle is stale, exactly when the owner needs it |
| MC3-F-3 | minor | trader.py:748 | An `avgPrice` error in the pre-buy gate is not per coin: the step fails, later coins are not tried, the message names no coin |
| MC3-F-4 | minor (tests) | tests/test_trader.py:1310-1650 | Four wrong versions pass the tests; the Multi fake gives every coin BTC's filters; some planned tests are missing |
| MC3-F-5 | info (deploy condition) | trader.py:610, 628-633 | BTC-only behaviour differs from main in listed ways; an open order on any other symbol now pauses new trades |
| MC3-F-6 | info | trader.py:634-637 | A crash on one coin hides the other coins' error texts in the alert |
| MC3-F-7 | info | trader.py:760 | Message "2 of 3 trades open; ; equity 49.98" when every listed coin is held |
| MC3-F-8 | info | deploy/live-trader.service:23, trader.py:72 | 15 min systemd timeout against a 10 min entry deadline plus the calls after a buy |
| MC3-F-9 | info | trader.py:663-664 | A halted coin with a complete OCO is called protected without the coverage check |
| MC3-F-10 | info | trader.py:621, 624-625 | If `exchangeInfo` rejects a delisted pair, the step errors every hour and nothing is bought until the owner acts |

## Claims checked and found to hold

1. **Isolation (claim 1).** Each coin runs in its own `try` (trader.py:619-627). Probes C1 and C2: a `RuntimeError` in `oco_sell` or in `cancel` on BTC still gave ETH its OCO, and the `RuntimeError` was re-raised after the loop (so `main` sends the crash alert). TraderErrors are joined and raised (exit 1). Outside the per-coin `try` there are only the steps that were global before: settling pending orders and the three account-wide reads.
2. **Entry gating (claim 2).** `_guard` returns `None` only from the halted-and-empty branch (line 662) and from the final fall-through without a cancel (line 697); it returns a text ending in `PROTECTED` only from lines 664 and 674. None of these four sends an order or re-reads balances. Every path that sends an order returns another text ("protected", "closed at market", "OCO cancelled, ...", "cancel unresolved, ...", the sell texts), and none of those ends in "protected trade open". Settling pending orders happens before the balances are read. Probe O: a lost buy reply is settled and protected in step 2, and ETH is bought only in step 3. Mutations M2 and M17 (weaker gates) are caught by the tests.
3. **Caps (claim 3).** The trade cap, the 50% cap, one buy per step, list order, gate fall-through, the deadline, the one-lot-lower gate and the stale-candle check are all present and each is caught by a test when removed (M1, M3, M4, M5, M6, M12, M21, M28, M29). The clock is read after the klines reply (line 736).
4. **Scopes (claim 4).** Pending blocks entries globally (line 702); LT2-S-6 is per symbol (line 888); a foreign order returns before any action on that coin, stops entries everywhere and gives one alert (lines 656, 628-633); non-USDT or malformed symbols are never managed (`pair`, line 179). STOP, halt and `block` are read only in `_maybe_enter`.
5. **managed()/pair() (claim 5).** `_protect` records `pos` for adopted coins (line 847); probe P shows a coin outside `COINS` that is known only by one leg of this bot's OCO being managed, re-protected and recorded. A halted or price-less coin returns before any order (lines 659-666).
6. **Binance reads (claim 7).** Consistent with the recorded shapes; `test_new_reads_send_the_right_requests` pins the request parameters.

## Findings in detail

### MC3-F-1 (minor): a coin with no price

File: trader.py:659-666 and 711.

(a) Dust. When the coin is missing from the all-symbol price list, the "nothing held" test is `total == 0`. With a price it is "worth less than the minimum order". After almost every trade a few cents of the coin remain (fee and rounding), so `total == 0` is rarely true.

Probe A (`COINS=BTC,ETH`, 0.00001 BTC of dust, BTCUSDT absent from prices), two steps:

```
['BTC not trading now; no orders sent', 'BTC not trading now; no orders sent']
alerts: 'Trader cannot protect 0.00001 BTC now: BTCUSDT is not trading. Check Binance.' (each step)
ETH orders: []
```

Impact: an alert every hour about one cent, and no new trade on any coin until the owner removes that coin from `COINS`. No money is lost. If the coin still has a `pos` entry (exit-only), removing it from `COINS` does not help.

(b) Equity. A coin without a price counts as 0 (`prices.get(m.symbol, Decimal(0))`, line 711).

Probe J (10 USDT of ETH held under a complete OCO, 39 USDT, start 50, ETHUSDT then missing from prices):

```
'equity 39.00 < 0.80 x start 50'   block saved; alert 'Trader stopped new trades: account 39.00 USDT is below 80% of 50.'
```

The true account is about 49. The false `block` stays until the owner runs `resume`.

Both need a pair that Binance still describes in `exchangeInfo` but leaves out of `ticker/price`. I could not verify that this state exists.

Minimal correction: (a) in the halted branch, when `price is None`, treat the coin as nothing held if it has no order of ours and no `pos` entry; (b) in `_maybe_enter`, if a managed coin with a non-zero balance has no price, return "cannot value the account, no new trade" instead of running the halt test.

### MC3-F-2 (minor): `status` fails on stale candles

File: trader.py:1028; the check is at 389-391 (added in S5).

`status` calls `signal()` first. With LT10-F-9, `signal()` raises `TraderError` when the newest closed candle is an hour old or more. Probe M:

```
RAISED TraderError newest closed candle is 60 min old
```

In `status` this goes to `main`: a Telegram "Trader error" alert, exit 1, and no balances or open orders printed. Stale candles mean Binance has halted the pair or has an outage, which is when the owner most needs `status`. On main, `status` printed in this situation.

Minimal correction: in `status`, catch `TraderError` around the `signal()` call and print `"buy_signal": null` with the reason. S6 rewrites `status`; the repair can go there, but it must not be forgotten.

### MC3-F-3 (minor): a gate error is not per coin

File: trader.py:748.

Klines and signal errors are caught per coin (lines 734-739). The `avg_price` read inside the gate is outside that `try`. Probe N (`avgPrice` fails for BTC with HTTP 429, ETH has a signal):

```
['RAISED TraderError: HTTP 429']   ETH orders: []
```

Impact: the step exits 1, ETH is not tried, and the alert does not name the coin. No money at risk; the next step tries again. The plan (2.5) says an error on one symbol while looking for an entry means skip that symbol.

Minimal correction: move the gate (lines 746-748) into the same `try` as the klines read.

### MC3-F-4 (minor, tests): gaps in the new tests

The new tests are strong on the main rules: 28 of 32 wrong versions were caught. Not caught:

| Mutation | Meaning |
|---|---|
| M13 | `_holds` checks only `pos` (line 766) |
| M14 | `_holds` checks only the balance |
| M22 | the deadline no longer measures from the start of the step (line 754) |
| M30 | the halted branch treats dust as a holding even when a price exists (line 661) |

Probe K shows the balance clause matters: a legacy OCO without a `pos` entry is not re-bought only because of it. No test covers that.

Missing from the plan's S4/S5 test list:

- `oco_sell` or `cancel` raising on coin 1 (only `filters` is tested; my probes C1 and C2 pass);
- halt and `block` with two unprotected coins (only STOP is tested);
- an exposure-cap test that does not depend on the 3-trade sequence.

Fidelity of the `Multi` fake:

- Every coin gets BTC's filters, and `market_buy` floors to 0.00001 for every coin. XRP's real step (0.1) and tick (0.0001) are never exercised, so the one-lot-lower gate is tested with BTC's step only.
- Fills are at exactly the last price.
- `market_sell` does not credit USDT, and OCO fills are not simulated. A bug that used a stale USDT balance after a sale could not be seen through this fake. I found no such bug by reading.
- A delisted coin keeps answering `filters` (see MC3-F-10).

Minimal correction: one test per uncaught mutation, per-coin filters in `Multi` (at least XRP's step and tick from the Binance record), and the three missing tests.

### MC3-F-5 (info, deploy condition): BTC-only behaviour compared with main

With `COINS` and `MAX_OPEN_TRADES` unset, the same buy, OCO and emergency-sell requests are sent in the same situations, except as listed. All look intended; none loses money.

1. **All-symbol open orders.** main read BTCUSDT's orders only. Now an open order on any symbol stops new BTC trades and alerts every hour. Probe D (config BTC, 1; a manual limit order on ETHUSDT):
   ```
   'paused: open orders not placed by this bot (ETHUSDT)'   BTC orders: []
   ```
   BTC protection still runs. `status` and the server check show BTCUSDT orders only, so the record cannot show whether the account has other orders. This is condition 1.
2. Request weight per step rises (all-symbol `openOrders` 80, all-symbol prices 4); far below the limits.
3. Adopted BTC now gets a `pos` entry, a "BTC trade closed" alert when it ends, and re-protection from the recorded entry price instead of the then-current price. This is better: main moved the stop down on each re-protection.
4. LT10-F-7: after a cancel that leaves only dust, main could buy in the same step; now it waits one step.
5. LT10-F-9: a stale candle is an error (exit 1, alert) instead of a trade or a "flat" line; it also affects `status` (MC3-F-2).
6. LT11-F-1: the gate is one lot stricter. At BTC near 69,300 a buy needs about 34.7 free USDT instead of about 31.2. With a start of 50 the 80% halt (40) comes first.
7. A step slower than 600 s buys nothing.
8. If BTCUSDT is not `TRADING` or OCO is not allowed: no orders are sent and an alert goes out if BTC is held without exits. main would have tried, been rejected, and set `block`.
9. The 50% cap exists but cannot bind with one coin.
10. Per-coin error texts start with "BTC: "; the pause text names the symbol.
11. Order of reads: settle, open orders, prices, balances, then filters (main read filters first).

### MC3-F-6 (info): a crash hides other coins' errors

File: trader.py:634-637. Probe I (RuntimeError on BTC, HTTP 429 on ETH, SOL held): SOL was protected, but only `RuntimeError` was raised; ETH's error text reaches neither the alert nor the log. The crash alert still fires, so nothing is silent. Correction: log the collected errors before `raise crash`.

### MC3-F-7 (info): empty note

File: trader.py:760. Probe G: `'2 of 3 trades open; ; equity 49.98'`. Cosmetic; this text goes into the summary message.

### MC3-F-8 (info): systemd timeout

`TimeoutStartSec=15min`, timer at minute 02. The entry deadline is 600 s; after it passes, a buy with its balance, price and OCO calls can take several more minutes in the worst case (each GET up to 64 s). A step killed between the buy and the OCO leaves the coin without exits until the next step (under one hour; the next step protects it first). The plan's S7 raises the timeout to 30 min; that must land before several coins are enabled.

### MC3-F-9 (info): halted coin, complete OCO, uncovered coins

File: trader.py:663-664. For a halted coin a complete OCO returns "... protected trade open" without the `extra > 0 and whole` coverage test used for trading coins (line 673). Probe F: 100 USDT of BTC free beside the OCO while halted gave no alert, and the step went on to the entry checks. Coins cannot arrive by trading during a halt, so this needs a deposit. Correction: apply the same coverage test and alert when it fails.

### MC3-F-10 (info): delisted pair where `exchangeInfo` fails

`BINANCE_CHECK_MULTI_C050A3A.md` records -1121 for an unknown symbol. If a delisted pair answers the same, probe B applies:

```
'RAISED TraderError: BTC: GET /api/v3/exchangeInfo: HTTP 400 ... -1121 ...'   every step; ETH orders: []
```

The other coins are still protected, the owner is alerted every hour, and nothing is bought until the coin leaves `COINS`. For an exit-only coin with a `pos` entry it lasts until the state file is edited by hand. This matches the plan ("alert; no entries that step") and is loud, not silent. The test `test_delisted_coin_does_not_fail_the_step` models the other, unverified case (prices absent, `exchangeInfo` fine). The README (S7) should say what to do.

## Summary for the owner

I tried to break the two new parts (protecting several coins, and holding up to three trades) and did not find a way to lose money, buy twice, go over the limits, or leave a coin without its exit orders because another coin had a problem.

What I did find is small:

- In a rare exchange situation (a coin that Binance no longer prices), the bot would send you a warning every hour about a cent of leftover coin and stop opening trades, or wrongly decide the account fell below 80%. It would not lose money. It should be fixed before several coins are switched on.
- The `status` command now stops with an error when Binance's price data is old, which is when you would want it most. A small fix.
- A few tests are missing; the code behaved correctly in my own checks of those cases.

One thing to do before putting this version on the server, even for BTC only: make sure the Binance account has no open orders on any coin, not only BTC. The new version looks at all of them, and any order it did not place makes it stop opening trades and message you every hour (it still protects what it holds).

Multi-coin trading stays switched off in this version (the env file must still say BTC only), so none of the small findings can affect real money today.
