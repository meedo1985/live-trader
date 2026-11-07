# Ponytail review of the whole live-trader app at 39421b0, and repairs

- Reviewer: Claude Opus 5.5 (`claude-opus-5-5`), ponytail-review skill, 2026-11-07, whole app (trader.py, deploy units, tests). Same model as the author: not an independent review.
- Owner instruction: "fix all".

| # | Finding | Repair |
|---|---|---|
| 1 | Must fix: a crash that is not a `TraderError` (e.g. `KeyError` on an unexpected Binance reply, a damaged `state.json`) sent no alert; a repeated crash would stop the bot silently. | `main()` alerts `Trader crashed (<mode>): <type>` (type only, no request text) and re-raises. Test: `test_any_crash_is_alerted_then_raised` (fails without the repair). |
| 2 | Should fix: `resume` and `clear` did not take the step's lock, so a step running at the same moment could save over the owner's change (a cleared order back, already alerted, bot quietly paused). | Both commands run inside `single_instance(state/lock)`; during a step they refuse with "another step is running" and change nothing. Test: `test_owner_commands_wait_for_a_running_step` (Linux only, like the existing flock test; skipped on this Windows laptop, not run here). |
| 3 | Should fix: no tests for 1 and 2. | The two tests above. |
| 4 | Nice to have: the LT4-S-1 state-key migration converts a format the server never wrote (first deployed at 350b8cc). | Removed with its test, on the owner's "fix all". This reverses the LT4-S-1 repair (`ADJUDICATION_350B8CC.md`): accepted residual is that a state file from before 8d8f7c0 would be read without its old pending keys; no such file exists on the server. |

Validation (Windows, Python 3.14, autonomous-quant-trader .venv): `python -m pytest tests -q -p no:cacheprovider` 45 passed, 2 skipped (both Linux-only lock tests); `ruff check --select E,F,B --line-length 120 trader.py tests` clean; crash test fails with the handler removed. Not run: the Linux-only lock test.
