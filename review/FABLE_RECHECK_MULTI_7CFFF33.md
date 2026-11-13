# Re-check of the MC4 repairs at 7cfff33 (MC5-F-1..7)

- Reviewer: Claude Fable 5.2 (`claude-fable-5-2`), independent adversarial reviewer, read-only on code. Not an authority: adjudicate each finding against the code.
- Date: 2026-11-13.
- Repository: `D:\PMP-programs-for-sharawi\live-trader`, branch `claude/gallant-clarke-0nme36`, HEAD `dfd55e2` (the four commits after `7cfff33` are records only; `trader.py`, tests, README and deploy files are identical to `7cfff33`).
- Checked: repair diff `dd3ccc5..7cfff33` (`trader.py`, `tests/test_trader.py`, `README.md`, `deploy/prelive_check.sh`), against my review `review/FABLE_REVIEW_MULTI_S6_S7_0C60926.md` and `review/ADJUDICATION_MC4_0C60926.md`; records `review/SERVER_CHECK_MULTI_7CFFF33.md`, `review/TESTNET_CYCLE_MULTI_7CFFF33.md`.
- Nothing edited, committed or pushed; no network, no Binance. This file is the only file created in the repository.

## Commands run

| Command | Result |
|---|---|
| `python -m pytest -q tests` (repo, venv python) | 169 passed, 2 skipped (Linux-only lock tests) |
| `python -m ruff check --line-length 120 trader.py tests` | All checks passed |
| 24 mutation probes on a scratch copy (unchanged tests, one change each) | 18 caught, 6 survived (MC5-F-6) |
| 8 behaviour probes on a scratch copy (fake exchange) | see findings; P3: no file write by the new `bot.state()` call |
| README one-liner on sample files in the temp dir (path given as an argument, otherwise the same text) | works; fails safe (below) |

## Verdict: GO WITH CONDITIONS

All fourteen MC4 findings are repaired as the adjudication says. The repair diff adds no defect in the trading path. The testnet week that is already running may continue. One condition before live: correct the README wording in MC5-F-1 (the owner follows these lines literally, in exactly the situation where they cannot come true). MC5-F-2 should be repaired before the next `testnet-cycle` record is relied on. The rest is optional.

## Findings

| ID | Severity | Where | Short |
|---|---|---|---|
| MC5-F-1 | minor (doc) | `README.md:61-62`, `:157-158` | "wait until `is-active` says `inactive`": after a failed step systemd says `failed`, never `inactive` |
| MC5-F-2 | minor (testnet only) | `trader.py:994` | `testnet_cycle` ignores the code of its final `testnet_flatten`: "CYCLE OK", exit 0, with coins left |
| MC5-F-3 | info (testnet only) | `trader.py:999-1009` | a `TraderError` in a testnet command is now printed only (no Telegram, no "CYCLE FAILED" line when the cleanup itself fails) |
| MC5-F-4 | info | `trader.py:1101-1104` | `status` still crashes on valid JSON with wrong inner types (`TypeError`) |
| MC5-F-5 | info | `trader.py:1078-1081`, `:532-536` | `bot.state()` raising after the step: no 06/12/18 message; `state()` docstring "every caller holds the lock" is no longer true |
| MC5-F-6 | minor (tests) | `tests/test_trader.py` | six wrong versions pass all tests |
| MC5-F-7 | info | `README.md:63-64`, `trader.py:1162` | one-liner is not an atomic write; "no `state_error`" wording; "Open trades" counts a no-price leftover |

## Details

### MC5-F-1 (minor, doc) `inactive` is not what a failed step shows

`README.md:61-62` (hand-edit) and `:157-158` (rollback step 1): "wait until `systemctl is-active live-trader.service` says `inactive`". The unit is `Type=oneshot`; when the last step exited non-zero the unit is in state `failed` and `is-active` prints `failed` until the next start. The hand-edit text is for the case "error every hour" (a delisted coin): there every step fails, so the owner waits for a word that never comes. Not dangerous, but he is told to "use exactly" these lines.

Correction: "wait until it no longer says `activating` (`inactive` or `failed` are both fine)", in both places.

### MC5-F-2 (minor, testnet only) "CYCLE OK" with coins left behind

