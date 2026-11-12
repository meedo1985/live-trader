# Fable review of live-trader 0d2a865 (multi-coin slices S1, S2, S3)

- Reviewer model ID: `claude-fable-5-2` (Claude Fable 5.2), subagent, independent of the
  implementer. Date 2026-11-12.
- Diff range: `git diff d6ebc82..0d2a865` = commits 0e98b52 (S1), 7f740dd (S2), 0d2a865 (S3);
  `trader.py` and `tests/test_trader.py` only. Branch `claude/gallant-clarke-0nme36`, HEAD
  0d2a865, working tree clean before the review.
- Read in full: `review/FABLE_PLAN_MULTI_COIN_EF3C839.md`, `review/S0_OWNER_DECISIONS_MULTI_COIN.md`,
  `README.md`, `trader.py` (920 lines), the old `Bot` code at d6ebc82 (every writer of the
  state file), the new tests (`tests/test_trader.py:990-1187`) and the fake exchange,
  `deploy/*`, and the LT10 / LT11 records.
- Changed in the repository: this file only. `trader.py` and the tests were not edited.
  Nothing was committed. Nothing was sent to Binance or to the server.

## Commands run

| Command | Result |
|---|---|
| `/tmp/claude-0/-home-user/2a416d1e-dca2-53d7-9f6c-606140abd854/scratchpad/runtests.sh` (copies the repo, runs `python -m pytest -q -p no:cacheprovider tests` as the non-root user `tester`) | **99 passed** in 4.5 s, none skipped |
| `python -B /tmp/claude-0/-home-user/2a416d1e-dca2-53d7-9f6c-606140abd854/scratchpad/mc1_probe.py` (throwaway; imports `trader` and the tests' fake from the copy; no network) | output quoted in the findings ("probe N") |
| `curl https://raw.githubusercontent.com/binance/binance-spot-api-docs/master/rest-api.md` and `CHANGELOG.md`, fetched 2026-11-12 | reachable; results under "Binance documents" |
| `ruff check --line-length 120` | not comparable: this container's ruff 0.16.9 uses a wider rule set than the earlier records (22 messages at d6ebc82, 27 at 0d2a865; the 5 new ones are style only: four `Decimal("…")` spellings in tests and the two-part f-string at `trader.py:905`, which is intended). No finding. |

Not run / not verified: anything on the server (the real v1 state file, the real legacy OCO
ids, the installed unit); any real or testnet order; the 36-character id limit on Binance
(still not in the documents); the per-coin filter values of S0 section 5.3.

## Verdict: GO WITH CONDITIONS

No blocker. In the normal path I found no way to a wrong, duplicate or missing order: every
Binance call carries the bot's symbol, every order number goes through `num()`, a v1 file of
every shape the old code could write migrates correctly, and the open testnet trade with its
legacy `lt-tp-<hex>` / `lt-sl-<hex>` legs is recognised and left alone.

Conditions:

1. **S1 (0e98b52) may be deployed with the testnet trade open.** It does not touch the state
   file. The only visible changes for BTC are alert wording and the log field name.
2. **Before S2 is deployed on the server with the trade open: repair MC1-F-1**, or amend S0
   section 4 condition 3 in writing. As the code stands, the acceptance check "the state file
   has `"v": 2` after the first step" fails by design, and condition 4 would then reject S2.
3. **Before S2 is deployed: repair MC1-F-2 and MC1-F-3** (a few lines each), or write into the
   switch record that a rollback always restores the manual copy **and** deletes
   `state.v1.json`, and that the v2 file is never read by the old code.
4. **Before S4 starts** (they are harmless while only BTC is traded): MC1-F-4, MC1-F-6,
   MC1-F-8.
5. Unchanged from S0 section 5.3: the record `review/BINANCE_CHECK_MULTI_<sha>.md` does not
   exist yet. S0 says S1 is not merged before it exists (MC1-F-10).
6. S0 section 4 conditions 1 and 2 stay as written (stop the timer, manual copy, `pending`
   empty, no `block`).

## Findings

### MC1-F-1 - major - after the switch the state file stays v1 while the trade is protected
`trader.py:470-478` (`Bot.state`), `:549-550` (the "protected trade open" return);
test `tests/test_trader.py:1087-1100`.

`migrate()` works in memory; the v2 file is written only by "the next normal `save()`". A
step that finds the trade protected returns at `:550` and never saves. Probe 1 (v1 file with
entry, legacy legs open, three steps on the new code):

```
1. step 1: protected trade open | file: {"pending": [], "entry": "100000"} | backup: True | alerts: []
1. step 2: protected trade open | file: {"pending": [], "entry": "100000"} | backup: True | alerts: []
1. step 3: protected trade open | file: {"pending": [], "entry": "100000"} | backup: True | alerts: []
```

This is exactly the server's situation. The file stays v1 for days or weeks, until the trade
closes. Consequences:

- S0 section 4 condition 3 requires, after the first step, "the state file has `"v": 2` and
  `pos.BTCUSDT.entry` equals the old `entry`". It cannot hold. By condition 4 the owner must
  then roll back and S2 "is not accepted", although nothing is wrong with the trade.
- The plan's gate 2 ("state file shows `v: 2`") and "delete the migration after a server
  check records a v2 file" are delayed for as long as the trade is open.
- The real v2 write, the thing the switch is meant to prove on a real file, happens
  unobserved at some later hour.
- The test for this case passes because it asserts `b.state()["pos"]` (the in-memory
  migration), not the file on disk.

No money risk: the code matches plan 2.4; the plan and the S0 condition disagree.

Repair (preferred): in `Bot.state()`, when the file has no `"v"`, write the backup and then
save the migrated state at once. All three callers (`_step`, `resume`, `clear`) hold the
lock, and the backup is already fsynced before that save. Change the test to read
`state.json` from disk. Alternative without code: amend condition 3 to "the file is
byte-identical to the manual copy, or is v2 with the same entry" and accept the delay.

### MC1-F-2 - minor (major if a real-money file could ever be in this state) - a v2 file that the old code has written to is trusted as v2
`trader.py:161-163` (`migrate`, the `v == STATE_V` branch), `:652`, `:145`.

Rollback to d6ebc82 while a v2 file is in place works at first: the old code ignores `v`
and `pos`, still sees `lt-tp-BTC-<hex>` legs as its own (same prefix, one tag), and settles
new ids on BTCUSDT. But it then writes its own keys into the same file: a top-level
`"entry"` after its next buy, and pending intents without `"symbol"`. The file keeps
`"v": 2`. When the new code is deployed again it believes the label:

- Stale entry. Probe 3a, file `{"v":2,"pos":{"BTCUSDT":{"entry":"70000"}},"entry":"80000"}`,
  BTC held without exits at 80000:
  ```
  3a. hybrid entry: closed at market ... 'Trader sold 0.0001 BTC at market: price 80000 not
      between stop 66500.00 and take 77000.00. New trades stopped until you run: trader.py resume'
  ```
  A healthy trade is sold at market. With a stale entry nearer the price the bot instead
  places exits at the wrong levels (for example a stop about 10% under the real entry).
- Pending intent without symbol. Probe 3b: `KeyError 'symbol'` in `_settle`. That is a crash
  at the top of every hourly step ("Trader crashed: KeyError"), so nothing is protected
  until the owner edits the file by hand. `clear` does repair it, but the alert does not say so.

It needs a rollback that does not restore the v1 copy, followed by a second switch. S0
condition 4 says to restore, and the live account never migrates, hence "minor". The
README does not describe the rollback yet (S7).

Repair: treat the old keys as old whatever `v` says, since only BTC-only code can have
written them: in `migrate()`, a top-level `"entry"` replaces `pos["BTCUSDT"]` (it is the
newer one) and is removed; a pending intent without `"symbol"` gets `BTCUSDT`. Or refuse
such a file with a `TraderError` that names the cause. One test for each.

### MC1-F-3 - minor - the backup is "the first v1 file ever seen", and anything without a `"v"` counts as v1
`trader.py:475-477`.

- After a rollback done by the book (restore the manual copy, old commit), `state.v1.json`
  from the first attempt stays behind. At the second switch `backup.exists()` is true, so
  the then-current v1 file (other entry, other pending orders) is **not** backed up. The
  S0 check "`state.v1.json` equals the manual copy" fails, and a later rollback would
  restore the wrong trade's entry price.
- `"v" not in raw` is also true for a file that is not a JSON object. Probe 2: a file
  containing `[]` or `"x"` is first copied to `state.v1.json` and then crashes with
  `AttributeError` (the crash itself is unchanged from the old code). The one backup slot
  is then used up by garbage.
- The plan's rollback text ("restore `state.v1.json`") is right only until the next buy.
  Restored later, it brings back a closed trade's entry and old pending orders. This
  belongs in the README switch and rollback procedure (S7): after any step that changed
  the v2 file, roll back only when flat.

Repair: back up only when `raw` is a dict; refuse anything else with a `TraderError` that
names the file. If a backup already exists with different content, keep both (for example
`state.v1.<unix time>.json`) instead of skipping. Together with MC1-F-1 this gives exactly
one backup per migration, written at a known moment.

### MC1-F-4 - minor (not reachable today) - the id length check can raise in the middle of protection
`trader.py:679-683` (`_protect`), `:721` (`_sell_all`), `:86-92` (`cid`).

The check runs when the id is built, i.e. after the bot has already decided that coins
need exits. If it fails, `_protect` raises `TraderError` before the OCO and **without** the
market-sell fallback; in `_sell_all` it raises after `block` was saved. Probe 6 (17-letter
base): `TraderError client order id 'lt-tp-…' too long`, no order sent, coins left without
exits, and the same again every hour.

Today this cannot happen: `COIN_OK` allows at most 10 characters and every kind then fits
(probe 5: `lt-buy-cycle-` is exactly 36, the others 33 to 35). The raise also happens
before the intent is saved, so no false pending order is left. It matters from S4 on, when
exit-only symbols come from the state file and from open orders rather than from `COINS`.
Probe 5 for longer bases: at 11 characters (`BROCCOLI714` is a real Binance base)
`lt-buy-cycle-` no longer fits; at 12 `lt-sell-` and `lt-sell-flatten-` fail.

Also: `:681-683` repeats `cid`'s check by hand, and `cid("", base, 16)` at `:679` validates
the bare tag, not an id.

Repair: check once where a `Market` is created (`market()` / `load_config`): every id kind
must fit for that base, otherwise the coin is refused at start-up, before any money moves.
Then remove the loop at `:681-683`. Keep one test that `_protect` cannot raise for any
base that `load_config` accepts.

### MC1-F-5 - minor - tests: what they do not prove
`tests/test_trader.py:39-130`, `:1014-1031`, `:1087-1111`.

- **Symbol on every call (S1).** The fake records the symbol only in `filters`, `price` and
  `open_orders`. `get_order`, `cancel`, `market_buy`, `market_sell`, `klines` and
  `avg_price` accept any symbol and ignore it, and `open_orders` returns the same list for
  every symbol. At the HTTP level only the three POSTs are checked for `symbol`
  (`:1002-1011`). I confirmed all call sites by reading (no fixed symbol is left; all use
  `self.m.symbol`, `m.symbol` or `intent["symbol"]`), but a later slip would pass the suite.
  Repair: the fake raises if `symbol != f"{self.base}USDT"` in every method; one test that
  each `Binance` method puts its symbol into the request.
- **Legacy open trade.** Asserts in-memory state, not the file (MC1-F-1).
- **Legacy pending orders.** Only `buy` is driven through a step. A legacy `oco`
  (`lt-tp-<hex>`) and `sell` intent are covered by `migrate()` alone.
- **Owner commands on a v1 file.** `resume` and `clear` also read the state (and write the
  backup and a v2 file). Read: correct. Not tested.
- **Not-a-dict file, old-code keys in a v2 file, superscript digit:** no tests (MC1-F-2, 3, 6).
- `test_num_never_uses_exponent_notation` uses an invented step of "10". S0 5.3 asked for
  the real step sizes; they are still not recorded (MC1-F-10).

### MC1-F-6 - minor - `load_config` accepts or mishandles a few doubtful values
`trader.py:116-135`. Probe 4:

```
{'MAX_OPEN_TRADES': '²'} -> ValueError invalid literal for int() with base 10: '²'
{'MAX_OPEN_TRADES': '٣'} -> Config(coins=('BTC',), max_open=3)
{'COINS': 'BTCUSDT'}     -> Config(coins=('BTCUSDT',), max_open=1)
{'COINS': 'EUR,PYUSD,USD1'} -> Config(coins=('EUR', 'PYUSD', 'USD1'), max_open=1)
{'COINS': ''}            -> Config(coins=('BTC',), max_open=1)
```

- `str.isdigit()` is true for characters `int()` refuses (`²`) and for non-ASCII digits. `²`
  gives "Trader crashed: ValueError" with no hint that the env file is the cause; an
  Arabic-Indic `٣` is silently accepted as 3.
- `COINS=BTCUSDT` (the pair instead of the coin, an easy slip) passes and would become the
  symbol `BTCUSDTUSDT`. From S4 on that is "symbol unavailable" every hour.
- The stablecoin list is short by design (plan 2.1); EUR, PYUSD, USD1 and others pass. With
  the owner's four coins fixed in S0 this is a note only.
- `COINS=` (set but empty) silently means BTC. Acceptable as "unset"; record it in the README.

All are behind the temporary guard today (anything but BTC with 1 trade is refused).
Repair before S4: `re.fullmatch("[1-3]", text)` for the number; refuse a name ending in
`USDT`; tests for both.

### MC1-F-7 - info - a config error, and the temporary guard, stop every command
`trader.py:847-850`.

`load_config` runs before any command, so a typo in `COINS`, or `COINS=BTC,ETH` set too
early, refuses the hourly step **and** `status`, `resume`, `clear`, `testnet-*`, each with a
Telegram alert. I looked for harm:

- `resume` and `clear` only change what a step would do, and no step runs: no harm.
- `status` refused is how the owner sees the mistake ("run `status` after every env edit",
  plan section 3). Good.
- The step being refused means coins that have **no** exits at that moment stay
  unprotected until the env file is fixed; an OCO already on Binance is not affected. This
  is the plan's accepted behaviour and no different from a wrong `MODE` or a missing
  `START_EQUITY` before these commits.
- The check sits after the unknown-command and root refusals and before the API key is
  read. Correct order.

No repair. For S4, consider whether a config error should still run the protection phase
for symbols already in the state file, without buying.

### MC1-F-8 - minor (S4 design; `managed()` is not called yet) - `managed()` against plan 2.1
`trader.py:138-149`.

The set is the plan's: `COINS`, plus `pos`, plus pending intents, plus symbols with open
`lt-` orders; a symbol outside `COINS` maps to `False` (exit-only). Three gaps for S4:

1. **A held coin can have none of the three marks.** `_protect` adopts coins without a
   `pos` entry (`:672-673`: entry = last price, nothing recorded). Such a coin is managed
   only through its open OCO. Scenario: XRP is removed from `COINS` while held under an
   adopted OCO; the take profit fills partly; the bot cancels its OCO to re-protect
   (`:555`) and the following read fails (`:558-561`). Next step: no `pos`, no pending, no
   open order, not in `COINS`. XRP is no longer managed and stays without exits. The plan's
   sentence "removing a coin can never orphan a position" does not hold for this case.
   Repair in S4: `_protect` records `pos[symbol]` whenever it protects without one, so `pos`
   is the durable mark of "this bot holds this coin".
2. **Symbols that do not end in USDT.** Probe 8: an `lt-` order on `ETHBTC` makes `ETHBTC`
   managed. S4 must not derive a base by cutting off four letters; treat such a symbol as
   foreign.
3. `p["symbol"]` raises `KeyError` for the file of MC1-F-2.

The prefix test here (`lt-`) is wider than `classify()`'s (`lt-tp-` / `lt-sl-` on the
matching symbol). That is the safe direction: a wider managed set, and `classify()` still
decides what is foreign.

