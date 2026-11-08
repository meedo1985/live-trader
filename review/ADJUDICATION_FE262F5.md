# Adjudication of the Fable re-check of fe262f5 (2026-11-08)

Record: FABLE_RECHECK_FE262F5.md (committed c8ddc88). Adjudicated and repaired by
Claude Opus 5.5 (claude-opus-5-5). Validation: `pytest -q tests` 55 passed,
2 skipped (Linux-only lock tests); `ruff check --line-length 120 .` clean.
The directory fsync runs only where `os.O_DIRECTORY` exists (Linux server); it is
not exercised by the Windows test run.

| ID | Decision | What was done |
|----|----------|---------------|
| LT7-F-1 | REPAIRED | Ambiguous buy settled as final with no fill returns "flat; buy did not fill", no false alert. Test added. |
| LT7-F-2 | ACCEPTED, documented | Fail-safe (next step protects; block until resume). README now says "normally protects the fill at once" and names the lag case. Not deferred-without-block: a double read already covers the usual lag; keeping the block is the safer reading. |
| LT7-F-3 | REPAIRED | `save` fsyncs the directory after replace (POSIX). |
| LT7-F-4 | REPAIRED | testnet-cycle: try/finally cancels its OCO, waits RECHECK_S, flattens; prints "now run: trader.py status". Test with a crash after the buy. |
| LT7-F-5 | ACCEPTED (operational) | TRADER_HOME in the env file is a switch condition (already in README). |
| LT7-F-6 | NO ACTION | Confirmed OK. |
| LT7-F-7 | ACCEPTED (operational) | Owner does one manual start after installing the unit and checks the journal. |
