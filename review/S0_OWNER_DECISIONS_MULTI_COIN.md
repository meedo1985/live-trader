# S0 record: owner decisions and Binance docs check for multi-coin trading

Author: Claude Fable 5.2 (`claude-fable-5-2`), 2026-11-11. Repository at a55a770.
Slice S0 of `review/FABLE_PLAN_MULTI_COIN_EF3C839.md`: records only. No code, test,
README or deploy file was changed. No test was run. Nothing was sent to Binance.

---

## 1. For the owner (plain language)

You answered the plan's ten questions and said: "everything not answered, Fable decides".
This file writes down your answers, my decisions for the open points, and what is still
missing before code may be merged.

**What is now fixed:**

- **Coins: BTC, ETH, SOL, XRP, in this order.** Four coins, not five. BNB is left out.
  At most 3 trades open at once. A fifth coin would add nothing while only 3 trades fit.
- **Trade size stays 20% of free USDT** (about $10, $8, $6.40 with $50).
- **One new buy per hour at most**, the first coin on the list that has a signal.
- **You accepted that three stops can hit together** (about $1.20 to $1.50 lost at once,
  more in a fast drop). This is still a rule that is not shown to make money.
- **The 80% stop counts the whole account**: USDT plus all four coins.
- **Small leftovers** (each under about $5, too small to sell) can sit in up to four
  coins at once. I accepted this for you. Say so if you do not want it.
- **Adding money changes no limit.** The limits stay "3 open, 50% in coins". Trades get
  bigger in proportion, and so do losses. Section 3 (Q9) gives the steps. Do not add
  money before the first live stage is checked in writing.
- **The testnet trade that is open now does not have to be closed first.** It is fake
  money, and it is the best real test of the state file change. Section 4 gives the
  exact conditions. The later live start is always flat with a fresh state file.

**What you must still do:** see section 6. The most important one: run the command in
section 5.3 on the server and paste the output. The coin list is final only after that.

---

## 2. Facts from the owner (Q1)

- Mode: **testnet**. No real money is in use. The bot has never run with `MODE=live`.
- **One trade is open now** on testnet (BTCUSDT; no other coin can exist at this commit).
- Not recorded yet: entry price, OCO ids, the content of the state file. Section 6 asks
  for them.

## 3. Decisions

"Owner" = the owner answered. "Fable" = decided by me under the owner's delegation.

