# Plan: trade several coins instead of BTC only (live-trader, from ef3c839)

Read-only planning; no file was changed. I read `/home/user/live-trader/trader.py`, `README.md`, `tests/test_trader.py`, `deploy/*`, and the review records (LT10/LT11, the e0ab515 adjudication, the Binance check, the server check, the testnet cycle). I ran no tests.

Binance facts marked **[confirm]** are from memory, not from the docs. They need a docs-check record (like `review/BINANCE_CHECK_AE05593.md`) before any code is merged.

---

## 1. Recommendation on scope (owner section)

**Ten coins is not sensible with $50. A watch list of up to 5 coins with at most 3 trades open is.**

- **Why only 3 trades fit.** Binance refuses orders under about 5 USDT, and the stop order must clear that with a margin. With 20% of free USDT the trades are $10, $8, $6.40; the fourth ($5.12) cannot have a valid stop. After some losses (account near $40) only 2 fit.
- **More coins is mostly the same bet, bigger.** Altcoins move with BTC. When BTC is above its average, most coins are too, so the first 3 on the list get bought and the rest wait. When the market drops, all 3 stops tend to hit together.
- **What it costs.** Today one stop loses about $0.50. Three stops at once lose about $1.20 to $1.50 (about 3% of the account), more if a fast drop fills below -5%. More trades also means more fees and more Telegram messages.
- **The rule is still not shown to make money.** More coins means more deals, not more profit.

Recommended settings:

| Setting | Recommendation | Why |
|---|---|---|
| Watch list | Up to 5 large coins: BTC, ETH, SOL, XRP, optionally BNB. First live step: BTC and ETH only. | Liquid, small spreads, low delisting risk. No meme or very cheap coins. |
| Open trades at once | `MAX_OPEN_TRADES=2` first, then 3. The code refuses more than 3. | 3 is the natural limit at $50; a fixed limit stops it growing silently if money is added. |
| Trade size | Keep 20% of free USDT. | It is the reviewed rule; no new sizing logic. |
| Total exposure | No new buy if coins held plus the new buy would exceed 50% of account value. | Independent second check; 3 trades at 20% reach 48.8%. |
| New buys per hour | One at most. | Keeps each step short and spreads entries. |
| Which coin first | Order of the list. | Ranking by "strongest" would be a new strategy. |

To really hold 10 trades at once needs roughly $200 or more and a different sizing rule. That is a later, separate change.

---

## 2. Design (implementer section)

### 2.1 Config (env file `/etc/live-trader/env`)
- `COINS=BTC,ETH,SOL`: base assets, quote fixed to USDT. **Unset means `BTC`, which is today's behaviour** and is the rollback switch.
- `MAX_OPEN_TRADES=1` by default.
- `load_config(env)` is a pure function that raises `TraderError` for:
  - fewer than 1 or more than 10 coins, or duplicates;
  - names not matching `^[A-Z0-9]{2,10}$`;
  - USDT or stablecoins (small deny-list: USDC, FDUSD, TUSD, DAI, USDP);
  - `MAX_OPEN_TRADES` outside 1..3.
- Code constants, not env: `MAX_OPEN_CEILING = 3`, `MAX_EXPOSURE = Decimal("0.50")`, `ENTRY_DEADLINE_S = 600`.
- **Managed set** = `COINS` ∪ symbols with a position or pending intent in state ∪ symbols with open `lt-` orders. A managed symbol not in `COINS` is **exit-only**: protected, never bought. Removing a coin from the list can therefore never orphan a position.

