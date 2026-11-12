# Fable re-check of the MC1 repairs at 0f7c1f7 (multi-coin S1-S3)

- Reviewer model ID: `claude-fable-5-2` (Claude Fable 5.2), subagent, the same reviewer as
  `FABLE_REVIEW_MULTI_S1_S3_0D2A865.md`. Date 2026-11-12.
- Diff range: `git diff 0d2a865..0f7c1f7` (`trader.py` +53/-30, `tests/test_trader.py`, the
  review and `ADJUDICATION_MC1_0D2A865.md`). Branch `claude/gallant-clarke-0nme36`, HEAD
  0f7c1f7, working tree clean before the re-check.
- Scope: narrow. (1) Are MC1-F-1, 2, 3, 4, 5 (part), 6, 11 repaired; (2) did the repairs
  bring a new defect; (3) are the deferrals acceptable. Nothing else was re-read.
- Changed in the repository: this file only. `trader.py` and the tests were not edited.
  Nothing was committed. Nothing was sent to Binance or to the server.

## Commands run

| Command | Result |
|---|---|
| `/tmp/claude-0/-home-user/2a416d1e-dca2-53d7-9f6c-606140abd854/scratchpad/runtests.sh` (copy of the repo, `python -m pytest -q -p no:cacheprovider tests` as non-root `tester`) | **115 passed**, none skipped (99 at 0d2a865) |
| The MC1 probe script (`mc1_probe.py`), run again unchanged against 0f7c1f7 | probes 1-5 quoted below; probe 6 now stops at `market()` (the intended refusal) |
| A second throwaway probe (legit v2 files, odd `v` values, save and backup failures, stale `pos`, `market()` and config edges); no network | quoted below as "probe A-H" |

Not run / not verified: anything on the server, any real or testnet order, the Binance
documents (not fetched again; nothing in this diff depends on them).

## Verdict: GO

All seven repairs do what the adjudication says. I found no new defect that can lead to a
wrong, duplicate or missing order, and no way for a file written by the v2 code to be
misread by the healing rule. Three new findings, one minor and two info; none blocks S2 on
the server or the start of S4.

Conditions that stay open (unchanged, not caused by this diff):

1. Before S4: MC1-F-8, with the two S4 notes under "Deferrals" below.
2. Before S1 merges into main: `review/BINANCE_CHECK_MULTI_<sha>.md` (MC1-F-10). It still
   does not exist.
3. S0 section 4 conditions 1 and 2 as written (timer stopped, manual copy, `pending`
   empty, no `block`).

## 1. The repairs

| ID | Repaired? | Evidence |
|---|---|---|
| MC1-F-1 | **yes** | `trader.py:488-501`. Probe 1, v1 file with entry and the legacy legs open: step 1 returns "protected trade open", sends no order, and the file is `{"pending": [], "v": 2, "pos": {"BTCUSDT": {"entry": "100000"}}}`; `state.v1.json` holds the old bytes; steps 2 and 3 do not write again. The new test reads the file from disk. S0 section 4 condition 3 can now hold as written. |
| MC1-F-2 | **yes**, one narrow rest (MC2-F-1) | `trader.py:186-194`. Probe 3a (was: healthy trade sold at market): now `protected`, OCO at 88000 / 76000 from the newer entry 80000. Probe 3b (was: hourly `KeyError`): now "flat; waiting for 1 unconfirmed order(s)", asked on BTCUSDT. |
| MC1-F-3 | **yes** | `trader.py:497-512`. Probe 2: `[]`, `null`, `"x"`, `7`, `{"v": 3}`, `{"v": "2"}` are refused with a `TraderError`, nothing is copied, the file is untouched. A second, different old file gets `state.v1.<UTC time>.json`; the first is never overwritten. Invalid JSON (`""`, `{`) still crashes with `JSONDecodeError` as before, also without a copy. |
| MC1-F-4 | **yes** | `trader.py:81-89`, loop at old `:681-683` removed. Probe 5/H: for a 10-character base the longest id (`lt-buy-cycle-`) is exactly 36, so no `cid()` call can fail for a coin `market()` accepts. `Market(` is constructed only at `:89`. |
| MC1-F-5 | **yes, the part claimed** | `Fake.see()` asserts the symbol in all ten per-symbol methods. Tests added for the file after the first step, `resume`/`clear` on a v1 file, legacy `oco` and `sell` intents through a step, mixed, non-object and unknown files. Still open, as the adjudication says: multi-symbol fakes (S4). Also not added: one test per `Binance` method that the symbol reaches the request; a positive test that every id kind fits for a 10-character base (I checked it by probe). Add both with S4. |
| MC1-F-6 | **yes** | `trader.py:132-154`. Probe 4: `²` and `٣` refused with the `MAX_OPEN_TRADES` text, `BTCUSDT` refused as a pair, `EUR,PYUSD,USD1` refused, `COINS=` refused. `MAX_OPEN_TRADES=03` is accepted as 3 (harmless). |
| MC1-F-11 | **yes** | `trader.py:181, 184-185`: "check the file and restore your manual copy"; no file name that may be absent. |

