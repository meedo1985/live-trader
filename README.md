# live-trader

A small automatic BTCUSDT spot trader, separate from `autonomous-quant-trader`.

**Rule (owner, 2026-11-03):** every hour, if no trade is open and BTC's last
closed hourly close is above its 168-hour average, buy BTC with 20% of free
USDT; then place one OCO on Binance: take profit +10%, stop -5% (market stop).

**This rule is not shown to make money.** Expect losing streaks. Only use
money you can afford to lose. Start: about $50.

## Safety built in
- Exits are held on Binance (OCO) once placed. **Gap:** between the buy filling
  and the OCO being placed (normally under a second) a crash leaves BTC without
  exits until the next hourly step, which protects it first.
- Every step, in order: finish an interrupted buy (its id is saved before
  sending and Binance is asked for it); accept only this bot's own OCO as
  protection (any other open order pauses the bot); protect BTC that has no
  exits, or sell it and check the sale filled; only then consider a new trade.
- **When it is not sure, it asks you.** An order whose outcome is uncertain
  (lost reply, Binance 5xx or 429, "no such order" right after sending) stays
  "pending": the bot keeps protecting what it holds but opens NO new trade.
  If Binance still cannot confirm it after an hour you get a Telegram message:
  look at the order on Binance, then run `trader.py clear <id>`.
- **If protection fails and the bot has to sell at market, it stops new
  trades** (no buy/sell loop burning fees) until you look and run
  `trader.py resume`. The 80% account drop also stops new trades until `resume`.
- Owner commands (on the server, as the `trader` user, with the env file):
  `trader.py status`, `trader.py resume`, `trader.py clear <id>`.
- Only this bot's own complete OCO, covering all sellable BTC, counts as
  protection; a partly filled or lone leg, or extra BTC beside the OCO, makes
  the bot cancel its own legs and protect everything held.
- One open trade at most; one process at a time (file lock). systemd creates
  the state folder (`StateDirectory=live-trader`). A log write failure never
  stops protection.
- `touch /var/lib/live-trader/STOP` stops NEW trades (existing BTC is still
  protected); delete it to resume.
- Stops new trades permanently (until you edit `state/state.json`) if USDT +
  BTC falls below 80% of `START_EQUITY`.
- Testnet unless `MODE=live`.
- **Use an account (or sub-account) that holds only USDT and BTC for this bot,**
  and place no orders on BTCUSDT yourself: the bot pauses if it sees them, and
  its 80% check counts only USDT and BTC.
- Leftover BTC below Binance's minimum order (about 5 USDT) cannot be sold; it
  stays in the account and is included in the next trade's exits.
- A `STOP_LOSS` exit is a market order: in a fast drop it can fill below -5%.
- API key: **enable Spot trading only. Never enable withdrawals. Restrict it to
  the server's IP address.**

## Order of work
1. Testnet (fake money) for at least a few days: keys from
   https://testnet.binance.vision (log in with GitHub, "Generate HMAC_SHA256 Key").
2. Only then a real key and `MODE=live`, with about $50 in USDT.

Tests: `python -m pytest tests` (fake exchange, no network).
