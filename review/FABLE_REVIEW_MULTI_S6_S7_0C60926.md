# Fable review of multi-coin slices S6 and S7 at 0c60926

- Reviewer model: Claude Fable 5.2, model ID `claude-fable-5-2` (independent adversarial reviewer, read-only on code; not the author of the reviewed commits).
- Date: 2026-11-13.
- Commits reviewed: `git diff 4d47b7e..0c60926` = 54269d8 (S6: owner surface for every coin, BTC-only env guard removed) and 0c60926 (S7: README, unit files, module docstring). Read with the whole `trader.py` (1135 lines), `README.md`, `deploy/`, and the records `FABLE_PLAN_MULTI_COIN_EF3C839.md` (2.6, 2.7, S6, S7, section 5), `S0_OWNER_DECISIONS_MULTI_COIN.md`, `FABLE_REVIEW_MULTI_S4_S5_9F0B28E.md`, `ADJUDICATION_MC3_9F0B28E.md`.
- Branch `claude/gallant-clarke-0nme36`, HEAD 0c60926, working tree clean at the start and at the end. Nothing in the repository was changed except this file. No network, Binance or server contact. No commit, no push.

## Commands run and results

| Command | Result |
|---|---|
| `python -m pytest -q -p no:cacheprovider tests` (Windows, project venv) | 158 passed, 2 skipped (the Linux-only fcntl lock tests) |
| `python -m ruff check --line-length 120 .` | All checks passed |
| Mutation probe: 45 single-change wrong versions of `trader.py`, each run against the unchanged tests on a scratch copy outside the repository | 20 caught, 25 not caught; of the 25, one is an equivalent change (M19) and one is only testable on Linux (M27), leaving 23 real gaps (MC4-F-9) |
| Behaviour probes against the tests' own `Fake`/`Multi` exchange, importing the repository's `trader.py` read-only with `python -B` (scratch folder) | outputs quoted in the findings |
| `git status --short` after the probes | clean (before this file was written) |

Probe scripts were written only in the session scratch folder and are not part of the repository.

## Verdict: GO WITH CONDITIONS

No blocker and no major finding. Removing the BTC-only guard exposes no new unsafe path that I could find: with `COINS=BTC,ETH,SOL,XRP` and `MAX_OPEN_TRADES=3` a probe run through `_run` bought one coin per step for three steps, placed one OCO each, and bought nothing more; with the two lines absent the configuration is `Config(("BTC",), 1)` and the step code is the one reviewed at 4d47b7e (S6 changed only texts inside `Bot`). `status` writes nothing. Both testnet commands refuse live mode before any exchange call.

All findings are in the owner surface (what the owner is shown or told), not in order logic. Three of them matter for real money because the README tells the owner to act on what `status` and the summary show.

Conditions:

1. Before live stage 1: correct the README rollback text (MC4-F-4) and the hand-edit text (MC4-F-5). They are instructions the owner follows with real money.
2. Before live stage 1: repair MC4-F-1 and MC4-F-2 (summary and `status` must not go blind exactly when something is wrong), or record in the adjudication why not. MC4-F-3 is a two-key addition to the same function.
3. Before several coins are enabled on the server: install the new unit file and confirm the 30 minute timeout is active (`systemctl show live-trader.service -p TimeoutStartUSec`), MC4-F-12. Run the new `status` once and confirm `open_orders_all_symbols` is empty (closes the MC3-F-5 condition).
4. MC4-F-6 changes a condition of owner decision Q8: implement the line or record the deviation where the owner sees it. It is not a code-safety matter.

## Findings

