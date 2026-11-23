# Adjudication of the Fable 5.2 review of multi-coin S6-S7 at 0c60926 (MC4-F-1..14)

- Review record: `review/FABLE_REVIEW_MULTI_S6_S7_0C60926.md` (committed dd3ccc5), verdict GO WITH CONDITIONS.
- Adjudicated and repaired by: Claude Opus 5.5 (`claude-opus-5-5`), the author of S6/S7, 2026-11-13.
  The reviewer is not an authority; each finding was checked against the code before acting.

| ID | Decision | What was done |
|---|---|---|
| MC4-F-1 | AGREE, repaired | `summary(ex, mode, result, cfg, st)`; `_run` passes `bot.state()` after the step, so an exit-only coin known only from the state gets its line and counts in the value. Tests: `test_summary_lists_an_exit_only_coin_from_the_state`, `test_hourly_summary_gets_the_coins_and_the_state`. |
| MC4-F-2 | AGREE, repaired | `status` catches `OSError`, `ValueError`, `TraderError` on the state file and prints `state_error`; balances and orders still print. Test: `test_status_survives_a_broken_state_file` (empty, not JSON, unknown layout). |
| MC4-F-3 | AGREE, repaired | `status` prints `state_file`, `state_found` and per coin `trade_recorded` (the `pos` entry). |
| MC4-F-4 | AGREE, repaired | README rollback to older code: stop timer and wait for the service first, require no `block`, name commit 01fc213, start without a state file, do not restore `state.v1.json`. |
| MC4-F-5 | AGREE, repaired | README gives one exact command (timer stopped, service inactive, as `trader`, JSON loaded and written by python), then `status`. |
| MC4-F-6 | AGREE, repaired (owner decision Q8 kept) | Summary adds "Open trades N of max M" and "Small leftovers: ..."; the test that pinned the omission now asserts the line. |
| MC4-F-7 | AGREE, repaired | `each_coin()` runs each coin of `testnet-flatten` / `testnet-cycle`, prints a coin's `TraderError` and goes on; exit code is the worst one. |
| MC4-F-8 | AGREE, repaired | "refused: open orders exist" and "CYCLE OK/FAILED" name the coin; `testnet-flatten` returns 1 when the sale is not FILLED. |
| MC4-F-9 | AGREE, repaired | Tests added for every listed row the reviewer asked for (M01, M03, M04, M06, M07, M08, M42, M09-M14, M18, M20, M21, M24, M28, M33-M36, M39). A local mutation run of 17 of them plus the new repairs (F-1, F-2, F-6, F-7, F-8, F-10): 17/17 caught (scratch copy, script not kept in the repo). M29 and M27 not tested, as the reviewer noted (harmless / Linux only). |
| MC4-F-10 | AGREE, repaired | `summary` wraps `_summary` in `except Exception`: any error gives the "alive ... Balances unavailable: <type>" text, so the hour still has a message. Test: `test_summary_never_raises_on_any_error`. |
| MC4-F-11 | AGREE, repaired | README order of work: stop the timer before the testnet commands, start it after; a coin with an open trade is refused by `testnet-cycle` until it closes. (The S0 "open testnet trade" was already found false on 11-13, SC-M-1: the server is flat.) |
| MC4-F-12 | AGREE, repaired | `prelive_check.sh` prints `TimeoutStartUSec`; README says to check it shows 30min after copying the units. Installing it on the server stays an owner step. |
| MC4-F-13 | AGREE, repaired | README notes the $6.40 trade usually cannot be BTC and the next coin is tried. |
| MC4-F-14 | AGREE, repaired | Module docstring step 5 and the `FEE_MARGIN` comment corrected. |

No finding left unrepaired.

## Checks after the repairs
- `python -m pytest -q tests`: 169 passed, 2 skipped (Linux-only lock tests).
- `ruff check --line-length 120 trader.py tests`: clean.
- Mutation probes: as in MC4-F-9.

## Conditions still open (owner / server)
1. Server: pull, copy both unit files, `daemon-reload`, confirm `TimeoutStartUSec=30min`.
2. Server: new `status` shows `open_orders_all_symbols` empty (closes MC3-F-5) before `COINS` is set.
3. Testnet: `testnet-flatten`, `testnet-cycle` per coin (CYCLE OK each, recorded), then 5-7 days.
