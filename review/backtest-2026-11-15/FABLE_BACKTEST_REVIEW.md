# Independent adversarial review: live-trader backtest 2026-11-15

- **Reviewer model ID:** `claude-fable-5-2` (Fable 5.2), as reported by the session; read-only on the repo.
- **Commit reviewed:** `d8cba30` of `D:\PMP-programs-for-sharawi\live-trader`
  (`review/backtest-2026-11-15/{README.md,fetch.py,sim.py,RESULTS.txt}`, and `trader.py` for rule parity).
- **Data hashes verified:** YES. All four CSV SHA-256 values match the README
  (BTC fc561abb..., ETH 02ca8af1..., SOL 434d55c0..., XRP 06085b85...).
  Also checked: 17,520 rows each, 0 gaps in the hourly timestamps, 0 impossible OHLC rows, identical timestamps across coins.
- **Scratch work (not in repo):**
  `C:\Users\PMPCOR~1\AppData\Local\Temp\claude\7ef062a3dced3bca\23ae90da-e485-404b-a1fd-45b681de0f0d\scratchpad\fable_bt\alt.py`
  and its output
  `C:\Users\PMPCOR~1\AppData\Local\Temp\claude\7ef062a3dced3bca\23ae90da-e485-404b-a1fd-45b681de0f0d\scratchpad\fable_bt\alt_out.txt`.
  Run: `python -I alt.py <data dir>`.

## Verdict on the backtest: ACCEPT WITH NOTES

I re-implemented the simulator independently (prefix-sum SMA, separate exit code) and reproduced the
current rule's eight per-coin numbers exactly (Y1 -38/-37/-68/-7, Y2 -27/-25/-47/-61). No bug or
bias found that changes the two conclusions the README draws: (a) smaller targets / shorter averages
are worse, not better; (b) the current rule lost in both years. The notes below change how the
numbers should be read, not their direction.

## Findings

| ID | Severity | Finding |
|---|---|---|
| BT1-F-1 | Info (pass) | **SMA indexing and look-ahead are correct.** `sim.py` SMA at bar i = mean of closes i-167..i including the just-closed bar, the same as `trader.py signal()` (lines 388-399). Entry at that close; exits are tested only from the next bar. No look-ahead. Fees `(1-0.001)^2` per round trip and 0.05% stop slip applied correctly. Independent re-implementation matches to the percent. |
| BT1-F-2 | Medium (presentation) | **"-37% / -40%" is not the owner's account.** It is one coin slot 100% invested and compounded. The bot spends 20% of *free* USDT, max 3 trades, max 50% exposure, and stops new trades at 80% of start equity (`FRACTION`, `MAX_EXPOSURE`, `HALT_AT`). Simulating that sizing on a 50 USDT account: Y1 50 -> about 42-43 USDT; Y2 50 -> about 40 USDT with the 80% halt triggered. So the real expectation from this sample is roughly **-15% to -20% of the account per year and the bot halting itself**, not -40%. The README does not model or mention the halt. (Y1 here starts 1,000 h later than the repo window, see BT1-F-6.) |
| BT1-F-3 | Medium (robust after check) | **Same-bar TP+SL = SL is a large bias for the tight variants, but does not rescue them.** With zero fees, the 1%/0.5% rule goes from +3/-44/-58/-73% (SL-first) to +37/+62/+261/+939% (TP-first) in Y1: hourly bars cannot say what a 1% rule really does. With real fees, both bounds lose: 1%/0.5% is -88..-99% even TP-first; 2%/1% -58..-92%; 3%/1.5% -45..-84%. So "small steps lose heavily" holds under the most optimistic reading. 10%/5% is unaffected (identical both ways). The README should state the bound, not only the direction. |
| BT1-F-4 | Medium (interpretation) | **The current rule's loss is the rule, not the fees.** With fees and slip set to zero the current rule still loses: Y1 -34/-28/-60/+17, Y2 -23/-18/-40/-56. Win rate was 25-32%; a +10%/-5% rule with 0.2% costs needs about 35% just to break even. The backtest supports "do not shorten it"; it does **not** support "the current rule is fine". "Owner keeps current rule" means keeping the least-bad of 25 losing variants. |
| BT1-F-5 | Low | **Stop fill is optimistic on gaps.** Exit is always `stop*(1-0.0005)` even if the bar opens below the stop. 24/7 hourly data has small gaps, so the effect is minor; not quantified. |
| BT1-F-6 | Low | **Year 1 is start-date sensitive.** The repo window starts at bar 200 and includes the Nov-Dec 2024 XRP rally (buy-and-hold XRP +47%); starting 1,000 h later buy-and-hold XRP is -7% and the rule on XRP is -34% instead of -7%. Each "year" is a single sample; the best-looking cell in the table (XRP Y1) is mostly that one rally. |
| BT1-F-7 | Low | **Drawdown and trade count are understated.** `dd` is updated only when a trade closes (no mark-to-market inside a trade); the final open trade is in the return but not in the trade count; `wins` is computed and never printed. |
| BT1-F-8 | Low | **Lot-size dust and coin-denominated fee are not modelled.** On a ~10 USDT BTC trade one lot step is, I believe, 0.00001 BTC (about 0.64 USDT at 64k, ~6% of the trade; step sizes are from memory, not checked against exchangeInfo). The buy fee is taken in the coin, so the sellable quantity floors one step down and that remainder sits outside the OCO. It is not lost, but it is unprotected exposure the backtest ignores. Smaller for ETH/SOL/XRP. |
| BT1-F-9 | Low | **Reproducibility.** `fetch.py` does not pin the window (README admits it) and has no gap check; data is not committed, only hashed. With the hashed files the result reproduces exactly. |
| BT1-F-10 | Info | **No multiple-testing problem for a negative result.** 25 variants x 2 years all negative needs no correction. The README's remark that the ranking between SMA lengths flips between years (noise) is correct; nothing should be chosen from that ranking. |
| BT1-F-11 | Info | Entry at the signal close vs. a market buy seconds later at the ask: negligible for these pairs at this size; README already notes it. A position open at the year boundary is dropped from year 2 (acceptable). |

