# Adjudication of the Fable review of S1-S3 at 0d2a865 (`FABLE_REVIEW_MULTI_S1_S3_0D2A865.md`)

Author: Claude Opus 5.5, 2026-11-12. Verdict reviewed: GO WITH CONDITIONS, no blocker.
All 11 findings accepted; 7 repaired now, 4 deferred to the slice the review names.

| ID | Verdict | Repair |
|---|---|---|
| MC1-F-1 | AGREE, repaired | `Bot.state()` saves the migrated state at once (after the backup) whenever the file on disk differs from the current layout; every caller holds the step's lock. The file is v2 after the first step even when the step changes nothing, so S0 section 4 condition 3 holds as written. Test: `test_file_is_v2_after_the_first_step_even_when_nothing_changes` (checks the file, with the legacy OCO open, no order sent). |
| MC1-F-2 | AGREE, repaired | `migrate()` treats a top-level `entry` and symbol-less intents as BTCUSDT's whatever `v` says: they can only come from v1 code, so they are newer than `pos` and win. Tests: `test_mixed_file_from_older_code_is_healed` (the newer entry sets the exits; no KeyError). |
| MC1-F-3 | AGREE, repaired | Only a JSON object the code understands is ever copied (non-object and unknown layouts are refused first, nothing copied, file untouched). `state.v1.json` keeps the first old file; a different later one gets `state.v1.<UTC time>.json`. Tests: `test_a_second_different_old_file_gets_its_own_backup`, `test_unreadable_state_is_refused_and_not_copied`. README wording ("restore your manual copy, not state.v1.json once a trade has happened since") is for S7. |
| MC1-F-4 | AGREE, repaired | `market()` refuses a malformed coin name (`COIN_OK`, 2-10 of A-Z0-9), so every id kind fits 36 characters and `cid()` cannot fail inside `_protect`/`_sell_all`; the duplicated loop in `_protect` is removed. `TraderError` moved above `market()`. Test: `test_market_refuses_a_malformed_coin`. |
| MC1-F-5 | AGREE, repaired in part | The fake now records and asserts the symbol on every call (a wrong symbol fails the test). Added: legacy oco/sell intents through a step, `resume`/`clear` on a v1 file, mixed, corrupted and unknown files, the file (not memory) after the first step. Multi-symbol fakes come with S4. |
| MC1-F-6 | AGREE, repaired | `MAX_OPEN_TRADES` must be ASCII digits (`²` refused); a coin ending in USDT is refused as a pair; EUR, PYUSD, USDE and a few fiat/stable names added; `COINS=` or `MAX_OPEN_TRADES=` present but empty is refused instead of silently meaning the default. Tests in `test_config_refuses_doubtful_values`. |
| MC1-F-7 | AGREE, no change | As the plan says; README to say "run `status` after every env edit" (S7). |
| MC1-F-8 | AGREE, deferred to S4 | `_protect` of an exit-only coin will write a `pos` mark; non-USDT `lt-` orders will not make a symbol managed. |
| MC1-F-9 | AGREE, deferred to S6 | Alert and log numbers through `num()`. |
| MC1-F-10 | AGREE, owner | `BINANCE_CHECK_MULTI` record and the testnet `status`/state paste are still owed by the owner (S0 5.3, 6). |
| MC1-F-11 | AGREE, repaired | The refusal now says "check the file and restore your manual copy". |

Conditions from the review after this repair:
1. S1 may be deployed with the testnet trade open (unchanged).
2. MC1-F-1 repaired: S0 section 4 condition 3 stands as written.
3. MC1-F-2 and MC1-F-3 repaired.
4. Before S4: MC1-F-8 (MC1-F-4 and MC1-F-6 are done).
5. `BINANCE_CHECK_MULTI_<sha>.md` still required before S1 merges into main.

Validation (Linux, Python 3.13, as non-root user `tester`): `python -m pytest tests` 115 passed.