| ID | Severity | Where | One line |
|---|---|---|---|
| MC4-F-1 | minor | `trader.py:1115` (`summary`), call at `:1064` | The summary does not read the state: an exit-only coin held without any order of the bot is missing from the lines and from the account value; the message says "No open trade." |
| MC4-F-2 | minor | `trader.py:1084` (`status`) | A malformed, empty or unknown-layout state file makes `status` crash before it prints balances and open orders (and sends a "Trader crashed" alert). |
| MC4-F-3 | minor | `trader.py:1083-1102` (`status`), `README.md:121-122` | `status` does not say which state file it read or whether one was found; without `TRADER_HOME` in the env file it silently shows `pending: []`, `block: null` and no exit-only coins. |
| MC4-F-4 | minor | `README.md:143-148` (Rollback, older code) | The check comes before "stop the timer"; restoring `state.v1.json` brings back the oldest pre-migration file; moving `state.json` aside silently drops a current `block`. |
| MC4-F-5 | minor | `README.md:54-57` (MC3-F-10 text) | Hand-editing `state.json` is described without "stop the timer", "as the `trader` user" and a JSON check; a typo stops every step before any protection. |
| MC4-F-6 | minor | `trader.py:1128` (`summary`), test `:1830` | Owner decision Q8 accepted leftovers on the condition that the summary lists them ("small leftovers"); the code omits them and a test pins the omission. Plan 2.7 "Open trades 2 of max 3" is also absent. |
| MC4-F-7 | minor | `trader.py:1041`, `:1047` | `testnet-flatten` / `testnet-cycle` over all coins: one coin that raises (pair missing on testnet, a timeout) ends the loop; the coins after it are not flattened or cycled. Testnet only. |
| MC4-F-8 | minor | `trader.py:953-958`, `:969`, `:993` | Multi-coin output: "refused: open orders exist" and "CYCLE OK/FAILED" do not name the coin; `testnet-flatten` returns 0 when the sale is not `FILLED`. Testnet only. |
| MC4-F-9 | minor | `tests/test_trader.py` (S6 block) | 23 of 45 wrong versions of the new code pass all tests: the state side of `status`, most `summary` branches, "every listed coin" in both testnet commands, and which coin `testnet-cycle COIN` uses. |
| MC4-F-10 | info | `trader.py:1105-1131`, `:1063-1066` | "Never raises" holds only for `TraderError`; any other exception is swallowed in `_run` and the owner gets no summary and no alert for that hour. |
| MC4-F-11 | info | `README.md:125-131` | Testnet order of work does not say to stop the timer for `testnet-flatten` (it takes no lock) and does not cover the BTC testnet trade that is open now (`testnet-cycle` refuses BTC, exit code 2). |
| MC4-F-12 | info | `deploy/live-trader.service:22`, `deploy/prelive_check.sh` | The 30 minute timeout only exists after the unit file is copied and reloaded; nothing checks it. With the old 15 minutes a buy just inside the 10 minute deadline can be killed before its OCO. |
| MC4-F-13 | info | `README.md:27-28` | "$10, $8, $6.40": the third trade cannot be BTC while one BTC lot (0.00001) is worth about $1; the gate refuses it and the next listed coin is tried. The text is right for the account, not for each coin. |
| MC4-F-14 | info | `trader.py:25-28`, `:77` | Module docstring step 5 still says "only when every coin is flat"; the `FEE_MARGIN` comment still says "BTC commission". |

## Finding details

### MC4-F-1 (minor) The summary is blind to coins known only from the state

`trader.py:1115`: `for sym in managed(coins, {}, every)`. The state is passed as `{}`, so the summary sees the listed coins and coins that still have an `lt-` order, but not a coin recorded in `pos` (or in `pending`) that has left `COINS` and has no open order. `status` (`:1088`) and the step (`:616`) both pass the state.

Scenario (probe C): `COINS=BTC,ETH`; SOL was removed from `COINS` while held; `pos` has `SOLUSDT`; 0.1 SOL (15 USDT) is held and its OCO is gone (halted pair, "protection outcome unknown", a rejected or unknown emergency sell, or a leg cancelled by Binance). Output:

    Trader check (live): alive.
    Last step: x
    Account: 50.00 USDT (50.00 USDT + coins)
    No open trade.

`status` for the same account shows SOL and 65.00. The step itself alerts in most of these states, so this is not silent on its own; but the thrice-daily message is the owner's routine view, and "No open trade." with a wrong account value contradicts the alert and README line 78-80 ("a WARNING if a coin is held without both exits").

Correction: give `summary` the symbols of the state (for example read the file the way `status` does, in a shared small helper that returns `{}` on any error) and pass it to `managed`. Add a test: exit-only coin in `pos`, held, no orders, expects the WARNING line and the value.

