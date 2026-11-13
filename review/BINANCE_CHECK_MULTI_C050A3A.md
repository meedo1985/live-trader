# Binance per-coin check for multi-coin trading (S0 section 5.3, MC1-F-10)

Author: Claude Opus 5.5 (`claude-opus-5-5`), 2026-11-13. Repository at c050a3a.
Source: output of `deploy/prelive_check.sh` (c050a3a), run by the owner as root on the server
37.27.146.192 on 2026-11-13 14:18:10 UTC, pasted into the session. Public GETs only; no key,
no order. The full output is in the owner's paste and on the server at
`/tmp/prelive_20261113T141810Z.txt` (lost on reboot); the values are copied below.

## Per-coin values (identical on api.binance.com and testnet.binance.vision)

| Symbol | status | oco | spot | quoteQtyMarket | tick | step = minQty | minNotional | applyMinToMarket | maxAlgo | maxLists | pctUp / pctDown | price live / testnet | one lot in USDT |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTCUSDT | TRADING | True | True | True | 0.01 | 0.00001 | 5 | True | 5 | 20 | 2 / 0.8 | 69330.01 / 69344.75 | 0.69 |
| ETHUSDT | TRADING | True | True | True | 0.01 | 0.0001 | 5 | True | 5 | 20 | 2 / 0.8 | 1965.48 / 1966.21 | 0.20 |
| SOLUSDT | TRADING | True | True | True | 0.01 | 0.001 | 5 | True | 5 | 20 | 2 / 0.8 | 81.43 / 81.45 | 0.08 |
| XRPUSDT | TRADING | True | True | True | 0.0001 | 0.1 | 5 | True | 5 | 20 | 2 / 0.8 | 1.0314 / 1.0317 | 0.10 |

`MARKET_LOT_SIZE` stepSize is `0.00000000` for all four on both hosts (no extra market step);
`trader.py` does not read `MARKET_LOT_SIZE` and floors market quantities to `LOT_SIZE`
stepSize, which is the stricter value. No change needed.

## Against the S0 5.3 criteria

- `status=TRADING`, `oco=True`, `spot=True`, `quoteQtyMarket=True` on both hosts: **all four pass**.
- `minNotional` at most 5: **all four are exactly 5** (pass; the $6.40 third trade fits,
  with the code's 1.05 notional margin it needs at least 5.25 at the stop price, about
  5.53 at entry, so a third trade with less than ~$27.65 free USDT will be refused by the
  pre-buy gate, as designed).
- One lot at most about $0.30: ETH, SOL, XRP pass. **BTC is $0.69** (step 0.00001 at
  ~69,300). Per S0 this is recorded, not a reason to drop: the pre-buy gate refuses a trade
  it cannot size, and BTC has traded on testnet with this step (testnet-cycle 2026-11-08).
- **Coin list stays `BTC,ETH,SOL,XRP`. None dropped.**

## Other recorded values

| Item | api.binance.com | testnet.binance.vision |
|---|---|---|
| REQUEST_WEIGHT | 6000 / 1 min | 6000 / 1 min |
| ORDERS | 100 / 10 s, 200000 / day | **50 / 10 s**, 160000 / day |
| RAW_REQUESTS | 300000 / 5 min | 300000 / 5 min |
| `exchangeInfo?symbols=["BTCUSDT","NOPEUSDT"]` | `{"code":-1121,"msg":"Invalid symbol."}`, no partial list | same |
| Symbols in all-symbol `ticker/price` | 3745 | 1373 |

The plan's step estimate (about 192 weight, at most a few orders per step) is far below
every limit on both hosts. The one-call-per-symbol `exchangeInfo` design (S0 5.2) is
confirmed: a single invalid symbol fails the whole multi-symbol call.

## Not checked

The 36-character client id limit (still unconfirmed from docs; proven per coin by
`testnet-cycle` in S6); fee tier and BNB-fee setting of the live account; whether a delisted
symbol is absent from the all-symbol price list.

## Result

MC1-F-10's Binance half is closed: this is the `BINANCE_CHECK_MULTI_<sha>.md` record S0
requires before S1 merges into main. The other half (testnet status and state paste) is in
`SERVER_CHECK_MULTI_C050A3A.md`.