### 2.2 Symbol plumbing
- Replace `SYMBOL, BASE, QUOTE` (`trader.py:55`) with `QUOTE = "USDT"` and a frozen `Market(symbol, base)`.
- Every `Binance` method takes `symbol`: `klines`, `filters`, `price`, `avg_price`, `cancel`, `get_order`, `market_buy`, `market_sell`, `oco_sell`.
- `filters(symbol)` also returns `status`, `ocoAllowed`, `isSpotTradingAllowed`, `quoteOrderQtyMarketAllowed` and `quoteAsset`.
- Add `prices()`: `/api/v3/ticker/price` with no parameter, returning a dict. A delisted symbol is then simply absent, instead of a 400 that fails the whole call **[confirm weight, about 4]**.
- `open_orders(symbol=None)`: no symbol at the start of the step (also sees orders on unlisted symbols; weight about 80 **[confirm]**); with a symbol for the re-reads after the bot's own cancel or OCO.
- Call `exchangeInfo` once per symbol, each in its own `try`. A multi-symbol request fails entirely on one invalid symbol **[confirm]**.
- All order parameters use `format(x, "f")`, not `str(x)`. This repairs LT10-F-10, which becomes reachable with other step sizes: `floor_to(25, "10")` gives `2E+1`.

### 2.3 Client order ids
- Format: `lt-<kind>-<BASE>-<hex>`. Kinds: `lt-tp-`, `lt-sl-`, `lt-oco-`, `lt-buy-`, `lt-sell-`, `lt-buy-cycle-`, `lt-sell-flatten-`.
- One helper `cid(prefix, base, n_hex)` asserts `^[a-zA-Z0-9-_]{1,36}$` **[confirm the 36 limit]**.
- With base at most 10 characters: tp/sl 33, oco 34, buy 34, sell 35 (all 16 hex); cycle 36 (12 hex); flatten 35 (8 hex).
- `classify()` keeps `startswith((TP_ID, SL_ID))`, so **legacy `lt-tp-<hex>` legs on BTCUSDT are still "ours"**. The one-tag check `split("-", 2)[2]` still works because the tag is now `BASE-hex`.
- New check: a tag with a base that differs from the order's `symbol` base makes the order foreign.
- Pending intents store `symbol`. `get_order` needs it; the id is not parsed for it.

### 2.4 State v2 and migration
Current file: `{"pending":[{kind,id,at,asked?}], "entry":"<price>", "block":"..."}`.

New file:
```
{"v": 2,
 "pending": [{"kind","id","at","symbol","asked"?}],
 "pos": {"BTCUSDT": {"entry": "76100.09"}},
 "block": "..."}
```
- Pure `migrate(st)`, called inside `Bot.state()`:
  - no `v`: move `entry` to `pos["BTCUSDT"]["entry"]`; give every pending intent without `symbol` the value `"BTCUSDT"`; keep `block`; set `v=2`;
  - `v` above 2: `TraderError` (never guess at a newer file).
- It is idempotent and in memory; it is persisted by the next normal `save()`, which stays atomic and fsynced.
- Before the first v2 save, copy the old file once to `state.v1.json` if that does not exist.
- Rollback: stop the timer, restore `state.v1.json`, check out the old commit. The old code reading a v2 file would lose `entry` and protect from the last price, so rollback must restore the backup.
- History: f179e10 removed an unused migration. This one is justified only while a v1 file can exist on the server; delete it after a server check records a v2 file.
- Still recommended: switch when flat with no pending orders, so the migration is a safety net.

### 2.5 Step order (`Bot._step`)
1. **Lock, state, config.** Unchanged lock; build the managed set.
2. **Global reads.**
   - Per-symbol `filters` (a failure marks that symbol "unavailable" and the step continues).
   - `_settle` every pending intent with its symbol (already swallows `TraderError`).
   - Global `open_orders()`, `prices()`, `balances()`. A failure of these three fails the step as today.
3. **Phase A: protect every managed symbol, each in its own `try`.** This is the per-symbol version of today's lines 408-442.
   - Foreign order on this symbol (LT5-S-1 exemption kept): no action on this symbol; other symbols continue.
   - OCO complete and covering: "protected".
   - Otherwise cancel, re-read that symbol, re-protect.
   - Coin without exits: `_protect`, falling back to `_sell_all`.
   - Position closed: pop `pos[symbol]`, alert "ETH trade closed".
   - STOP file, halt and `block` never apply in this phase.
   - A `TraderError` or any other exception on one symbol is recorded and the loop continues. After the loop: one combined alert and exit 1, or re-raise the first non-`TraderError` so the crash alert (AS-1) still fires.
   - Symbol unavailable or not `TRADING`: send no orders. If it holds an unprotected amount, alert "cannot protect X now".
   - Each symbol ends as `clean` (flat or protected by a complete OCO) or `unclean` (anything else).