## 2. New defects from the repairs

### What I checked and found correct

- **`state()` saves inside the read (`trader.py:488-501`).** It has three callers
  (`_step:565`, `resume:543`, `clear:553`); all three run inside `single_instance`. `status`,
  `testnet-flatten` and `testnet-cycle` do not call it (`testnet-cycle` uses its own
  temporary folder and `migrate()` directly). The save happens before the first Binance call
  of the step.
- **Order of writes.** Backup first (temp file, fsync, rename, directory fsync), then the
  state. Probe D: if the backup write fails, the state file is untouched and the step does
  not run. If the save fails after the backup, the old file is still in place and the next
  run repeats both steps; for `state.v1.json` this is idempotent (same text, no second copy).
  Temp names do not collide: `state.tmp`, `state.v1.tmp`, `state.v1.<time>.tmp`.
- **A save failure now stops a step that used to return "protected trade open".** Only for a
  file that needs migration, only until it is written once, and the OCO on Binance is not
  affected. Before the repair the backup write had the same effect. Acceptable.
- **`raw == migrated`.** Probe A: a file the v2 code wrote (any key order, with `block`,
  pending intents with `symbol`, extra keys) compares equal, is not copied and not rewritten
  (same inode). `migrate()` does not change its argument, so the comparison is sound.
  `clear` on an unknown id now leaves a migrated file behind; harmless.
- **Can a legitimate v2 file be misread by the healing rule?** No. The v2 code never writes
  a top-level `entry` (only `pos[symbol]`, `trader.py:677`) and every intent it saves has
  `symbol` (`:633`, `:714`, `:752` paths). Because `state()` now saves at once, a top-level
  `entry` cannot survive one run of the new code; so if it is in a v2 file, it was written
  after the last v2 run and is the newer value. "Entry wins" is right. Other symbols in
  `pos` are kept (test and probe).
- **`market()` raises.** `BTC = market("BTC")` at import is fine; `load_config` validates
  before `managed()` would call it; no other caller passes unchecked text today.
- **`TraderError` moved to `:59`.** Defined before its first use at import (`market("BTC")`
  at `:92`); `UnknownOrder` and `Ambiguous` still derive from it; one definition only.

### MC2-F-1 - minor - the healing rule does not cover a stale `pos` left by the old code
`trader.py:192-194` (`migrate`), `:704-707` (`_protect`), old code d6ebc82 `:439-440`.

The old code closes a trade by removing **its** key (`st.pop("entry")`); it never touches
`pos`. So after "v2 file, rollback without restoring the copy, trade closes under the old
code", the file is `{"v": 2, "pos": {"BTCUSDT": {"entry": "70000"}}, ...}` with no
top-level `entry`, and it compares equal to its migration: no heal, no copy.

- If the bot is flat at the second switch: one late "Trader: BTC trade closed." alert, then
  normal trading (probe E, flat). Harmless.
- If BTC is held **without** a top-level `entry` (the old code adopted coins: a filled buy
  that the owner removed with `clear`, or BTC that reached the account another way) and its
  exits are missing or incomplete at that moment: the stale entry is used. Probe E, held:
  ```
  closed at market ... 'Trader sold 0.0001 BTC at market: price 80000 not between stop
  66500.00 and take 77000.00. New trades stopped until you run: trader.py resume'
  ```
  the same outcome as MC1-F-2, by a much narrower path (three unusual things together).