### MC4-F-2 (minor) `status` crashes on a bad state file and shows nothing

`trader.py:1084`: `st = migrate(json.loads(path.read_text())) if path.exists() else {}` runs before the three exchange reads and is not guarded. Probe A:

- file content `{not json` or empty file: `JSONDecodeError`, re-raised by `main` after a "Trader crashed (mode): JSONDecodeError" Telegram alert, traceback on the terminal, no output;
- `{"v": 3}`: `TraderError`, alert "Trader error", exit 1, no output.

This is the same class as MC3-F-2 ("must not hide balances and orders"), on the state side. A bad state file is exactly when the hourly step also fails before any protection (`Bot.state()` at `:610` is the first line of `_step`), so the owner needs the balances and open orders more than ever, and `status` is the tool the README names. The MC3-F-10 text (MC4-F-5) makes a hand-made typo a realistic cause.

Correction: `try: st = migrate(json.loads(path.read_text())) ... except (OSError, ValueError, TraderError) as e: st, err = {}, f"{type(e).__name__}: {e}"`, print `"state_error": err` in the output and still exit 0 or 1 after printing. `json.JSONDecodeError` is a `ValueError`. Add a test with a malformed file.

Reading without the lock is acceptable: `_write` replaces the file atomically (`tmp.replace`), so `status` reads either the old or the new complete file, never a partial one. The three exchange reads and the state are not one snapshot (a step running at the same moment can make `pending` and the orders disagree for a second); that is harmless for a read-only view.

### MC4-F-3 (minor) `status` does not say what state it read

`trader.py:1036`: `home = Path(env.get("TRADER_HOME", Path(__file__).parent))`. The systemd unit sets `TRADER_HOME`; the owner's manual command (README line 109) only has it if the env file contains the line (README line 121-122 asks for it). If the line is missing, `status` reads `/opt/live-trader/state/state.json`, finds nothing, and prints `"pending": []`, `"block": null` and only the listed coins, with no hint. Before S6 `status` did not use the state, so this is new.

Why it matters: README rollback ("only when `status` shows no coin held and no pending order") and the deposit procedure rest on this output. An exit-only coin with an OCO is still listed (through its orders), but a pending order and a `block` are invisible.

`status` also does not show `pos`, although README line 56 asks the owner to remove an entry "under `pos`".

Correction: add `"state_file": str(path)`, `"state_found": path.exists()` and, per coin, `"trade_recorded": sym in st.get("pos", {})` to the output. `prelive_check.sh` already prints the `TRADER_HOME` line of the env file; keep that check in the server record.

### MC4-F-4 (minor) README rollback to older code

`README.md:143-148`. Three points:

1. Order. "only when `status` shows no coin held and no pending order. Stop the timer, ..." The check is written before the stop. A step at minute 02 between the check and the stop can buy a coin; older code "reads BTC only and would not look after other coins". Write: stop the timer first, wait for a running step to end, then run `status`.
2. `state.v1.json`. "(if `state.v1.json` exists, put it back as `state.json`)". `state.v1.json` is the first old file ever seen (`_backup`, `trader.py:545-556`), from the day of the first migration. It can be weeks old: an `entry` of a trade long closed, an old `block`. Later copies have dated names and the sentence does not mention them. With the stated precondition (flat, no pending) the older code needs no state file at all, and the code at ef3c839 reads a v2 file without error (`state()` only adds `pending`; `migrate` documents this case as MC1-F-2). Restoring the oldest file is the worst of the three choices. Write: move `state.json` aside and start without a state file; do not restore `state.v1.json`.
3. `block`. Moving `state.json` aside drops a current `block` ("protection failed", or the 80% halt). The older code then trades again although the owner never ran `resume`. The 80% halt is set again by the old code at its next step; a "protection failed" block is not. Add to the precondition: "and no stop reason (`block`)", or tell the owner that a stop is lost and to put a `STOP` file first.

Also name the commit to go back to (the last BTC-only one the server ran), so "the old commit" is not a guess.