4. **Phase B: at most one new entry.** Gates in this order:
   1. every symbol clean;
   2. no pending intent anywhere (global, LT3-S-2);
   3. no `block`;
   4. no STOP file;
   5. elapsed time under `ENTRY_DEADLINE_S`;
   6. re-read `balances()` (Phase A may have changed USDT);
   7. equity = USDT + Σ managed coin total × price; below 80% of `START_EQUITY` sets `block` and alerts;
   8. open trades under `MAX_OPEN_TRADES`;
   9. coin value + spend at or under 50% of equity.
   
   Then, for each coin in `COINS` order that is flat, `TRADING` and `ocoAllowed`:
   - read klines and compute the signal; any error on one symbol means log and skip it;
   - on the first coin with a signal, run the pre-buy gate; if the gate refuses, try the next coin;
   - save the intent, buy, `_protect`. Then stop: one buy per step.
- "Open trade" = a symbol with our orders, or a `pos` entry, or base value at or above min notional. "Flat" = none of these; dust below the minimum is allowed and joins the next trade's exits, as today.
- Fold in three repairs, because these lines are rewritten anyway and smaller trades make them reachable:
  - **LT11-F-1**: gate on one lot fewer. The $6.40 third trade sits near the limit; for BTC at about 76,000 it is refused, which is correct.
  - **LT10-F-9**: newest closed candle must have closed within the last hour (halted or delisted symbols).
  - **LT10-F-7**: after a confirmed own cancel that leaves dust, return for that symbol instead of falling through.

### 2.6 Scopes

| Thing | Scope | Reason |
|---|---|---|
| Pending or uncertain order | Blocks new entries **globally**; never blocks protection | An unknown buy means unknown free USDT |
| "Never a second emergency sell while one is unconfirmed" (LT2-S-6) | **Per symbol** | An unclear ETH sell must not stop the SOL emergency sell |
| Foreign order | No action on **that symbol**; no new entries **anywhere**; one alert naming the symbols | Other coins must still be protected |
| `block` (forced sale, halt), `resume` | Global | Simple, conservative |
| STOP file | Global, new entries only | Unchanged. To stop one coin, remove it from `COINS` (it becomes exit-only) |
| `clear ID` | Unchanged | Ids are unique |
| 80% halt | Whole account: USDT + all managed coins | |

### 2.7 Owner surface
- **Sub-account rule (README):** the sub-account holds only the bot's USDT and none of the listed coins. Every listed coin in it is treated as the bot's. Place no orders there yourself. If BNB is on the list, do not hold BNB for fee discounts: the bot would put exits on it.
- **`status`:** per coin (balance, value, signal, close, SMA, open orders), total `usdt_plus_coins_value`, open trades of max, and `pending` and `block` from state (read-only).
- **Alerts:** every text names the coin, replacing the literal "BTC". One combined alert per step for errors.
- **Summary at 06/12/18 UTC:** same three global reads; one line per open trade with take and stop. LT9-R-1 applies per coin: only a complete, covering OCO is trusted; otherwise "WARNING: SOL held without complete exit orders". Add a "small leftovers" line and "Open trades 2 of max 3". It still never raises.
- **`testnet-flatten`:** all listed coins.
- **`testnet-cycle [COIN]`:** one coin, or all listed coins in turn, each with today's guarantees (refuse if any open order, temporary state, clean up on any error). The argument is validated against `COINS`; anything else is still refused (LT10-F-4).
- **Rate limits [confirm]:** a 5-coin step is roughly 5×20 (exchangeInfo) + 80 + 20 + 4 + 5×2 (klines) + a few order reads, under 300 weight against about 6000 per minute. No throttling is needed, even for 10 coins.
- **systemd:** worst case grows with coins (each GET up to 64 s, LT11-F-3). Raise `TimeoutStartSec` to 30min and rely on `ENTRY_DEADLINE_S` so a slow step never buys on a stale signal. Update the unit and timer descriptions.

