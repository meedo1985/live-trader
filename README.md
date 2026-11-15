# live-trader

A small automatic USDT spot trader for a short list of coins (BTC by default),
separate from `autonomous-quant-trader`.

**Rule (owner, 2026-11-03; several coins since the multi-coin change):** every
hour, for the coins in `COINS` in list order, the first coin with no open trade
whose last closed hourly close is above its 168-hour average is bought with
20% of free USDT. Then one OCO is placed on Binance: take profit +10%, stop
-5% (market stop). At most one new buy per hour, at most `MAX_OPEN_TRADES`
trades open (code ceiling 3).

**BTC check (owner, 2026-11-15):** no new buy of any coin while BTC's last
closed hourly close is at or below its 1200-hour (50-day) average. It only
blocks buys; exits already on Binance are never touched. Evidence and its
limits: `review/backtest-2026-11-15/` (6-year test: 50 USDT -> about 121 with the
check, about 54 without (40.9 when the 80% halt stops it); not proof). The BTC
prices for the check come from Binance's public live market data in every mode
(unsigned, no key): testnet keeps too little history (BG1-F-1).

**This rule is not shown to make money.** Expect losing streaks. Only use
money you can afford to lose. Start: about $50.

## Settings (env file `/etc/live-trader/env`)
- `COINS=BTC,ETH,SOL,XRP` — coin names only, quote is always USDT. **Leave the
  line out for BTC only** (the behaviour before the multi-coin change). Owner
  decisions: no BNB, no other coins without a new Binance check record.
- `MAX_OPEN_TRADES=1..3` — leave out for 1.
- Live stage 1: `COINS=BTC,ETH`, `MAX_OPEN_TRADES=2` for 1 to 2 weeks; up to
  the four coins and 3 open trades only after a written check of those logs.
- Doubtful values (empty line, a pair like `BTCUSDT`, a stablecoin, a coin
  listed twice, more than 3 trades) stop the bot with an error message.

## What it can lose
- Trades are 20% of free USDT: $10, $8, $6.40 with $50. A fourth would be too
  small for Binance's minimum order, so 3 is the real limit at this size.
  The $6.40 trade usually cannot be BTC (one BTC lot is about $1, too coarse
  for a valid stop at that size); the bot then tries the next coin.
- One stop loses about $0.50. **Three stops together lose about $1.20 to
  $1.50** (about 3% of the account), more if a fast drop fills the market stop
  below -5%. More coins also means more fees and more messages.
- Coins held plus a new buy never exceed 50% of the whole account.

## Safety built in
- Exits are held on Binance (OCO) once placed. **Gap:** between a buy filling
  and its OCO being placed (normally under a second) a crash, or a read that
  still fails after 3 tries, leaves that coin without exits until the next
  hourly step, which protects it first. If a buy's reply is lost, the bot asks
  Binance again a few seconds later and normally protects the fill at once;
  if Binance still cannot say, or the exits cannot be confirmed, you get a
  Telegram message.
- Every step, in order: finish an interrupted buy (its id is saved before
  sending and Binance is asked for it); read the open orders of ALL symbols;
  then **each coin on its own**: accept only this bot's own complete OCO as
  protection, protect a coin that has no exits, or sell it and check the sale
  filled. One coin's error never skips another coin's protection. Only then,
  and only if every coin is flat or already protected, is a new trade
  considered.
- **Any open order not placed by this bot, on any symbol, pauses new trades**
  (one alert names the symbols); the bot takes no action on that coin.
- A coin removed from `COINS` while held stays protected (exit-only) and is
  never bought again.
- A coin that is halted or delisted gets no orders; if the bot holds it you
  get an alert. If Binance stops answering for a delisted coin (error every
  hour, other coins still protected): remove it from `COINS`; if the bot still
  had a trade on it, check Binance, then remove its entry under `pos` in the
  state file (MC3-F-10). Never edit that file by hand with an editor: a typo
  stops every step before any protection. Use exactly (replace XRP):
  `sudo systemctl stop live-trader.timer`, wait until
  `systemctl is-active live-trader.service` no longer says `activating`
  (`inactive` or `failed` are both fine), then
  `sudo -u trader python3 -c 'import json,sys; p="/var/lib/live-trader/state/state.json"; d=json.load(open(p)); d["pos"].pop(sys.argv[1]+"USDT"); json.dump(d,open(p,"w"))' XRP`,
  run `status` (`"state_error": null`), then `sudo systemctl start live-trader.timer`.
  (The write is not atomic; that is why the timer must be stopped first.)
- A step slower than 10 minutes buys nothing (prices too old). systemd stops a
  hung step after 30 minutes.