Nothing deliberately left unexamined inside `sim.py`; not examined: `trader.py` order logic beyond rule parity (out of scope).

## Alternatives: declared before running

Declared in the header of `alt.py` before the first run. Common assumptions: 0.1% fee per side, 0.05%
slip on market/stop sells, entry at the signal close, stop tested before take in a bar.
Windows: Y1 = bars 1200..8759 (about 10.4 months; 1200 h warm-up for A3), Y2 = bars 8760..17519.

- **B0** current rule (SMA168h, +10% / -5%), for comparison on the same windows.
- **A1** SMA168h in, sell when hourly close < SMA168h, keep -5% stop, no take-profit.
- **A2** daily signal: at 00:00Z buy if daily close > 30-day SMA, sell when below, -10% stop, no take-profit.
- **A3** current rule, but only while BTC is above its own 1200-hour (50-day) average ("market regime gate").
- **A4** SMA168h in, no take-profit, 5% trailing stop under the highest high since entry.
- **A5** SMA168h in, volatility-scaled exits: stop 2x and take 4x the recent daily volatility.
- **A6** DCA reference: equal weekly buys, never sell (not a "small risk" option; shown for scale).
- Reference: **cash** = 50.0 USDT, 0 trades.

### Results (both years)

"Slot avg" = the repo's metric (one coin fully invested, average of 4 coins). "Account" = 50 USDT
start with the bot's real sizing (20% of free USDT, max 3 trades, max 50% exposure, 80% halt).

| Variant | Y1 per coin BTC/ETH/SOL/XRP | Y1 slot avg | Y1 account (trades) | Y2 per coin | Y2 slot avg | Y2 account (trades) |
|---|---|---|---|---|---|---|
| Buy and hold | -2 / -12 / -34 / -7 | -14% | - | -33 / -44 / -51 / -58 | -47% | - |
| Cash | 0 | 0% | 50.0 (0) | 0 | 0% | 50.0 (0) |
| B0 current | -30 / -41 / -52 / -34 | -39% | 42.9 (166) | -27 / -25 / -47 / -61 | -40% | 39.7 (68), HALTED |
| A1 SMA in/out | -40 / -44 / -40 / -26 | -37% | 39.6 (148), HALTED | -45 / -54 / -53 / -48 | -50% | 39.9 (176), HALTED |
| A2 daily 30d | -20 / +71 / +2 / -36 | +5% | 49.7 (45) | -6 / -4 / +1 / -6 | -4% | 50.1 (48) |
| A3 BTC 50d gate | -12 / +2 / -12 / -28 | -13% | 49.4 (107) | +4 / -1 / -21 / -31 | -12% | 48.2 (67) |
| A4 5% trailing | -31 / -46 / -39 / -23 | -35% | 40.4 (259) | -20 / -27 / -44 / -51 | -35% | 41.4 (184) |
| A5 vol-scaled | -30 / -28 / -50 / -46 | -38% | 44.3 (93) | -6 / -23 / -26 / -34 | -22% | 45.9 (73) |
| A6 DCA weekly BTC | | -6% on money put in | | | -14% | |
| A6 DCA weekly 4 coins | | -4% | | | -22% | |