---

## 3. Safety properties to preserve, and new failure modes

**Preserve (each needs a test that still passes or a multi-coin version):**
- File lock, also for owner commands.
- Intent saved before any order (LT1-S-2/8).
- Only GETs retried (LT10-F-1).
- Ambiguous versus rejected (LT6-BN-1, LT10-F-2).
- Uncertain orders stay pending and block only new trades (LT3-S-2..4, LT4-S-2).
- Own open market order is not foreign (LT5-S-1).
- Only a complete, covering, own OCO counts (LT2-S-2/4, LT3-S-1).
- Protection ignores STOP, halt and block.
- Forced sale sets `block` until `resume` (LT3-S-6); the sale is verified (LT1-S-7).
- fsync of file and directory (LT6-F-5, LT7-F-3).
- No secrets in text (AS-2, LT6-SEC-1).
- Start-up and crash alerts (AS-1).
- Live refuses without Telegram (LT8-OWN-1).
- Root and unknown arguments refused (LT10-F-4/5).
- Buy rejection alert (LT10-F-8).
- Summary rules (LT9-R-1..5).
- Testnet-only commands refuse live.
- Log failure never stops protection (LT2-S-3).
- Still not repaired, to be restated: LT10-F-6 and LT10-F-11.

**New failure modes and handling:**

| Failure | Handling |
|---|---|
| One symbol's API error or bug skips protecting the others | Per-symbol `try` in Phase A; errors collected; exit 1 at the end |
| Delisted or invalid symbol | Per-symbol `exchangeInfo`; all-symbol price call; symbol "unavailable"; alert; no entries that step |
| Trading halted (`status` not `TRADING`) | No orders sent; alert if unprotected; an existing OCO stays on Binance |
| New listing with fewer than 168 candles, or stale candles | Skip that symbol only |
| Dust in many coins | Was "at most one amount under 5 USDT" (LT5-S-2); now up to one per coin. Counted in equity, shown in the summary. Needs the owner's written re-acceptance |
| Correlated stops | Trade cap, exposure cap, one entry per hour; README states the loss figure |
| Coin removed from `COINS` while held | Exit-only |
| Env typo | Validation and code ceilings. A config error stops the step with an alert, so run `status` after every env edit |
| Step too slow | Entry deadline; longer systemd timeout |
| Alert flood | One combined message per step |
| Testnet account pre-filled with many coins | `testnet-flatten` for all listed coins before the first step |
| Stale snapshot (a take profit fills mid-step) | Conservative: counts as open; corrected next step |

---

## 4. Implementation slices (one commit each; tests use the fake exchange, no network)

**S0. Records only.** Owner decisions (section 5) and a Binance docs check for the chosen coins, live and testnet: filters, `ocoAllowed`, id length, weights, symbol availability on testnet.

**S1. Thread the symbol through; no behaviour change (`COINS` fixed to BTC).** `Market`, `Binance` methods take a symbol, `format(x, "f")`, messages use the coin name. `Fake` takes a symbol.
- Tests: all 67 existing pass after mechanical edits; order parameters never contain `E` (step "10", tiny quantity); alert names the coin.

**S2. State v2, migration, ids with base.**
- Tests: migrate a v1 file that is flat, with entry, with each pending kind, with block; idempotent; `v` 3 refused; backup written once; a legacy pending intent is settled on BTCUSDT; legacy `lt-tp-<hex>` OCO is still "ours"; ids at most 36 characters for a 10-character base; mismatched tag base is foreign.

**S3. Config.** `load_config`, managed set, exit-only.
- Tests: default is BTC; each validation error; a held coin not in `COINS` is managed and never bought.