Not reachable on the server if S0 condition 4 is followed (rollback restores the manual
copy). No repair in code is possible from the file alone: a stale `pos` and a valid one look
the same. Repair: one sentence in the README rollback procedure (S7), next to the one
already planned for MC1-F-3: "after a rollback, never start the new code again on the file
the old code used; restore a copy or, when flat, move `state.json` aside". No code change
needed before S2.

### MC2-F-2 - info - a dated backup is written again on every attempt while the save keeps failing
`trader.py:504-512`.

Only in the "second, different old file" branch: the test is "differs from
`state.v1.json`", not "already copied". If the copy succeeds and `save()` then fails (for
example a `state.tmp` the trader user cannot write), each hourly run leaves another
`state.v1.<time>.json` with the same content (probe C: three failing runs, three copies,
a fourth on the run that succeeds). Small files, an alert every hour, no effect on orders.
Repair (two lines, any later slice): skip the copy when any `state.v1*.json` already has
this text. Related note for the README: after a heal the copy of a mixed or incomplete
**v2** file is also named `state.v1...json`; the name means "before this migration".

### MC2-F-3 - info - small looseness in the new checks
- `trader.py:182-183`: `v not in (1, STATE_V)` is true for JSON `true` (Python `True == 1`).
  Probe B: `{"v": true, "pos": {...}}` is read as v1 and `pos` is dropped (the copy is
  kept). Only a hand-edited file. Repair: `type(v) is not int or v not in (1, STATE_V)`.
- `trader.py:81, 87`: `COIN_OK.match` with `$` accepts a trailing newline: `market("BTC\n")`
  gives symbol `"BTC\nUSDT"` (probe F). Not reachable (`load_config` strips). Repair:
  `fullmatch`, also for `ID_OK` at `:95`.
- `trader.py:190-191`: a v2 file whose `pending` is `{}` or whose `pos` is `[]` is silently
  turned into an empty list / dict (with a copy). Garbage in a hand-edited file only.
- "The only way a Market is made" (`:85`) is a convention; `Market(...)` can still be built
  directly. True today (one construction site); keep it true in S4.

## 3. Deferrals

| ID | Deferred to | Acceptable? |
|---|---|---|
| MC1-F-7 | no change; README sentence in S7 | Yes. Behaviour is the plan's. |
| MC1-F-8 | S4 | Yes. `managed()` is still called from nowhere (`trader.py:157` is its only mention) and the guard at `:879-881` refuses everything but BTC with 1 trade. It must be the first thing S4 repairs. Two notes for S4 that follow from this diff: (a) `managed()` reads `p["symbol"]` (`:164`); that is safe only because the state now always comes through `migrate()`, so keep it that way. (b) Exit-only symbols will come from the state file and from open orders, not from `COINS`; turning them into a `Market` now goes through `market()`, which raises. One odd symbol (not ending in USDT, or a base longer than 10) must make that one symbol foreign, not stop the protection of the others with a `TraderError`. |
| MC1-F-9 | S6 | Yes. Texts only, and only BTC is traded until S4/S5; BTC quantities and prices print correctly today. If S4 or S5 reaches the testnet with XRP before S6, expect `2E+1`-style text in alerts; not an order risk. |
| MC1-F-10 | owner | Yes as a deferral, but it stays a merge condition: no `BINANCE_CHECK_MULTI_*.md` in `review/`, and the testnet `status`/state paste is not recorded. |

## Summary of new findings

| ID | Severity | One line | When to repair |
|---|---|---|---|
| MC2-F-1 | minor | Stale `pos` after the old code closed a trade on a v2 file is not healed; with adopted coins it can force a market sale | README rollback text (S7); no code |
| MC2-F-2 | info | Dated backup repeated every hour while the save fails; mixed v2 copies are named `state.v1...` | any later slice |
| MC2-F-3 | info | `"v": true` read as v1; `$` instead of `fullmatch`; garbage `pending`/`pos` types emptied silently | any later slice |