### MC1-F-9 - info - alert and log texts still print numbers with `str()` and two decimals
`trader.py:699-701, 715-745, 910-911`.

Order parameters are correct. Texts are not order parameters, but probe 7 (step 10, price
0.5) gives `Trader holds 2E+1 XRP @ 0.50; take profit 0.550, stop 0.475.` For a coin priced
under 0.01 the entry and the summary's take and stop would read `0.00`. Repair in S6 (owner
surface): `num()` for quantities and the tick's precision for prices.

### MC1-F-10 - info, process - the per-coin Binance record required by S0 is missing
`review/S0_OWNER_DECISIONS_MULTI_COIN.md` section 5.3 and section 7: "S1 is not merged
before that record exists". There is no `review/BINANCE_CHECK_MULTI_*.md`. The three
commits are on the work branch only, which is within the rule, but the condition is open,
and the owner's paste of the current testnet trade (S0 section 6 point 2) is also not
recorded.

### MC1-F-11 - info - the "unknown layout" text points at a file that may be wrong or absent
`trader.py:170`. For `v` 3 (a file from newer code) "restore state.v1.json" is the wrong
advice, and on a fresh install that file does not exist. Suggest: "state file layout 3 is
newer than this code; deploy the newer code or move the state folder aside when flat".

## Answers to the questions asked

