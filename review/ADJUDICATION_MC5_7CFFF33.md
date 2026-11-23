# Adjudication of the Fable 5.2 re-check of MC4 repairs at 7cfff33 (MC5-F-1..7)

- Review record: `review/FABLE_RECHECK_MULTI_7CFFF33.md` (committed 82e38af), verdict GO WITH CONDITIONS.
- Adjudicated and repaired by Claude Opus 5.5 (`claude-opus-5-5`), 2026-11-13.

| ID | Decision | What was done |
|---|---|---|
| MC5-F-1 | AGREE, repaired | README (hand-edit and rollback): wait until `is-active` no longer says `activating` (`inactive` or `failed`). |
| MC5-F-2 | AGREE, repaired | `testnet_cycle`: `ok = testnet_flatten(...) == 0 and ok` (the flatten always runs first). Test `test_cycle_with_a_sale_not_filled_fails`. The record at 7cfff33 stands: all four sales were FILLED. |
| MC5-F-3 | AGREE, repaired (text) | The per-coin error line adds "something may be left on Binance; run: trader.py status". No Telegram alert added: testnet commands are run by hand and their output is read on screen. |
| MC5-F-4 | AGREE, repaired | `status` catches any exception while reading and shaping the state file (also valid JSON of the wrong shape, checked by calling `managed()` inside the `try`). Tests for `{"pending":[1]}`, `{"pos":5}` and an unreadable path. |
| MC5-F-5 | AGREE, repaired | A failed summary now sends "Trader check (<mode>): alive, but the summary failed: <type>" (exit code still 0); `state()` docstring corrected. |
| MC5-F-6 | AGREE, repaired | Asserts added: coin named in "refused" and "CYCLE FAILED" lines, `state_file` and `state_found`, `each_coin` lets a non-TraderError through, `OSError` path in `status`. |
| MC5-F-7 | partly repaired | README: `"state_error": null` and why the timer must be stopped (non-atomic write). **Not repaired:** "Open trades N" counts a held coin without a price as a trade. Kept on purpose: such a coin is held and unprotected-or-unknown, which is what the owner should see counted. |

## Checks
- `python -m pytest -q tests`: 176 passed, 2 skipped (Linux-only lock tests).
- `ruff check --line-length 120 trader.py tests`: clean.

Server: the running testnet week is unaffected (MC5 changes touch only testnet commands, `status`, the summary failure path and README). Pull before live.