`trader.py:994`: `testnet_flatten(ex, mode, m)` in the `finally`; its new return value (MC4-F-8) is dropped. Probe P4 (`COINS=BTC,ETH`, ETH's sale `EXPIRED` half filled):

    {"coin": "ETH", "sold": "0.002495", "status": "EXPIRED", "usdt": null}
    ETH: CYCLE OK - now run: trader.py status

exit code 0, 0.0025 ETH left. On a thin testnet book this is the case MC4-F-8 was about; the hourly step then treats the rest as its own trade. Ignoring the code does not break the `finally` (no exception is lost, the `return` is outside it); it only makes the verdict line too kind. The recorded run (`TESTNET_CYCLE_MULTI_7CFFF33.md`) shows FILLED sales for all four coins, so that record stands.

Correction: `ok = testnet_flatten(ex, mode, m) == 0 and ok` on that line, and one test (`sell_partial` on a cycle: exit 1, "CYCLE FAILED").

### MC5-F-3 (info, testnet only) What `each_coin` changes and does not catch

- Non-`TraderError` crash mid-loop (probe P5, `oco_sell` raising `RuntimeError` on BTC): BTC's own `finally` runs (sold, no order left, "BTC: CYCLE FAILED"), the error leaves `each_coin`, ETH is not started, `main` sends "Trader crashed" and re-raises. Cleanup for the crashing coin is done; nothing is half-done on later coins. This is as I asked ("keep non-`TraderError` crashes as they are").
- `TraderError` (probe P6): printed as `BTC: error: ...` only if raised outside the cycle's own handling; other coins run; exit 1. Before 7cfff33 `main` also sent a Telegram "Trader error"; now there is none. Acceptable for a command the owner watches on the terminal.
- `TraderError` inside the cleanup itself (probe P7, the `open_orders` read in the `finally` timing out): output is `BTC: error: timeout`, no "CYCLE FAILED" line, the OCO and the coins stay on BTC, ETH runs, exit 1. Same residue as before the repair, but now less loud. The next hourly step sees a complete OCO of its own and treats it as a protected trade, so it is safe.

Correction (optional): print `f"{c}: error: {e} - something may be left on {c}; run: trader.py status"`.

### MC5-F-4 (info) `status` and valid JSON of the wrong shape

`trader.py:1103`: `except (OSError, ValueError, TraderError)`. Probe P1: `{"v":2,"pending":[1]}`, `{"v":2,"pending":"x"}`, `{"v":2,"pending":5}`, `{"v":2,"pos":5}` raise `TypeError` inside `migrate` ("Trader crashed" alert, traceback, no balances). Empty file, not JSON, `[]`, `null`, `{"v": 9}` are handled as claimed. With the README one-liner a wrong shape cannot be produced, so this is unlikely. `Bot.state()` has the same gap for the step (older, not part of this diff).

Also: the second `path.exists()` at `:1121` is outside the `try`; it can only raise for a user who cannot enter the state folder, who normally cannot read the env file either.

Correction (optional): `except Exception` at `:1103`.

### MC5-F-5 (info) `bot.state()` after the step

`trader.py:1079`: `alert(summary(ex, mode, result, cfg, bot.state()))` inside `try/except Exception`.

- **Write / backup:** `state()` saves and backs up only when `migrate(raw) != raw`. After a step that returned, the file is either absent or was written by `save()` in the normal v2 form. Probe P3: a v1 file, hour 12: the step writes `state.v1.json` and `state.json`; a second run writes nothing at all. So the new call is read-only in practice.
- **Race:** the call is made after the step released the lock. `_write` replaces the file atomically, so it reads a complete old or new file. `resume`, `clear` and the next step all write the normal form, so no unlocked save can follow. The only way to an unlocked save is a non-normal file appearing in the moment between the step's end and this read (a hand edit with the timer running, which the README forbids). The docstring at `:535-536` ("Every caller holds the step's lock") is now untrue.
- **Raise:** it cannot reach the error alert or the exit code: any exception is caught at `:1080`, exit 0 (probe P2). But then **no message is sent** for that hour, only `summary failed: JSONDecodeError` on stderr, so "the hour still gets its message" (MC4-F-10) holds for errors inside `summary`, not for this argument. It needs a state file that broke between the step and the read.

Correction (optional, two lines): in the `except` at `:1080` also `alert(f"Trader check ({mode}): alive. Last step: {result}. Summary failed: {type(e).__name__}")` (the alert function never raises), and correct the docstring to "step, resume and clear hold the lock; the summary reads after the step".

### MC5-F-6 (minor) Tests: wrong versions that pass all 169 tests

| Probe | Wrong version | Not tested |
|---|---|---|
| N4 | `status` does not catch `OSError` | an unreadable state file |
| N8 | `"state_found": True` always | `state_found` false without a file |
| N21 | `"state_file": ""` | the path shown (MC4-F-3) |
| N13 | `each_coin` catches `Exception` | a non-`TraderError` crash must leave the loop and reach `main` |
| N15 | "refused: open orders exist" without the coin | MC4-F-8 text |
| N16 | "CYCLE OK/FAILED" without the coin | MC4-F-8 text |

Caught (18): `_run` passing `{}` instead of `bot.state()`; `summary` ignoring the state; `summary` catching `TraderError` only; `status` without `ValueError` / without `TraderError`; `state_error` always null; `trade_recorded` always null; `status` writing the file; `pending` hidden; `each_coin` without the catch, with error code 0, with `min()`; `testnet_flatten` always 0; no leftovers line; trade count fixed; max fixed; a leftover counted as a trade; `_run` catching `TraderError` only around the summary.

The adjudication's "tests for MC4-F-8" is therefore true for the exit code and not for the two texts. Correction: assert `"BTC: refused"` and `"ETH: CYCLE OK"` with `capsys` in `test_one_coin_failing_...`; assert `state_file` and `state_found` in the two `status` tests; one `each_coin` test with a `RuntimeError`.

### MC5-F-7 (info) Small points

- **One-liner (`README.md:63`).** Run on sample files (the same text, path passed as an argument): the entry is removed and every other key kept (`pending`, `block`, other coins); a missing key (`XRP` twice, lower case `btc`), a v1 file without `pos`, a file that is not JSON and a missing file all end with a traceback and exit 1 **before** the file is opened for writing, so the file is untouched. `open(p, "w")` on an existing file keeps its owner and mode, and the command runs as `trader`. Limits: the write is not atomic and not synced (a power cut during it leaves an empty file; the next `status` then shows `state_error`, and the timer is stopped), and an unconfirmed `pending` order of that coin keeps the coin managed (`clear ID` is the tool for that). Acceptable as written.
- **"run `status` (no `state_error`)"** (`README.md:64`): the key is always printed; the good value is `"state_error": null`. Say so.
- **"Open trades N"** (`trader.py:1162`) counts every line, WARNING lines too. A dust amount of a coin that has no price now is counted as one open trade (probe P8: 0.001 ETH, no price: "Open trades: 1 of max 2" plus the WARNING). N can be above M ("4 of max 3", tested) with exit-only coins; that is honest. The step's own count (`busy`) also includes paused coins, so the two numbers can differ; the summary's is the one about holdings.
- `status` prints `state_found: true` together with `state_error` for a broken file and then shows `pending: []`, `block: null`: read `state_error` first. Fine.

## What holds (MC4 repairs checked)

| ID | Check |
|---|---|
| MC4-F-1 | `summary` takes the state; `_run` passes `bot.state()`; exit-only coin from `pos` gets its WARNING and counts in the value (tests; N1, N2 caught). |
| MC4-F-2 | Empty, not JSON, non-object, unknown layout: `state_error` set, balances and orders printed, exit 0 (probe P1; N5-N7 caught). Wrong inner types: MC5-F-4. |
| MC4-F-3 | `state_file`, `state_found`, per coin `trade_recorded` (the `pos` entry or null). Server record shows them in use. |
| MC4-F-4 | Rollback text: timer first, `block` condition, 01fc213 named (it exists and honours a `STOP` file), no state file, no `state.v1.json`. Only MC5-F-1's wording. |
| MC4-F-5 | One exact command; verified above. |
| MC4-F-6 | "Open trades N of max M" and "Small leftovers: ..."; value still counts leftovers; "No open trade." is gone from code, tests and README consistently. |
| MC4-F-7 | `each_coin`: a `TraderError` is printed, the loop goes on, exit code is the worst (0 < 1 < 2); `market(c)` is inside the `try`. |
| MC4-F-8 | Both lines name the coin (untested, N15/N16); `testnet-flatten` exits 1 when not FILLED. The cycle ignores it: MC5-F-2. |
| MC4-F-9 | Tests exist; my 24 probes on the repair itself: 18 caught. |
| MC4-F-10 | `summary` never raises (N3 caught). The argument can: MC5-F-5. |
| MC4-F-11 | README: timer stopped first, refusal of a coin in a trade explained. Server record: done in that order. |
| MC4-F-12 | `prelive_check.sh:56-57` prints `TimeoutStartUSec`; read-only; the script has no `set -e`, so a failing `systemctl` does not stop it. Server record: `30min` installed. |
| MC4-F-13, F-14 | Texts correct. |

Also: the live refusals of both testnet commands are unchanged (mode check first, before the lock and before any exchange call); the hourly path is unchanged except the summary call; `ruff` clean.

## What I could not check

- Anything on the server or on Binance; the two records are taken as written by their author (pasted output, not seen by me).
- The one-liner under `sudo -u trader` on Linux with the real path and the real file's permissions (run here on Windows with a temp path).
- `systemctl is-active` output for this unit after a failed step (MC5-F-1 rests on documented systemd behaviour for `Type=oneshot`, not on a run).
- The two Linux-only lock tests (skipped on Windows), so the unlocked read in MC5-F-5 was reasoned, not raced.
- How Telegram shows the longer summary.