**S1**
- Right symbol on every Binance call: yes, by reading. `Binance` has no default symbol
  left; `klines`, `filters`, `price`, `avg_price`, `cancel`, `open_orders`, `get_order`,
  `market_buy`, `market_sell`, `oco_sell` all take it; `Bot` passes `self.m.symbol`
  everywhere except `_settle` (`intent["symbol"]`) and `_done` (`intent["symbol"]`), which
  is correct. `balances()` is account-wide. Test strength: MC1-F-5.
- `num()` on every order parameter: yes. `quoteOrderQty`, `quantity` (market sell and OCO),
  `abovePrice`, `belowStopPrice`. Nothing else numeric is sent. `floor_to(free,
  str(step_size))` at `:547` and the stored entry are not sent to Binance and parse back
  correctly.
- BTC behaviour: unchanged in S1 except "Trader: BTC trade closed." and the log field
  `leftover`. `status` output keeps its keys.

**S2**
- `migrate()` and every v1 shape: the old code wrote `pending` items
  `{kind: buy|oco|sell, id, at}` plus `asked: true`, a top-level `entry` string, and `block`
  (two texts). All are carried over, unknown keys are kept, `entry` moves to
  `pos.BTCUSDT.entry`, a missing `pending` key is tolerated, the result is idempotent. Correct.