| Q | Owner answer | Final decision | By | Reason |
|---|---|---|---|---|
| 1 | Still testnet. A trade is open now. | Recorded as fact. Effect on the switch: section 4. | Owner | |
| 2 | Yes. | Watch list of up to 5, at most 3 open. `MAX_OPEN_CEILING = 3` stays a code constant. | Owner | |
| 3 | "The best you can see": delegated. | `COINS=BTC,ETH,SOL,XRP`. No BNB. No fifth coin. A coin that fails the check in 5.3 on either host is dropped, not replaced. Any other coin needs a new record. | Fable | Largest and most liquid USDT pairs: small spreads, lowest delisting risk, smallest stop slippage. BNB is left out because BNB in the account is treated as a trade (fee-discount holdings would get exits). A fifth coin gives no extra trade (cap 3) and one more thing that can fail. No meme or very cheap coins. This is a choice for safe mechanics, not a forecast: no coin is expected to do better. |
| 4 | Keep 20% of free USDT. | `FRACTION` unchanged. No fixed-$10 option. | Owner | |
| 5 | Yes, accepted. | Recorded: three stops together cost about $1.20 to $1.50 at $50, more if a market stop fills below -5%. README text in S7. | Owner | |
| 6 | Yes, list order. | First flat coin in `COINS` order with a signal. No ranking. | Owner | |
| 7 | No answer. | Yes: at most one new buy per step (one step per hour). | Fable | Shortest step, entries spread over time, and after each buy the next step re-reads everything before the next one. Reaching 3 trades takes at least 3 hours; that is intended. |
| 8 | No answer. | Accepted for the owner, with conditions: leftovers are counted in the account value, listed in the 06/12/18 summary ("small leftovers"), and join that coin's next exits, as today. | Fable | It cannot be avoided: Binance refuses to sell amounts under its minimum. Normal leftovers are fee and rounding remainders (cents). Worst case is under about $5 per coin, so under about $20 over four coins; that would need four rare events. This replaces "at most one amount under 5 USDT" (LT5-S-2). The plan asked for a written re-acceptance: the owner's delegation is recorded as that; the owner may still object (section 6). |
| 9 | Yes, will add money. Amount not given. | (a) Caps do not move with money: 3 open, 50% exposure, until a new review. (b) No money is added before live stage 1 (`BTC,ETH`, cap 2, 1 to 2 weeks) has its written check. (c) Procedure for each deposit: `touch /var/lib/live-trader/STOP`; deposit USDT only; set `START_EQUITY` to the new whole-account value shown by `status`; run `status`; delete `STOP`; add one line to a review record (date, amount, new `START_EQUITY`). (d) More than $200 in total needs a short written check first. | Fable | Trade size is 20% of free USDT, so trades and losses grow in proportion (three stops stay about 3% of the account). Without (c) the 80% stop becomes weaker: with `START_EQUITY=50` and $100 in the account the bot would stop only at $40, a 60% loss. With more than $50 a fourth trade would fit; the fixed ceiling of 3 is what prevents it. $200 is where the plan says a different sizing rule would be discussed. Testnet needs none of this (fake money). |
| 10 | "You decide". | Keep: no new trades if USDT + all managed coins (at last price, leftovers included) is below 80% of `START_EQUITY`. Global `block`, cleared only by lowering `START_EQUITY` and `resume`, as today. Protection is never stopped by it. | Fable | The whole account is the only number that cannot hide a loss in one coin. A per-coin stop would be a new rule. 80% is the reviewed value; with three stops costing about 3% it still leaves room for about six such events. |

Further points decided under the delegation (not numbered in the plan):

| Point | Decision | Reason |
|---|---|---|
| Live stage 1 | `COINS=BTC,ETH`, `MAX_OPEN_TRADES=2`, as in the plan. The four-coin list is for testnet and live stage 2. | Smallest first real-money step. |
| `MAX_OPEN_TRADES` default | 1. Unset `COINS` means `BTC`. | An env file without the new lines behaves like today (rollback switch). |
| Coin removed from the list while held | Exit-only: still protected, never bought. | Plan 2.1; no orphan positions. |
| Client order ids | Keep the plan's 36-character limit and character set as a design limit, although the docs do not state them (5.1). With the chosen coins the longest id is 29 characters. | 28 characters are already proven on testnet (`lt-sell-<20 hex>`, `lt-sell-flatten-<12 hex>`); a limit that is too strict costs nothing. |

## 4. The open testnet trade and the state switch (v1 to v2)

The plan said: "switch when flat with no pending orders, so the migration is a safety
net". That stays the rule wherever real money is involved. For this testnet account I
decide differently.

**Decision: do not wait for the testnet trade to close, and do not sell it by hand.
Switch to the v2 code with the trade open, under the conditions below.**

Reasons:
- The trade closes only at +10% or -5%. That can take weeks and would block the work.
- It is fake money. A wrong migration costs nothing.
- It is the only chance to test the migration on a real v1 file with a real entry price
  and a real legacy OCO (`lt-tp-<hex>` / `lt-sl-<hex>` without a coin name). Unit tests
  with the fake exchange cannot prove that Binance's own answers are read correctly.
- Selling it by hand would break the sub-account rule ("place no orders yourself").

Conditions (the switch happens when S2 is deployed; S1 does not touch the state file
and may be deployed with the trade open):
1. Before the switch: stop the timer. Copy the state file by hand
   (`cp -p /var/lib/live-trader/state/state.json /var/lib/live-trader/state/state.manual-v1.json`
   as the `trader` user). Save the `status` output.
2. `pending` in the state file must be empty and there must be no `block`. If not: wait,
   or resolve it with the old code first (`clear ID` / `resume`). An uncertain order is
   never carried through the switch on purpose.
