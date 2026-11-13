# Server check before multi-coin S2 (S0 section 6 item 2)

Author: Claude Opus 5.5 (`claude-opus-5-5`), 2026-11-13. Source: `deploy/prelive_check.sh`
(c050a3a), run by the owner as root on 37.27.146.192 at 2026-11-13 14:18:10 UTC. Read-only.

## Results

| Check | Result |
|---|---|
| Clock | synchronized, NTP active |
| Code running | 01fc213 (main's later commits ef3c839, edfa800 are records only); branch not deployed |
| Env file | `640 root:trader`; `MODE=testnet`, `START_EQUITY=86000`, `TRADER_HOME=/var/lib/live-trader`; API key, secret, Telegram token and chat set. `COINS` and `MAX_OPEN_TRADES` absent (= BTC, 1: today's behaviour) |
| Timer | enabled, active, last run 14:02:01, next 15:02 |
| Failed units | none |
| Errors/alerts last 24 h | none |
| Last 5 runs (10:02-14:02) | `flat; close <= SMA168; equity 87000.00` (close ~69,300, SMA168 ~74,200) |
| STOP file | absent |
| `status` | testnet, USDT 86999.99999870 free, no BTC, no open orders, no buy signal |
| State folder | `/var/lib/live-trader/state` holds only `lock`; **no `state.json`** |

## Finding SC-M-1: S0's "one testnet trade is open" is not true

S0 sections 2 and 4 record, from the owner's Q1 answer, that one BTCUSDT testnet trade is
open. The server shows no BTC, no open orders and no state file: the bot has not bought on
testnet since it was flattened on 2026-11-03 (the only real orders were the 2026-11-08
`testnet-cycle`, which uses its own temporary folder). The close has been below SMA168 the
whole time.

Effect: S0 section 4 condition 5 applies, "switch flat". The v1-to-v2 migration will not be
exercised on a real file on this server; it is covered by the S2 unit tests only. With no
`state.json` the v2 code starts with a fresh file. S0 section 4 conditions 1-3 (manual copy,
compare OCO legs) do not apply. No repair needed; recorded so S0 is not relied on for this.

## Note

`START_EQUITY=86000` against an account value of 87000 (testnet, fake money). The 80% stop is
at 68800. Before `MODE=live`, `START_EQUITY` must be set to the real sub-account value
(README, live switch).