- Backup: written with the same temp-file, fsync, rename, directory-fsync routine as the
  state, before any v2 save, under `umask 077`; its temp name (`state.v1.tmp`) differs from
  the state's (`state.tmp`). `resume` and `clear` go through the same `state()` under the
  lock, so they back up too. `status` does not read the state. Gaps: MC1-F-1, MC1-F-3.
- Corrupted or unknown file: invalid JSON or a non-object crashes exactly as before (alert
  "Trader crashed", step not run); `v` other than 2 is refused with a `TraderError`, also
  for `"2"` and `null`. In all these cases no step runs, so nothing new is protected until
  the owner acts; orders on Binance stay. Unchanged in kind from d6ebc82.
- Legacy legs and ids with the open trade: `tag_base("lt-tp-<hex>")` is BTC, so both legs
  are "ours" on BTCUSDT, `pair_qty` is set, the step returns "protected trade open" with no
  cancel and no new OCO (test and probe 1). Legacy pending ids are asked for on BTCUSDT.
  S0 condition 3: the "same two legs" and "`state.v1.json` equals the manual copy" points
  will hold; the "`v: 2`" point will not (MC1-F-1). The step prints "protected trade open",
  not "protected".
- `classify()` needs `o["symbol"]`: confirmed, see below.
- Placement of the 36-character check: MC1-F-4.
- Rollback to d6ebc82 on a v2 file: the old code runs. It keeps the trade protected and
  recognises new-style legs, but it has no entry price (re-protection would use the last
  price, as the plan says), sends no "trade closed" alert, and leaves a mixed file behind
  (MC1-F-2).

