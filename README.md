# live-trader

A small automatic BTCUSDT spot trader, separate from `autonomous-quant-trader`.

**Rule (owner, 2026-11-03):** every hour, if no trade is open and BTC's last
closed hourly close is above its 168-hour average, buy BTC with 20% of free
USDT; then place one OCO on Binance: take profit +10%, stop -5% (market stop).

**This rule is not shown to make money.** Expect losing streaks. Only use
money you can afford to lose. Start: about $50.

## Safety built in
- Exits are held on Binance (OCO) once placed. **Gap:** between the buy filling
  and the OCO being placed (normally under a second) a crash, or a read that
  still fails after 3 tries, leaves BTC without exits until the next hourly
  step, which protects it first. If a buy's reply is
  lost, the bot asks Binance again a few seconds later and normally protects
  the fill at once (if Binance's balance still lags, it sells or protects next
  step and stops new trades until `resume`); if Binance still cannot say, or the exits cannot be confirmed, you
  get a Telegram message.
- Every step, in order: finish an interrupted buy (its id is saved before
  sending and Binance is asked for it); accept only this bot's own OCO as
  protection (any other open order pauses the bot); protect BTC that has no
  exits, or sell it and check the sale filled; only then consider a new trade.
- **When it is not sure, it asks you.** An order whose outcome is uncertain
  (lost reply, Binance 5xx, error -1006/-1007 "status unknown", "no such
  order" right after sending) stays
  "pending": the bot keeps protecting what it holds but opens NO new trade.
  If Binance still cannot confirm it after an hour you get a Telegram message:
  look at the order on Binance, then run `trader.py clear <id>`.
- **If protection fails and the bot has to sell at market, it stops new
  trades** (no buy/sell loop burning fees) until you look and run
  `trader.py resume`. Any other Binance rejection (4xx, including 429 rate
  limit, which Binance does not execute) counts as "not done"; for exits that
  also means a market sell and a stop until `resume`.
- Owner commands (on the server, as the `trader` user, with the env file; the
  bot refuses root and any unknown command):
  `trader.py status`, `trader.py resume`, `trader.py clear <id>`. Put
  `TRADER_HOME=/var/lib/live-trader` in the env file so these use the bot's
  real state.
- Only this bot's own complete OCO, covering all sellable BTC, counts as
  protection; a partly filled or lone leg, or extra BTC beside the OCO, makes
  the bot cancel its own legs and protect everything held.
- Three "alive" Telegram messages a day (06, 12, 18 UTC): last step, account
  value, open trade with its take profit and stop, or a WARNING if BTC is held
  without both exits. **No message at 06/12/18 UTC means check the server**
  (stopped, down, or that step failed: then an error alert came instead).
- One open trade at most; one process at a time (file lock). systemd creates
  the state folder (`StateDirectory=live-trader`). A log write failure never
  stops protection.
- `touch /var/lib/live-trader/STOP` stops NEW trades (existing BTC is still
  protected); delete it to resume.
- Stops new trades if USDT + BTC falls below 80% of `START_EQUITY`. To start
  again you must lower `START_EQUITY` in the env file and then run
  `trader.py resume` (resume alone halts again at the next step).
- Testnet unless `MODE=live`. Live mode refuses to start without `TELEGRAM_TOKEN`
  and `TELEGRAM_CHAT` in the env file (no silent real-money bot).
- **Use a separate sub-account that holds ONLY the bot's USDT and NO BTC.**
  The bot treats every BTC in the account as its own trade (it puts exits on
  it or sells it), and it spends 20% of ALL free USDT. Place no orders on
  BTCUSDT yourself: the bot pauses if it sees them.
- Leftover BTC below Binance's minimum order (about 5 USDT) cannot be sold; it
  stays in the account and is included in the next trade's exits.
- A `STOP_LOSS` exit is a market order: in a fast drop it can fill below -5%.
- API key: **enable Spot trading only. Never enable withdrawals. Restrict it to
  the server's IP address.**

## Order of work
1. Testnet (fake money) for at least a few days: keys from
   https://testnet.binance.vision (log in with GitHub, "Generate HMAC_SHA256 Key").
   `trader.py testnet-cycle` runs one real buy -> exits -> cancel -> sell on
   testnet (refused in live mode) to prove the order path end to end.
2. Only then a real key and `MODE=live`, with about $50 in USDT. Switching:
   stop the timer, move `/var/lib/live-trader/state` aside (testnet state must
   not carry over), set `MODE=live` and `START_EQUITY` = the real USDT balance,
   check the clock is synced (`timedatectl`), start the timer.

Tests: `python -m pytest tests` (fake exchange, no network).