3. After the first step on the new code, all of these must hold, and are written into a
   server check record:
   - the same two OCO legs (same `clientOrderId`s, same quantity) are still open: the
     bot did not cancel and replace them;
   - the state file has `"v": 2` and `pos.BTCUSDT.entry` equals the old `entry`;
   - `state.v1.json` exists and equals the manual copy;
   - the step printed "protected" (or the trade closed normally) and no alert came.
4. If any point fails: stop the timer, restore the manual copy, check out the old
   commit, record it as a finding. The S2 slice is then not accepted.
5. If the trade closes by itself before S2 is deployed: switch flat. The migration is
   then covered by the S2 unit tests only; record that.

**Live:** the live account never migrates. The README already says to move the testnet
state aside when switching to `MODE=live`, so live starts flat with a fresh v2 file.
If a later version ever changes the state format while real money is in a trade, the
plan's rule applies without exception: switch only when flat with no pending orders.

## 5. Binance docs check

### 5.1 Sources

`api.binance.com`, `testnet.binance.vision` and `developers.binance.com` cannot be
reached from this session (network policy). The official docs repository could be read:
`https://raw.githubusercontent.com/binance/binance-spot-api-docs/master/`, fetched
2026-11-11: `rest-api.md`, `testnet/rest-api.md`, `CHANGELOG.md` (last updated
2026-10-30, the same state as in `BINANCE_CHECK_AE05593.md`), `filters.md`, `errors.md`,
`enums.md`. `developers.binance.com` is generated from this repository. Line numbers
below are those of the fetched files.

No live or testnet value was read. Everything in 5.3 is still open.

### 5.2 Results for the plan's [confirm] items