**S3**
- `load_config`: all refusals of plan 2.1 are present (count, duplicates, name pattern,
  stablecoins plus BUSD, `MAX_OPEN_TRADES` 1 to 3); lower case is upper-cased rather than
  refused (stated in the commit). Gaps: MC1-F-6.
- Temporary guard: MC1-F-7. `managed()`: MC1-F-8.

## Binance documents (fetched 2026-11-12)

- `GET /api/v3/openOrders` (`rest-api.md` 4425-4482): the response objects start with
  `"symbol"`, then `orderId`, `orderListId`, `clientOrderId`, ...; "If the symbol is not
  sent, orders for all symbols will be returned in an array." **Confirmed:** the new
  `o.get("symbol")` test in `classify()` has its field, with and without a symbol parameter.
- Client id length: still no length or character set in the documents (`rest-api.md`
  2164, 2341, 3339-3355; no `{1,36}` anywhere in the file). 36 stays a self-imposed limit;
  the new ids for the chosen coins are 26 to 29 characters (probe 5), 28 is proven on testnet.
- `CHANGELOG.md` now says "Last Updated: 2026-11-11" (S0 saw 2026-10-30). The new entry
  corrects error-code documentation (`-1018`, `-1108`). The bot matches only `-2013`,
  `-1006`, `-1007`: not affected.
