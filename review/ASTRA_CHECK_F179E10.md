# Astra check of live-trader f179e10 (prompt at 106a273)

- Reviewer: Codex `gpt-6-astra`, reasoning effort high, `codex exec -s read-only` (run log model line: `model: gpt-6-astra`; session 01a1b6ad-51eb-75c2-9b21-3651991c7a3c; 70,033 tokens), 2026-11-07.
- Prompt: review/ASTRA_CHECK_PROMPT_F179E10.md. Finding IDs AS-1 (BLOCKER), AS-2 (NON-BLOCKING). Verdict: **FIX**.
- Adjudication and repairs: review/ADJUDICATION_F179E10.md.

## Report (verbatim)

What this change does: It alerts unexpected step crashes, locks `resume` and `clear`, and removes the old-state migration. Reviewed `106a273`; its code matches `f179e10`.

**Verdict: FIX.**

1. **AS-1 — BLOCKER — Startup failures still stop trading without alerting the owner.**  
   [trader.py:613](/D:/PMP-programs-for-sharawi/live-trader/trader.py:613), [trader.py:620](/D:/PMP-programs-for-sharawi/live-trader/trader.py:620). An environment edit that removes `START_EQUITY` or makes it invalid causes every hourly run to fail before the handler. I reproduced missing-key, invalid-equity, and nonpositive-equity failures with **zero alerts**. Recovery also never runs, potentially leaving previously unprotected BTC without exits across multiple hours.  
   **Minimal correction:** initialize alerting first, then put startup validation and command dispatch inside the exception boundary. Preserve a failing exit status and secret-free diagnostics. Add a startup-failure test.

2. **AS-2 — NON-BLOCKING — The existing error path can disclose a malformed API key.**  
   [trader.py:117](/D:/PMP-programs-for-sharawi/live-trader/trader.py:117), [trader.py:623](/D:/PMP-programs-for-sharawi/live-trader/trader.py:623). With an accidental newline in `BINANCE_API_KEY`, Python’s HTTP header validation includes the complete value in its `ValueError`. `_call()` copies that into `Ambiguous`; `main()` sends it to Telegram and logs it. A network-free probe reproduced this using a synthetic key. This predates the diff and requires malformed configuration.  
   **Minimal correction:** omit the underlying exception’s text from that wrapper, retaining method, endpoint, and exception type; add a secret-sentinel test.

The remaining requested checks:

- **Crash handling:** The new unexpected-exception alert contains only validated mode and exception type; its re-raise preserves failure. `TraderError` returns `1`. Errors in `status`, `resume`, `clear`, and `testnet-flatten` bypass both handlers. `KeyboardInterrupt` and `SystemExit` also bypass them because they inherit directly from `BaseException`; injected `SystemExit(0)` remains successful. There is no such exit inside the current trading path. [Python exception hierarchy](https://docs.python.org/3/library/exceptions.html), [systemd exit handling](https://man7.org/linux/man-pages/man5/systemd.service.5.html).
- **Locking:** Correct for the stated Linux deployment. Opening the existing lock file with `"w"` truncates its contents without replacing it or releasing another process’s lock. Separate opens conflict even within one process. Both commands acquire the lock before reading state; refusal leaves trading state unchanged. Windows deliberately provides no concurrency protection. [Linux `flock`](https://man7.org/linux/man-pages/man2/flock.2.html), [`open`](https://man7.org/linux/man-pages/man2/open.2.html).
- **Migration removal:** Safe under the supplied deployment history: `350b8cc` already uses `pending` and `block`. Restoring pre-refactor state would silently ignore old pending orders and halts, but I found no evidence that this occurred on the server.
- **LT1–LT5 regressions:** No additional qualifying regression found. The documented subminimum BTC residual remains the accepted LT5-S-2 limitation.
- **Tests:** The new crash test passed and failed when I removed the handler **in memory**. It misses startup and command failures. By inspection, removing either command lock would fail the Linux test; that test does not assert successful `clear` persistence or exercise actual separate processes.

Validation: 11 existing tests ran directly without file writes; another 31 existing scenarios passed with persistence and locking replaced by in-memory substitutes.

**Not verified:** the full filesystem test suite, Linux lock execution, deployed state/history, live systemd behavior, or authenticated exchange/Telegram calls. No files were modified.
