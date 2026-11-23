# Astra check of multi-coin S1-S3 (code at eb58326, prompt at 3819c1b)

- Reviewer: Codex `gpt-6-astra`, reasoning effort high, `codex exec -s read-only` (run log model line: `model: gpt-6-astra`; session 01a1d54a-753b-7940-a6d5-ce3017903ba5; 115,311 tokens), 2026-11-13.
- Prompt: review/ASTRA_CHECK_PROMPT_MULTI_EB58326.md. Finding IDs AS-M-n: **none raised**. Verdict: **ACCEPT WITH NOTES (S1-S3 only)**.
- Nothing to adjudicate or repair. Notes taken forward:
  - Astra could not run the tests (no pytest in its sandbox). The author ran them on this code: `python -m pytest -q -p no:cacheprovider tests` on Windows at e8529e7 (trader.py and tests unchanged since) = 113 passed, 2 skipped (Linux-only); `ruff check --line-length 120 .` clean; Linux run in ADJUDICATION_MC1_0D2A865.md = 115 passed.
  - Exit-only trading for a removed coin is not implemented until S4; the current test proves only the membership flag. S4 must add a trading test.
  - Binance acceptance of the new client ids (36-char limit undocumented) stays unproven until `testnet-cycle` per coin (S6 gate).
  - Real `fcntl` concurrency and directory-fsync durability not exercised.

## Report (verbatim)

**Verdict: ACCEPT WITH NOTES — for S1–S3 only.**

Reviewed `3819c1b` on `claude/gallant-clarke-0nme36` against `main` (`ef3c839`). Confirmed `trader.py` and tests are identical to `eb58326`. No files modified.

**No new AS-M findings.** I found no new defect meeting your reporting criteria, and no incorrectly implemented repair warranting reopening a prior finding. Previously recorded issues are not repeated here.

- **BTC compatibility:** 13 two-step, in-memory scenarios matched `main` for orders, quantities, results, balances and alerts, after normalizing the intended ID changes and previously recorded close-alert wording. Default `status` output matched byte-for-byte.
- **Migration and backup:** 96 v1/v2/mixed-state combinations preserved entries, pending intents, `asked`, and `block`; migration was idempotent and left its input unchanged. Simulated failures during backup, before state replacement and after replacement recovered without losing pending/block data. Missing state returned fresh v2 state; eight invalid-file examples were refused without alteration. These checks do **not** establish exhaustive corrupt-state validation.
- **Locking:** Every production caller of `Bot.state()` holds the existing process lock. Backup precedes migration save; owner commands retain that lock through their final save.
- **Symbols and IDs:** All ten per-symbol Binance methods forwarded the supplied symbol in request-parameter probes. All seven generated ID kinds satisfied `[A-Za-z0-9_-]{1,36}` for the four chosen coins and a ten-character base. Legacy BTC exit IDs remain recognized; settlement uses the intent’s symbol.
- **Configuration and exit-only:** Defaults remain BTC/1. Non-default configurations are explicitly refused. `managed()` marks removed coins exit-only, but actual exit-only trading remains unimplemented and unreachable through the CLI until S4.
- **Test strength:** The new assertions meaningfully check migration contents, persisted v2 state, backups, symbol mismatches, legacy classification and configuration rejection. The exit-only test proves membership flags, not trading behavior.

**Not verified:** The suite could not start: `python -B -m pytest -q -p no:cacheprovider tests` returned **`No module named pytest`**. I did not reproduce the recorded Linux test results, exercise real `fcntl` concurrency/directory-fsync durability, contact the server, or place orders. Binance acceptance of the new IDs remains untested; its [REST trading documentation](https://developers.binance.com/en/docs/catalog/core-trading-spot-trading/api/rest-api/trade) does not establish the stated 36-character limit.