| Item (plan section) | Result | Evidence |
|---|---|---|
| Endpoints used by `trader.py` (lines 144-197): `klines`, `exchangeInfo`, `ticker/price`, `avgPrice`, `order` (POST/GET/DELETE), `account`, `openOrders`, `orderList/oco` | **Confirmed**: all current, none marked deprecated. | `rest-api.md` |
| OCO endpoint `POST /api/v3/orderList/oco` (`trader.py:191`) | **Confirmed current.** Weight 1, unfilled order count 2. Parameters `listClientOrderId`, `aboveType`, `abovePrice`, `aboveClientOrderId`, `belowType`, `belowStopPrice`, `belowClientOrderId` exist as used. The deprecated one is the old `POST /api/v3/order/oco` ("New OCO - Deprecated"), which the bot does not use. Same endpoint in the testnet docs. | `rest-api.md` 3189-3345; `testnet/rest-api.md` 3305 |
| Client id limit `^[a-zA-Z0-9-_]{1,36}$` (2.3) | **Could not confirm.** The docs give no length and no character set for `newClientOrderId`, `listClientOrderId`, `aboveClientOrderId` or `belowClientOrderId`; they only say "unique id among open orders". Error `-1100` says the server names the "legal range" in its message. The only "36" in the docs is for WebSocket request `id`, a different field. | `rest-api.md` 2336, 3331-3336; `errors.md` 96-99; `CHANGELOG.md` 1894 |
| | Consequence: keep 36 and `[A-Za-z0-9_-]` as a self-imposed limit. Chosen coins need at most 29 characters (`lt-buy-cycle-XRP-<12 hex>`); 28 is proven on testnet. `testnet-cycle` per coin (S6 gate) proves the new ids. A 10-character base (up to 36) stays unproven and is not allowed by the coin list. | `TESTNET_CYCLE_D141EE5.md` |
| `exchangeInfo` weight, one symbol (2.7: 20) | **Confirmed**: 20, whatever the parameters. | `rest-api.md` 884-889; testnet 834 |
| `exchangeInfo` weight, several symbols | **Confirmed**: also 20 for the whole call (no per-symbol weight). | same |
| `exchangeInfo` with a `symbols` list fails completely on one invalid symbol (2.2) | **Confirmed in substance.** "If the value provided to `symbol` or `symbols` do not exist, the endpoint will throw an error saying the symbol is invalid." Partial results are not described. The plan's one call per symbol stays correct; it costs 4 x 20 = 80 instead of 20. A read-only proof is in 5.3. | `rest-api.md` 904; testnet 853 |
| `ticker/price` without symbol (2.2: "about 4") | **Confirmed**: weight 4 without `symbol` (2 with one symbol, 4 with `symbols`); "prices for all symbols will be returned in an array". | `rest-api.md` 1755-1771; testnet 1729-1760 |
| A delisted or halted symbol is "simply absent" from that array (2.2) | **Could not confirm.** The docs do not say which symbols the array contains. Design consequence for S4: treat "absent" and "present but `status` not `TRADING`" the same way (unavailable); never rely on absence alone. | |
| New: `ticker/price` has a `symbolStatus` parameter | **Changed (addition), not needed.** With one symbol a mismatch gives error `-1220`; with all symbols non-matching ones are left out. The bot keeps calling without it. | `rest-api.md` 1772 |
| `openOrders` without symbol (2.2: "about 80") | **Confirmed**: 6 for one symbol, 80 without symbol; "Careful when accessing this with no symbol". | `rest-api.md` 4411-4428; testnet 4340 |
| `klines` weight (2.7: 2) | **Confirmed**: 2. | `rest-api.md` 1275-1281; testnet 1192 |
| `avgPrice` weight | **Confirmed**: 2. | `rest-api.md` 1403-1408; testnet 1315 |
| Other weights used in the estimate | `account` 20, `GET order` 4, `POST order` 1, `DELETE order` 1: **confirmed**. | `rest-api.md` 2137-2146, 2395-2400, 4278-4283, 4341-4346 |
| 6000 weight per minute (2.7) | **Confirmed as the documented example** (`REQUEST_WEIGHT`, 1 minute, 6000). The binding value is the `rateLimits` array of the live `exchangeInfo`; the command in 5.3 prints it. Not in the testnet docs: testnet may differ. | `rest-api.md` 922-929, 210-211 |
| Step weight estimate (2.7: "under 300") | **Confirmed by arithmetic** for 4 coins: 4x20 (exchangeInfo) + 80 (openOrders) + 20 (account) + 4 (prices) + 4x2 (klines) = 192, plus per trade about 2 (avgPrice) + 6 (re-read) + 4 per settled order. Well under 300; no throttling needed. | |
| `exchangeInfo` fields `status`, `ocoAllowed`, `isSpotTradingAllowed`, `quoteOrderQtyMarketAllowed` (2.2) | **Confirmed** to exist in the response. | `rest-api.md` 956-982 |
| Limits on several OCOs | **Confirmed** as per symbol: `MAX_NUM_ALGO_ORDERS` and `MAX_NUM_ORDER_LISTS` count per symbol, so one OCO per coin on four coins does not add up. Values: 5.3. | `filters.md` 269-281, 368-380 |
| Changelog since the last check (2026-11-08) | **No change**: latest entry is still 2026-10-30 (SBE schema reminder; not used by the bot). | `CHANGELOG.md` 1-20 |

Not checked (outside S0): fee tier and BNB-fee setting of the live account; balance
update latency; the open points listed in `BINANCE_CHECK_AE05593.md`.

### 5.3 Per-coin values: must be recorded before S1 merges

Not known for ETH, SOL and XRP on either host, and not known for testnet at all:
`status`, `ocoAllowed`, `quoteOrderQtyMarketAllowed`, `tickSize`, `stepSize`, `minQty`,
`minNotional`, `applyMinToMarket`, the order-count filters, and whether the symbol
exists on testnet. BTCUSDT was recorded on 2026-11-08 and is re-read here.
`trader.py status` does not show these. The commands below are public GETs: no key, no
order, nothing changes on Binance. They write two small files in `/tmp` on the server.

Run on the server (any user), and paste the whole output:

