# Finding LT8-OWN-1: Telegram alerts were never configured (2026-11-08)

Found by: owner check, guided by Claude Opus 5.5 (claude-opus-5-5).
After `testnet-cycle` (13:24Z) the owner received no `[testnet-cycle]` alert.
`grep -o '^TELEGRAM_[A-Z]*' /etc/live-trader/env` printed nothing: the env file had
no TELEGRAM_TOKEN/TELEGRAM_CHAT, so `telegram()` silently skipped every alert since
deployment (Fable LT6 listed this as an unverified assumption). Every earlier review
assumed alerts reached the owner.

Repair (server, owner): chat id + token copied from /etc/aqt/telegram into
/etc/live-trader/env without displaying them; test "live-trader test" sent with
`trader.telegram` as the trader user: **arrived** (owner confirmed).

Repair (code): `_run` refuses MODE=live unless both TELEGRAM_TOKEN and TELEGRAM_CHAT
are set (TraderError, printed to the journal). Test added. Testnet still runs
without them. Validation: pytest 56 passed, 2 skipped; ruff check clean.
