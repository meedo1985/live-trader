# Backtest of the rule family, 2026-11-15

Owner asked (2026-11-15) whether a faster rule (shorter average, small profit steps)
would trade more and earn. This is the check. **No change to `trader.py` was made;
owner decision 2026-11-15: keep the current rule (SMA168, +10% / -5%).**

## What was tested

- Data: public Binance spot 1h klines (no credentials), BTC/ETH/SOL/XRP USDT,
  17,520 closed candles each, opens 2024-11-15 07:00Z .. 2026-11-15 06:00Z
  (ms 1731654000000 .. 1794722400000). `fetch.py` pulls them; data not committed.
  SHA-256 of the CSVs used:
  - BTC fc561abb9b1686dfce153915be833724a7f9d397a3c36f4eeda1f70744d005e2
  - ETH 02ca8af111f2551e0ce32249d060570ad0c5b78235b7bfb46cc947989f93289c
  - SOL 434d55c0802ef8832317d216bff4edea9cada81d43113f763f7f021300c0d9e2
  - XRP 06085b851874036580b5f6e5078f4280c5c9bf16e4f180881d00822024f37966
- Rule: flat and close > SMA(N) -> buy at that close; exit by OCO at +TP or -SL.
  N in {168, 48, 24, 12, none}; (TP, SL) in {10/5, 3/1.5, 2/1, 1/0.5, 1/1}%.
- Costs: 0.1% fee each side, stop fills 0.05% below the stop.
- Split: first year / second year, entries only inside each half.

## Simplifications (bias direction)

- Each coin on its own slot; no MAX_OPEN_TRADES cap; return = one slot fully in.
- Same-hour TP and SL both touched -> counted as SL (pessimistic for tight levels).
- Entry at the signal close, not the next fill price (slightly optimistic).
- Open trade at the end is marked at the last close.

## Result (full table in `RESULTS.txt`)

Every variant lost money in both years (buy-and-hold year 2: BTC -33%, ETH -44%,
SOL -51%, XRP -58%). Small targets (1-3%) lost 60-100%: thousands of trades, each
paying ~0.2% fees plus hourly noise hitting tight stops. Shorter averages at 10/5
were not better than 168; their ranking flipped between years (noise). The current
rule lost about -37% (year 1) and -40% (year 2) per fully-invested slot.

Reproduce: `python -I fetch.py data && python -I sim.py data`
(a fresh fetch ends at the current hour, so numbers move unless the window is pinned).

## After review (Fable BT1, see `ADJUDICATION_BT1.md`)

- In account terms (real sizing 20% of free USDT, cap 3, 50% exposure, halt): 50 USDT ends about
  42.9 (year 1) and 39.7 (year 2). The table's -37/-40% is one slot fully invested.
- The current rule loses even with zero fees (win rate 25-32%, needs ~35%). This test supports
  "do not make it faster"; it does not show the current rule is good.
- Nothing tested beat staying in cash.