The preferred rollback (same code, remove the two lines) is correct: probe run with three trades open, lines removed: BTC stays buyable, ETH and SOL are `may_buy: false`, all three stay "protected trade open", nothing is bought while 3 trades are open against a cap of 1.

### MC4-F-5 (minor) README hand-edit of `state.json`

`README.md:54-57`: "check Binance and remove its entry under `pos` in `/var/lib/live-trader/state/state.json` by hand". Missing:

- stop the timer first (a step that runs during the edit saves its own copy over the edit, or reads a half-saved editor file);
- edit as the `trader` user (`sudo -u trader`): many editors replace the file, and a root-owned `state.json` is unreadable for the bot (the reason for LT10-F-5);
- check the result (`python3 -m json.tool < state.json`), then run `status`.

A typo makes `Bot.state()` raise `JSONDecodeError` at the first line of every step: no coin is protected until it is repaired (crash alert every hour), and `status` crashes too (MC4-F-2).

Correction: add those three points to the sentence, or give one exact command in the Notepad-file style the owner uses, for example a `python3 -c` one-liner that loads the file, deletes the key and writes it back.

### MC4-F-6 (minor) Leftovers are not listed in the summary (owner decision Q8)

`S0_OWNER_DECISIONS_MULTI_COIN.md` Q8: accepted "with conditions: leftovers are counted in the account value, listed in the 06/12/18 summary ("small leftovers"), and join that coin's next exits". Plan 2.7 says the same and adds "Open trades 2 of max 3". `trader.py:1128`: a coin below 5 USDT with no order produces no line; `test_summary_two_protected_one_unprotected_and_dust` asserts `"XRP" not in s`. The value is counted (correct). The README (line 78-80, 87-89) describes what the code does, so README and code agree; the decision record and the code do not.

