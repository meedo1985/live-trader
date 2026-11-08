# Binance API check of ae05593 (final pre-live check, 2026-11-08)

Reviewer: Claude Opus 5.5 (claude-opus-5-5), general-purpose subagent following
binance-quant-review. Read-only, public unsigned GETs only.
Sources fetched 2026-11-08: developers.binance.com/docs/binance-spot-api-docs
(trading-endpoints, general-api-information, errors, filters, enums [modified
2026-10-30], market-data, account, CHANGELOG [latest 2026-10-30]); live exchangeInfo,
avgPrice, referencePrice BTCUSDT on api.binance.com and testnet.binance.vision at
server time 1794135440672 (2026-11-08 10:57 UTC).

Live vs testnet filters identical except MARKET_LOT_SIZE maxQty (138.5 vs 134.0):
tick 0.01; LOT_SIZE step/min 0.00001; PERCENT_PRICE_BY_SIDE ask up 2 / down 0.8;
NOTIONAL min 5 applyMinToMarket; ocoAllowed; default STP EXPIRE_MAKER.
A ~$10 trade at 75,904 is valid on live (qty 0.00013, stop leg 9.37 USDT). Smallest
spend passing the gate ~$6.08 (needs ~30.4 USDT free); the 80% halt at 40 fires first.
OCO is sized from actual free balance after the fill (fee in BTC or BNB handled).

## Findings

- **LT6-BN-1 NON-BLOCKING** trader.py:111-115. -1006/-1007 mean execution status
  unknown; if carried by a 4xx they count as definite rejection (buy intent dropped;
  OCO -> block + sell attempt). Fix: treat those codes as Ambiguous.
- **LT6-BN-2 NON-BLOCKING (deploy condition)** trader.py:93-94. ms timestamp,
  recvWindow 5000 correct, no server-time sync; clock off -> every signed call -1021.
  Fix: confirm NTP synced (`timedatectl`).
- **LT6-BN-3 NON-BLOCKING** trader.py:511-514. Any non-5xx OCO error (429, 403 WAF,
  -1021) -> block + emergency market sell. Fail-safe; optional: treat 429/418/403 as
  Ambiguous, or document.
- **LT6-BN-4 NON-BLOCKING** trader.py:457. Free BTC read right after the fill; if the
  balance lags, held ~0 -> block + sell + "dust" alert, up to 1 h unprotected.
  Fix: retry the balance read once / size from executedQty minus BTC commission.
- **LT6-BN-5 NON-BLOCKING** trader.py:131-133, 434, 495. Since CHANGELOG 2026-05-06
  price filters use the reference price when one exists; code checks avgPrice.
  Negligible at +10%/-5% vs 2x/0.8x bounds.
- **LT6-BN-6 NON-BLOCKING** trader.py:435-436. "could not be protected" (e.g. free USDT
  below ~$30) is only printed, no alert.
- **LT6-BN-7 QUESTION** trader.py:551-558. A triggered STOP_LOSS or market sell can end
  EXPIRED partly filled (INSUFFICIENT_LIQUIDITY, price range rule); leftover is noticed
  at the next hourly step. Acceptable?

Checked and correct: OCO params (aboveType LIMIT_MAKER/abovePrice, belowType
STOP_LOSS/belowStopPrice, no TimeInForce, client ids valid), market BUY quoteOrderQty /
SELL quantity, tick rounding direction, final statuses, -2013 handling, cancel of one
leg cancels the list, omitZeroBalances, orderListId -1, signed body params, signature
over percent-encoded string (CHANGELOG 2025-12-17), kline closeTime index 6, STP,
order-list limits.

Not verified: HTTP status carrying -1006/-1007; whether filters use stopPrice for an
untriggered STOP_LOSS; balance update latency; live fee tier/BNB setting; server clock.

Verdict: **PASS WITH CONDITIONS** (NTP sync; strongly advised BN-1 and BN-4).

Adjudication: see ADJUDICATION_AE05593.md.