- Not checked again: weights and the other S0 items.

## Summary of findings

| ID | Severity | One line | When to repair |
|---|---|---|---|
| MC1-F-1 | major | State file stays v1 while the trade is protected; S0 condition 3 cannot be met | before S2 goes to the server |
| MC1-F-2 | minor | v2 file touched by old code: forced sale on a stale entry, or hourly `KeyError` crash | before S2 goes to the server |
| MC1-F-3 | minor | Backup written once ever, also for non-object files; stale after a rollback | before S2 goes to the server |
| MC1-F-4 | minor | Id length check can raise inside protection (not reachable with 10-letter limit) | before S4 |
| MC1-F-5 | minor | Tests: fake ignores the symbol on six calls; legacy test checks memory, not the file | with the repairs |
| MC1-F-6 | minor | `load_config`: `²` crashes, `BTCUSDT` accepted as a coin | before S4 |
| MC1-F-7 | info | Config error or guard refuses every command; by plan, no harm found | none |
| MC1-F-8 | minor | `managed()`: adopted coin without `pos` can be orphaned; non-USDT symbols | in S4 |
| MC1-F-9 | info | Alert texts can show `2E+1` and `0.00` for other coins | S6 |
| MC1-F-10 | info | `BINANCE_CHECK_MULTI` record and the testnet trade paste are missing | before merge |
| MC1-F-11 | info | "restore state.v1.json" text is wrong for a newer layout | with F-3 |