```
cat > /tmp/lt_filters.py <<'EOF'
import json,sys
h,s=sys.argv[1:3]
d=json.load(sys.stdin)
if "symbols" not in d:
    print(h,s,"ERROR",d); sys.exit()
y=d["symbols"][0]; f={x["filterType"]:x for x in y["filters"]}
g=lambda t,k:f.get(t,{}).get(k)
print(h,s,"status="+y["status"],"oco=%s spot=%s quoteQtyMarket=%s"%(y.get("ocoAllowed"),y.get("isSpotTradingAllowed"),y.get("quoteOrderQtyMarketAllowed")),"tick="+str(g("PRICE_FILTER","tickSize")),"step="+str(g("LOT_SIZE","stepSize")),"minQty="+str(g("LOT_SIZE","minQty")),"marketStep="+str(g("MARKET_LOT_SIZE","stepSize")),"minNotional="+str(g("NOTIONAL","minNotional") or g("MIN_NOTIONAL","minNotional")),"applyMinToMarket="+str(g("NOTIONAL","applyMinToMarket")),"maxAlgo="+str(g("MAX_NUM_ALGO_ORDERS","maxNumAlgoOrders")),"maxLists="+str(g("MAX_NUM_ORDER_LISTS","maxNumOrderLists")),"pctUp="+str(g("PERCENT_PRICE_BY_SIDE","askMultiplierUp")),"pctDown="+str(g("PERCENT_PRICE_BY_SIDE","askMultiplierDown")))
EOF
date -u
for h in https://api.binance.com https://testnet.binance.vision; do
  for s in BTCUSDT ETHUSDT SOLUSDT XRPUSDT; do
    curl -sS "$h/api/v3/exchangeInfo?symbol=$s" | python3 /tmp/lt_filters.py "$h" "$s"
    curl -sS "$h/api/v3/ticker/price?symbol=$s"; echo
  done
  curl -sS "$h/api/v3/exchangeInfo?symbol=BTCUSDT" | python3 -c 'import json,sys; print(json.load(sys.stdin)["rateLimits"])'
  curl -sS -g "$h/api/v3/exchangeInfo?symbols=[%22BTCUSDT%22,%22NOPEUSDT%22]"; echo
  curl -sS "$h/api/v3/ticker/price" | python3 -c 'import json,sys; print("all-symbol prices:", len(json.load(sys.stdin)))'
done
```

What the output must show for each coin on **both** hosts, or the coin is dropped:
- `status=TRADING`, `oco=True`, `spot=True`, `quoteQtyMarket=True`;
- `minNotional` at most 5 (a higher value makes the $6.40 third trade impossible);
- one lot (`step` x price) is small against a $6 trade: at most about $0.30. A larger
  lot is not unsafe (the pre-buy gate refuses), but that coin would rarely be the third
  trade; it is recorded, not dropped.

Also recorded from the output: the real `REQUEST_WEIGHT` limit per host; that the
`symbols` call with `NOPEUSDT` returns an error and no partial list (expected: code
`-1121`); the number of symbols in the all-symbol price call.

The result goes into a new record (`review/BINANCE_CHECK_MULTI_<sha>.md`). S1 is not
merged before that record exists. S1 itself changes no behaviour, but its
`format(x, "f")` repair and its tests should use the real step sizes.

## 6. What the owner must still do

1. **Run the command in 5.3 on the server and paste the output.** Blocks S1.
2. **Paste the current testnet trade**: `trader.py status` as the `trader` user, and
   the content of `/var/lib/live-trader/state/state.json` (it holds no secrets).
   Needed for section 4, condition 3.
3. **Say "no" if you do not accept** any decision marked "Fable" in section 3,
   especially Q8 (small leftovers in up to four coins) and Q3 (the coin list, no BNB).
   No answer means accepted.
4. **Before any money is added later:** name the amount first; follow Q9. Not before
   live stage 1 is checked.
5. **Keep the rules that do not change:** the sub-account holds only the bot's USDT and
   none of the four coins; place no orders there yourself; the testnet trade stays
   untouched.

Open and not decided here: nothing from the plan's ten questions. Not confirmed from
documents: the 36-character id limit and the content of the all-symbol price list
(5.2); both have a conservative design consequence written next to them.

## 7. Next step

S1 (thread the symbol through, no behaviour change) may be written now. It may be
merged only after the record from 5.3 exists.