Correction: either one line, for example `Small leftovers: 2 XRP` (collect them in the loop's last branch), or a line in the adjudication and in the S0 record's follow-up that this condition was dropped, for the owner to see.

### MC4-F-7 (minor, testnet only) One coin's error ends the flatten or cycle loop

`trader.py:1041`: `max(testnet_flatten(ex, mode, market(c)) for c in cfg.coins)`; `:1047` the same for `testnet_cycle`. An exception leaves the generator. Probes E2 and E3: with `COINS=BTC,ETH` and `filters` for BTC answering HTTP 400, both commands end with `TraderError` and ETH is never touched (`kinds(ETH) == []`).

For `testnet-cycle` this is acceptable for safety: the failing coin's own `finally` has cleaned up, the later coins have not started, nothing is left behind. For `testnet-flatten` it means pre-filled coins after the failing one stay in the account, and the bot will treat them as its own trades at the next step. The pair most likely to fail is one missing on testnet, and the owner decision says such a coin is dropped from the list, so the realistic cost is one confusing run.

Correction: catch `TraderError` per coin in both loops, print `"{coin}: failed: {e}"`, count it as code 1 and go on. Keep non-`TraderError` crashes as they are.

`max()` of the codes is right: 0 all good, 1 a cycle failed, 2 a refusal. `cfg.coins` is never empty, so `max` never sees an empty sequence.

### MC4-F-8 (minor, testnet only) Lines that do not name the coin; flatten's exit code

- `trader.py:969` prints `refused: open orders exist` and `:993` prints `CYCLE OK - now run: trader.py status` without the coin. Probe E (`testnet-cycle` with no argument, BTC in a trade): the output starts with `refused: open orders exist`, then ETH's cycle and `CYCLE OK`, exit code 2. The README asks for "`CYCLE OK` for every coin"; the owner cannot match lines to coins except by counting.
- `trader.py:955-958`: `testnet_flatten` returns 0 whatever `status` the sale has. On thin testnet books (plan section 5 item 3) a market sale of a large pre-filled amount can come back `EXPIRED` or partly filled. Existing behaviour for BTC; several thin pairs make it more likely.

Correction: put `m.base` in both lines; return 1 from `testnet_flatten` unless `o.get("status") == "FILLED"`.

### MC4-F-9 (minor) Tests: what the mutation probe did not catch

Each line is one wrong version of `trader.py` that passes all 158 tests (scratch copy, unchanged tests).

`status`:

| Probe | Wrong version | What is not tested |
|---|---|---|
| M01 | `managed(cfg.coins, {}, every)` | a coin known only from the state (exit-only) is listed |
| M03 | `"pending": []` | pending orders from the state are shown |
| M04 | `"block": None` | the stop reason is shown |
| M06 | signal read for exit-only coins too | `may_buy: false` coins get no klines call |
| M07 | state read through `Bot.state()` | `status` on a v1 (or mixed) state file must not migrate, back up or save it; the only "changes nothing" test has no state file |
| M08 | `"max_open_trades": 1` | the value shown |
| M42 | `"may_buy": True` always | the flag shown |

`summary`:

| Probe | Wrong version | What is not tested |
|---|---|---|
| M09 | only the listed coins, not coins with an order of the bot | an exit-only coin with an OCO gets its line |
| M10 | no-price WARNING never written | the whole no-price branch |
| M11 | `continue` removed after the no-price WARNING (then `coin * None` raises) | the same branch |
| M12 | protected line without the coverage check (`(coin - pair_qty) * price < dust` removed) | LT9-R-1: an OCO that covers only part of the holding must give the WARNING |
| M14 | `elif coin * price >= dust` (a lone leg with little or no coin is not warned) | LT9-R-1: incomplete legs |
| M39 | `_run` calls `summary(ex, mode, result)` without the coins | that the hourly path passes `cfg.coins` |

M12 and M14 are the two rules the summary exists to enforce; before S6 they were one coin's logic, now they run per coin.

Testnet commands:

| Probe | Wrong version | What is not tested |
|---|---|---|
| M18 | `testnet-flatten` handles the first coin only | the test has ETH as dust, so "nothing sold on ETH" is true either way; give ETH a sellable amount |
| M21 | `testnet-cycle` without an argument handles the first coin only | no test runs it without an argument and two coins |
| M24 | `testnet-cycle COIN` always cycles BTC | the test passes `btc` to a BTC-only fake; use `Multi` and `eth` |
| M20 | `min()` of the cycle codes | one coin failing or refused among several must give a non-zero exit code |
| M28 | "refused: open orders exist" removed | never tested (older gap, now per coin) |
| M29 | the cycle's `Bot` built with `Config(("BTC",), 1)` | harmless today (`_protect` does not read the config), noted only |

Texts (MC1-F-9):

| Probe | Wrong version | What is not tested |
|---|---|---|
| M33 | `take profit {e.take}, stop {e.stop}` without `num()` | the test's take and stop have no exponent form; use a tick of `10` |
| M34, M35 | emergency-sell alerts with `{qty}` | no test reads these texts with a step of `10` |
| M36 | `SMA168 {sma:.2f}` | the "close <= SMA168" note for a low-priced coin |

Not counted: M19 (`min()` in `testnet-flatten`: every call returns the same code or raises, so the change is equivalent) and M27 (lock removed from `testnet-cycle`: the lock is a no-op on Windows, the Linux-only tests are skipped here).

Caught (20): status value, all-symbol orders, USDT shown; summary dust line, value, `TraderError` on the reads, "No open trade."; flatten dust skip and its direction; cycle coin refusal and upper-casing; both live refusals; the guard put back; a two-argument command falling through; log `num()`, entry at tick, quantity `num()`; both `plain()` changes.

Correction: one test per table row is enough for M01, M03, M04, M07, M10/M11, M12, M14, M18, M21, M24, M20 and M39 (twelve small tests or a few combined ones). The rest are optional.

### MC4-F-10 (info) "Never raises" is only true for `TraderError`

`summary` catches `TraderError` around the three reads only. Probe D: `balances()` raising `KeyError` leaves `summary`; probe D2: an OCO leg without `price` gives `KeyError: 'price'` at `:1126`; `plain()` on a non-number would give `decimal.InvalidOperation`. All of them need a malformed Binance answer. `_run` (`:1063-1066`) catches `Exception`, so the step's exit code is safe; but then nothing is sent, and README line 80-82 tells the owner that silence means "check the server".

Correction: in that `except`, send a short alert: `alert(f"Trader check ({mode}): alive. Last step: {result}. Summary failed: {type(e).__name__}")`, and correct the docstring.

### MC4-F-11 (info) README testnet order of work

`README.md:125-131`. `testnet_flatten` takes no lock (`trader.py:944-958`, unchanged). Run beside an hourly step that has just bought, it can sell the coins before the step's OCO is placed; the step then sells or blocks. `testnet-cycle` takes the lock, so a step at minute 02 fails with "another step is running" and alerts. Add "stop the timer first, start it again after" to step 1. The S0 record says a BTC trade is open on testnet now: `testnet-cycle` without an argument will refuse BTC and exit 2 until that trade closes; say so, or the first run looks like a failure.

### MC4-F-12 (info) The 30 minute timeout must be installed and checked

`deploy/live-trader.service:22`. The value is sound: the entry deadline is measured from the start of `_step` and checked immediately before `_buy` (`:765-768`); after it, the longest chain I can build (buy 20 s, re-check, two balance reads, price, average price, two OCO tries with re-reads, emergency sell) is about 9 minutes, so about 19 minutes in total against 30. The step ends before the next timer run at minute 02. A kill by systemd is like a crash: every intent is saved before its order.

The unit file only takes effect after the copy and `daemon-reload` in README step 1, and `prelive_check.sh` does not print the active value. With the old 15 minutes and four coins, a buy at minute 9 can be killed before its OCO (the documented gap: unprotected until the next step). Add `systemctl show live-trader.service -p TimeoutStartUSec` to the server check before several coins are enabled.

### MC4-F-13 (info) README trade sizes

`README.md:27-28`. The figures are right for the account. Per coin there is a limit the text does not mention: the gate (`:754-756`) subtracts one lot and the fee. With BTC's lot of 0.00001 and BTC near 100000 USDT, 6.40 USDT gives 0.00004 BTC after the gate's rounding, a stop leg of 3.80 USDT, below 5.25: refused, and the next listed coin with a signal is tried. So the third trade is never BTC at that price. This is the gate working, not a fault. One sentence in the README would save a question later.

### MC4-F-14 (info) Stale comments

`trader.py:25-28` (module docstring, step 5): "only then, and only when every coin is flat, may a NEW trade start". Since S5 it is "flat or protected by an OCO that was already open, and fewer than `MAX_OPEN_TRADES` open". `trader.py:77`: "BTC commission headroom".

## Claims checked that hold

1. **Guard removal.** `_run` reaches the step with the parsed `Config`; no other place assumed BTC. Probe: `COINS=BTC,ETH,SOL,XRP`, `MAX_OPEN_TRADES=3`, 50 USDT, five steps through `_run` with the summary on: buys of 10, 8 and 6.40 USDT on three coins in three steps, one OCO each, then "BTCUSDT: protected trade open; ETHUSDT: ...; SOLUSDT: ..." and no fourth buy; summary lines for the three coins. Lines absent: `Config(("BTC",), 1)`, tests of the single-coin behaviour pass unchanged. A doubtful `COINS` or `MAX_OPEN_TRADES` still stops the run before any exchange call (`load_config` at `:1033`).
2. **Command parsing.** Probe G: `status x`, `resume x`, `testnet-flatten BTC`, `testnet-cycle BTC ETH`, `clear`, `testnet-cycle BTC,ETH` all return 2 without an exchange call; no two-argument form falls through to a trading step (`clear` and `testnet-cycle` are both handled before `bot.step()`).
3. **Live refusal.** Probe F: with `MODE=live`, `testnet-cycle`, `testnet-cycle ETH` and `testnet-flatten` return 2 and the fake exchange records no call at all (not even a read). The coin check runs before the mode check and makes no call either.
4. **`status` is read-only.** It does not construct a `Bot`, does not call `state()` or `save()`, takes no lock, sends no order; with no state file the `state` folder is not created (tested). The coin set is the step's own (`managed(cfg.coins, st, every)`), so `account_value_usdt` equals the step's `equity` whenever every managed coin has a price. A coin without a price shows `"price": null` and counts 0 (probe B: 65.00 with SOL priced, 50.00 without); the step refuses to trade in that state instead (MC3-F-1), so the two never disagree on a decision. An exit-only coin shows `may_buy: false` and gets no klines call. A `TraderError` from klines or `signal` for one coin (stale candles, a delisted pair's HTTP 400, a timeout after three tries) becomes that coin's `signal_error`; the other coins, balances and orders are still printed.
5. **Summary lines.** Protected line only for one complete OCO that covers the holding to within 5 USDT; WARNING for a lone or partly filled leg, and for a holding of 5 USDT or more without a complete OCO; no-price WARNING when a coin or an order of the bot is there; dust is counted in the value; "No open trade." only when there is no line. `legs['LIMIT_MAKER']` and `legs['STOP_LOSS']` cannot be missing when `pair_qty` is not `None` (`classify` requires exactly those two types). `market()` cannot raise inside the loop: `managed` returns validated USDT pairs only.
6. **`plain()`.** `plain("0.00000000") == "0"`, `plain("110000.00000000") == "110000"`, `plain(Decimal("2E+1")) == "20"`, `plain(0) == "0"`: no exponent, no trailing zeros.
7. **MC1-F-9.** Alert texts use `num()`; the entry is rounded to the coin's tick for display only (`st["pos"]` keeps the exact entry, exits are computed from the exact entry). `quantize` cannot overflow the 28-digit context for any real price. The log writes Decimals with `num()`; every other value is `str()` as before; nothing in the repository parses `trades.jsonl`.
8. **`testnet-cycle` cleanup.** Per coin: lock, refusal on that coin's open orders, temporary state folder, `finally` cancels the OCO and flattens that coin, also on a crash in `oco_sell` (tested for ETH). The dust skip in `testnet_flatten` avoids a rejected sale of a remainder below the minimum order.
9. **README claims that match the code:** the rule paragraph; settings and refused values; "coins held plus a new buy never exceed 50%" (at the time of the buy); one buy per hour; any foreign order on any symbol pauses new trades with one alert and no action on that coin; exit-only after removal from `COINS`; halted or delisted coin gets no orders and alerts if held; 10 minute deadline; pending and `clear`; forced sale then `block` until `resume`; 80% halt on USDT plus every managed coin, `resume` alone halts again; STOP file; summary hours; leftovers count in the value and join the next exits; live needs Telegram; owner commands; the preferred rollback; the deposit steps (they match S0 Q9c except that the "run `status`" after setting `START_EQUITY` is not repeated; `account_value_usdt` is the right number to copy).
10. **Unit files.** Only the descriptions and `TimeoutStartSec` changed; `Type=oneshot`, user, hardening and `Environment=TRADER_HOME` are as before. The timer is unchanged except its description.
11. **Open MC3 items.** MC3-F-5: `status` now prints the open orders of all symbols (tested with a foreign ETH order). MC3-F-8: 30 minutes, in the unit file. MC3-F-10: the README text exists (see MC4-F-5 for what it lacks).

## What I could not check

- Anything on the real exchange or the server: response shapes of `openOrders` and `ticker/price` without a symbol, whether all four pairs exist on testnet with 168 hourly candles (a pair with fewer makes the step end with an error every hour it buys nothing, by design of MC3-F-3), testnet order-book depth for the flatten sales, and Binance's answer for a delisted pair.
- The live BTC price and lot value behind MC4-F-13 (computed for 100000 USDT and a 0.00001 lot from `BINANCE_CHECK_MULTI_C050A3A.md`'s kind of values, not read from Binance today).
- Whether the server's env file contains `TRADER_HOME` and whether the installed unit has the new timeout (MC4-F-3, MC4-F-12).
- The older code's behaviour on a v2 state file beyond reading `state()` at ef3c839 (MC4-F-4 recommends starting it without a state file, which needs no such assumption).
- The two Linux-only lock tests (skipped on Windows) and real timeout behaviour; the worst-case durations in MC4-F-12 are computed from the constants (20 s timeout, 3 tries, 2 s between), not measured.
- Whether Telegram renders the multi-line summary as intended.