Disclosures:
- The account simulator was changed once after the first run: it first allowed one buy per hour (as
  the bot does), which starved the once-a-day A2 signal; it now allows several. First-run account
  numbers were B0 41.5 / 39.9, A2 49.7 / 48.7, A3 49.5 / 47.6. Slot numbers did not change.
- After seeing the results I ran four neighbours of A2 and A3 **as a fragility check only, not as
  candidates** (total configurations looked at: 6 + 4):
  - A2 with 20-day SMA: account 40.4 / 47.1. With 50-day SMA: 51.9 / 52.5.
  - A3 with 720 h gate: 50.8 / 47.9. With 1000 h gate: 50.1 / 49.2.

### How to read this

- **No variant made money on the account in any meaningful sense.** The best ones ended within about
  +/-2 USDT of the 50 they started with. Cash ended at exactly 50 with zero effort and zero risk.
- **What helped was only "trade less when the whole market is falling"** (A2, A3 were in the market
  about 40-50% of the time vs 60-85% for the current rule). That is loss avoidance, not an edge.
- **A2 is fragile:** a 20-day average lost about 10 USDT in year 1 while 30-day lost 0.3 and 50-day
  gained 1.9; ETH +71% in year 1 is one single trend. Do not trust it.
- **A3 is more stable** across its neighbours (47.9 to 50.8 in all six cells): about flat, slightly negative.
- **Changing the exit style did nothing useful** (A1, A4 as bad or worse than now; A5 somewhat less bad).
  The entry (buy whenever above the 7-day average) is the weak part, not the exit.
- **Selection bias:** I picked A2/A3 as "best" from six tries on the same two years. The best of six
  always looks better than it is. Expect any of them to do worse live than in this table.
- **Thin evidence:** two years, both falling for most coins (year 2: -33% to -58%), four highly
  correlated coins. This says a lot about falling markets and almost nothing about a rising one. In a
  rising market the current rule could well make money, and the gate would cost some of it.

## Answer to the owner's question ("is there another way?")

1. **More frequent small gains: no, not with this kind of rule.** Every trade costs about 0.2% in
   fees. A 1% target with a 0.5% stop loses 88-99% of a slot per year even under the most favourable
   assumption. This is arithmetic, not bad luck. The idea should be dropped for good.
2. **Fewer, slower trades are the only direction that was not clearly worse.** Daily or regime-gated
   signals traded 45-110 times a year instead of 70-170 and ended about flat instead of -15 to -20%.
3. **Nothing tested beat simply holding USDT.** Over these two years the honest ranking is:
   cash, then the gated/daily variants (about flat), then the current rule (-15 to -20% a year and a
   self-halt), then everything faster (far worse).
4. **Tiny-account limits matter.** After the first trade the third slot is about 6.4 USDT, close to
   the 5 USDT minimum; after modest losses the bot cannot place a third protected trade at all.
   Fewer coins or one position at a time fits a 50 USDT account better than four coins.

## Plain-English recommendation

**Do not go live with the current rule as it stands, and do not make it faster.**

- Right now the bot is in cash because all four coins are below their 7-day average. In this market
  that is the correct place to be. Leave it there.
- The current rule, on the last two years, would have turned 50 USDT into about 40-43 USDT each year
  and then stopped itself at the 80% safety limit. The safety limit works: the most you would expect
  to lose is roughly 10 USDT plus whatever is in open trades. But there is no evidence the rule earns.
- **The one change worth testnet-testing:** keep everything as it is and add a single extra condition,
  "buy only when BTC is above its own 50-day (1200-hour) average". Same orders, same +10% / -5%.
  In this test it cut the loss from about 8-10 USDT a year to about 1-2 USDT a year, mainly by
  staying out during the long falls. Expect it to **lose less, not to win**. It was picked after
  seeing results, so treat even that as optimistic. It needs its own design, review and a full
  testnet run before any live use, like every other change.
- **If the goal is to make money rather than to learn:** the cheapest and best-performing choice over
  these two years was not trading at all. If you go live anyway, treat the 50 USDT as the price of
  learning how the bot behaves, keep the 80% halt, and do not add money because of a good week.
- A fair test of the rule needs a rising market in the sample. Before any live decision, a longer
  backtest (4-6 years, including 2020-2021 and 2023-2024) of only two pre-declared rules, the current
  one and the gated one, would be far more informative than any more variants on these two years.

Not done / limits: no data older than two years; no statistical significance tests (pointless with
two overlapping-regime years); exchange step sizes not verified against Binance; stop-gap effect
(BT1-F-5) not quantified; `trader.py` reviewed only for rule parity.