**S4. Phase A for all symbols; entry still only when the whole account is flat.** Global reads, per-symbol isolation, scopes from 2.6, equity over all coins, LT10-F-7.
- Tests:
  - two coins unprotected: both get an OCO before any buy;
  - `oco_sell`, `filters` or `cancel` raising on coin 1 (both `Ambiguous` and `RuntimeError`): coin 2 is still protected, exit is non-zero, there is no buy;
  - foreign order on ETH: BTC is protected, no buy, one alert;
  - pending sell on ETH does not block the SOL emergency sell;
  - STOP, halt and block still protect all coins;
  - closed trade is reported per coin;
  - equity halt counts coins;
  - delisted symbol (absent from prices) does not fail the step;
  - halted symbol sends no orders.

**S5. Several open trades.** Trade cap, exposure cap, one buy per step, list order, gate fallthrough, LT11-F-1, LT10-F-9, entry deadline.
- Tests:
  - $50 gives $10, $8, $6.40 over three steps; a 4th is refused by the cap and, with the cap raised in the test, by the gate;
  - never two buys in one step;
  - a held coin is not re-bought;
  - klines error on coin 1 means coin 2 is bought;
  - exposure cap;
  - lot-boundary gate;
  - stale candle skipped;
  - deadline passed means no buy;
  - a pending intent on any coin blocks all buys.

**S6. Owner surface.** `status`, summary, `testnet-flatten`, `testnet-cycle [COIN]`, `COMMANDS`.
- Tests: summary with two protected coins, one unprotected and dust; summary never raises; cycle per coin cleans up on a crash; `testnet-cycle DOGE` when DOGE is not listed is refused; live is refused.

**S7. README and deploy.** Rule text, safety list, sub-account rule, loss figures, switch and rollback procedure, `TimeoutStartSec`, descriptions. No code.

---

## 5. Rollout and owner decisions

**Gates, following this repo's practice:**
1. After S5 and again after S7: an independent Fable review record (`review/FABLE_REVIEW_MULTI_<sha>.md`), then an adjudication record. Blockers and majors are repaired and re-checked.
2. Server check record: pull, `status` as the `trader` user, state file shows `v: 2`, timer step OK.
3. Testnet. `testnet-flatten`, then `testnet-cycle` for every listed coin (recorded like `TESTNET_CYCLE_D141EE5.md`), then at least 5 to 7 days of hourly steps with 3 to 5 coins and `MAX_OPEN_TRADES=3`. Testnet altcoin prices and order books are thin, so this tests the mechanics, not the results.
4. Live stage 1: `COINS=BTC,ETH`, `MAX_OPEN_TRADES=2`, 1 to 2 weeks.
5. Live stage 2: up to 5 coins, cap 3, after a short written check of the stage 1 logs.

**Questions for the owner:**
1. Is the bot already live with real money, or still on testnet? Is a trade open now? This decides how careful the switch must be.
2. Do you accept "up to 5 coins watched, at most 3 open" instead of 10, given $50?
3. Which coins? Proposal: BTC, ETH, SOL, XRP; BNB only if you do not hold BNB for fees.
4. Keep 20% of free USDT (trades of $10, $8, $6.40), or a fixed $10 per trade (more at risk: 60% with 3 open)?
5. Do you accept that three stops can hit together, losing about $1.20 to $1.50 at once instead of $0.50?
6. When several coins signal, buy in list order (proposed), or another rule?
7. One new buy per hour at most (proposed)?
8. Do you accept that small unsellable leftovers (under $5 each) can sit in several coins at once?
9. Will you add money? If yes, how much; the caps stay at 3 open and 50% until a new review.
10. Is the 80% stop on the whole account (USDT plus all coins) still what you want?

### Critical Files for Implementation
- /home/user/live-trader/trader.py
- /home/user/live-trader/tests/test_trader.py
- /home/user/live-trader/README.md
- /home/user/live-trader/deploy/live-trader.service
- /home/user/live-trader/review/FABLE_RECHECK_3A4AEF8.md
