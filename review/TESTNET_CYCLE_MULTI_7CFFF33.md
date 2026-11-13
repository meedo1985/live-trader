# Testnet cycle per coin at 7cfff33 (2026-11-13, 18:15-18:16Z)

Owner ran `multicoin_testnet_step2.txt` as root on 37.27.146.192 (MODE=testnet, timer stopped) and pasted the output. Checked by Claude Opus 5.5 (`claude-opus-5-5`).

## Settings
`COINS=BTC,ETH,SOL,XRP`, `MAX_OPEN_TRADES=3` appended to `/etc/live-trader/env`; env now shows MODE=testnet, TRADER_HOME, COINS, MAX_OPEN_TRADES.

## testnet-flatten (testnet pre-filled coins)
| Coin | Result |
|---|---|
| BTC | nothing to sell (0) |
| ETH | sold 1.00000000, FILLED, 1939.62 USDT |
| SOL | sold 4.00000000, FILLED, 320.48 USDT |
| XRP | sold 341.00000000, FILLED, 349.0817 USDT |

## testnet-cycle (all listed coins, $10 each)
| Coin | Buy | Entry | OCO take / stop (checked: floor +10% / ceil -5% to tick) | On Binance | Sell | Result |
|---|---|---|---|---|---|---|
| BTC | 0.00014 FILLED | 68873.35 | 75760.68 / 65429.69 ✓ | 0.00014 | FILLED 0.00014 | CYCLE OK |
| ETH | 0.0051 FILLED | 1939.51 | 2133.46 / 1842.54 ✓ | 0.0051 | FILLED 0.0051 | CYCLE OK |
| SOL | 0.124 FILLED | 80.11 | 88.12 / 76.11 ✓ | 0.124 | FILLED 0.124 | CYCLE OK |
| XRP | 9.7 FILLED | 1.0238 | 1.1261 / 0.9727 ✓ | 9.7 | FILLED 9.7 | CYCLE OK |

- The new client ids with the coin name (e.g. `lt-buy-cycle-XRP-<12 hex>`, 29 characters; `lt-tp-XRP-<16 hex>`) were accepted on testnet for all four coins: closes the S6 gate in ASTRA_CHECK_MULTI_EB58326 and S0 record 5.2 for these coins.
- XRP's 4-decimal tick and 0.1 step, SOL's 0.001 step, ETH's 0.0001 step all rounded correctly; no exponent text in logs (MC1-F-9).
- Note: ETH's OCO log line came 15 s after its SETTLED line (others 0-1 s); between them only the Telegram `[testnet-cycle]` alert is sent, so a slow Telegram call is the likely cause. Not an order risk (the OCO was already placed). Owner confirmed the four `[testnet-cycle]` Telegram messages arrived.

## status after
Flat on all four coins, USDT 89609.18 = account value, `pending: []`, `block: null`, `state_found: false` (the cycle uses a temporary state), `open_orders_all_symbols: []`. All four signals false at 18:16Z (closes below SMA168).

Next: start the timer for 5-7 days of hourly testnet steps (plan rollout gate 3). START_EQUITY stays 87000 (account now 89609; the 80% halt is at 69600).

## Timer started
Owner started the timer ~18:19Z; next run 19:02:00 UTC (list-timers). Its LAST 18:02:01 is not explained from the pasted output (when step 1 stopped the timer is not shown). Harmless either way: the status right after showed no state file and no open order on any symbol, so no step had acted with the four coins (it would have put exits on the pre-filled ETH, SOL and XRP). To confirm at the first log check: `journalctl -u live-trader.service --since "2026-11-13 17:30" -o cat`.
