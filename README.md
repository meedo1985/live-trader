# live-trader

A small automatic BTCUSDT spot trader, separate from `autonomous-quant-trader`.

**Rule (owner, 2026-11-03):** every hour, if no trade is open and BTC's last
closed hourly close is above its 168-hour average, buy BTC with 20% of free
USDT; then place one OCO on Binance: take profit +10%, stop -5% (market stop).

**This rule is not shown to make money.** Expect losing streaks. Only use
money you can afford to lose. Start: about $50.

## Safety built in
- Exits are held on Binance (OCO), so a crash of this program or the server
  never leaves a trade unprotected.
- One open trade at most. Unprotected BTC found at any step gets exits at once.
- `touch /var/lib/live-trader/STOP` halts everything; delete it to resume.
- Halts itself (permanently, until you edit `state/state.json`) if the account
  falls below 80% of `START_EQUITY`.
- Testnet unless `MODE=live`.
- API key: **enable Spot trading only. Never enable withdrawals. Restrict it to
  the server's IP address.**

## Order of work
1. Testnet (fake money) for at least a few days: keys from
   https://testnet.binance.vision (log in with GitHub, "Generate HMAC_SHA256 Key").
2. Only then a real key and `MODE=live`, with about $50 in USDT.

Tests: `python -m pytest tests` (fake exchange, no network).