- **When it is not sure, it asks you.** An order whose outcome is uncertain
  (lost reply, Binance 5xx, error -1006/-1007 "status unknown", "no such
  order" right after sending) stays "pending": the bot keeps protecting what
  it holds but opens NO new trade. If Binance still cannot confirm it after an
  hour you get a Telegram message: look at the order on Binance, then run
  `trader.py clear <id>`.
- **If protection fails and the bot has to sell at market, it stops new
  trades** (no buy/sell loop burning fees) until you look and run
  `trader.py resume`. Any other Binance rejection (4xx, including 429) counts
  as "not done"; for exits that also means a market sell and a stop until
  `resume`.
- Stops new trades if the whole account (USDT plus every coin the bot looks
  after, at last price, leftovers included) falls below 80% of
  `START_EQUITY`. To start again lower `START_EQUITY` and run
  `trader.py resume` (resume alone halts again at the next step). Protection
  never stops.
- `touch /var/lib/live-trader/STOP` stops NEW trades (held coins stay
  protected); delete it to resume.
- Three "alive" Telegram messages a day (06, 12, 18 UTC): last step, account
  value, "Open trades N of max M", one line per coin held with its take
  profit and stop, or a WARNING if a coin is held without both exits, and
  any small leftovers. **No message at 06/12/18 UTC means check
  the server** (stopped, down, or that step failed: then an error alert came
  instead).
- One process at a time (file lock). systemd creates the state folder
  (`StateDirectory=live-trader`). A log write failure never stops protection.
- Testnet unless `MODE=live`. Live mode refuses to start without
  `TELEGRAM_TOKEN` and `TELEGRAM_CHAT` in the env file.
- Leftovers below Binance's minimum order (about 5 USDT) cannot be sold; they
  stay, count in the account value, and join that coin's next exits. Up to
  one per coin can exist at once.
- A `STOP_LOSS` exit is a market order: in a fast drop it can fill below -5%.

## Account rules (important)
- **Use a separate sub-account that holds ONLY the bot's USDT and none of the
  listed coins.** The bot treats every listed coin in the account as its own
  trade (it puts exits on it or sells it), and it spends 20% of ALL free USDT.
- **Place no orders in that account yourself**, on any symbol: the bot pauses.
- API key: **enable Spot trading only (no Margin, Futures or Options). Never
  enable withdrawals. Restrict it to the server's IP address.**
- Adding money: `touch /var/lib/live-trader/STOP`; deposit USDT only; set
  `START_EQUITY` to the new whole-account value shown by `status`; delete
  `STOP`; note date, amount and new `START_EQUITY` in a review record. Not
  before live stage 1 has its written check; more than $200 in total needs a
  written check first.

## Owner commands
On the server, as the `trader` user, with the env file (the bot refuses root
and any unknown command):

    sudo -u trader bash -c 'set -a; . /etc/live-trader/env; set +a; python3 /opt/live-trader/trader.py status'

- `status` — which state file it read, the BTC check (`btc_gate`), every coin (held, price, buy signal, recorded trade), USDT, account value,
  pending orders, a stop reason if any, and the open orders of ALL symbols.
  Changes nothing.
- `resume` — allow new trades again after a stop.
- `clear <id>` — after checking Binance: forget an unconfirmed order.
- `testnet-flatten` — testnet only: sell the pre-filled amounts of the listed
  coins.
- `testnet-cycle [COIN]` — testnet only: one real $10 buy -> exits -> cancel
  -> sell, for every listed coin or only COIN (must be in `COINS`).

Put `TRADER_HOME=/var/lib/live-trader` in the env file so these use the bot's
real state.

## Order of work
1. Testnet (fake money): keys from https://testnet.binance.vision (log in
   with GitHub, "Generate HMAC_SHA256 Key"). After pulling a new version:
   `sudo cp deploy/live-trader.service deploy/live-trader.timer /etc/systemd/system/`
   and `sudo systemctl daemon-reload`; check
   `systemctl show live-trader.service -p TimeoutStartUSec` says `30min`.
   **Stop the timer first** (`testnet-flatten` takes no lock and could sell
   a coin the hourly step just bought). Run `status`: `state_found` and
   `state_file` as expected, and `open_orders_all_symbols` empty. Then
   `testnet-flatten`, then `testnet-cycle` (must print `CYCLE OK` for every
   coin; a coin with a trade open is refused until that trade closes), then
   start the timer again for 5 to 7 days of hourly steps with the coins set
   and `MAX_OPEN_TRADES=3`.
2. Only then a real key and `MODE=live` (stage 1 settings above), with about
   $50 in USDT. Switching: stop the timer, move `/var/lib/live-trader/state`
   aside (testnet state must not carry over), set `MODE=live` and
   `START_EQUITY` = the real USDT balance, check the clock is synced
   (`timedatectl`), run `status` (mode live, about 50 USDT, no coins, no
   orders), start the timer.

## Rollback
- **Fewer coins, same code (preferred):** remove the `COINS` and
  `MAX_OPEN_TRADES` lines (BTC only, one trade). Coins still held stay
  protected until their trades close; nothing new is bought there.
- **Older code** (01fc213, the last BTC-only version the server ran):
  1. stop the timer and wait until `systemctl is-active live-trader.service`
     no longer says `activating` (`inactive` or `failed`; a step at minute 02
     could still buy);
  2. run `status`: go on only with no coin held, no pending order and no
     `block` (a stop reason would be lost; if there is one, clear its cause
     first or keep a `STOP` file in place);
  3. `git -C /opt/live-trader checkout 01fc213`, copy its unit files back,
     `sudo systemctl daemon-reload`;
  4. move `/var/lib/live-trader/state/state.json` aside and start without a
     state file. Do not restore `state.v1.json`: it is the oldest copy and
     holds stale entries;
  5. start the timer. Older code reads BTC only and would not look after
     other coins.

Tests: `python -m pytest tests` (fake exchange, no network).
