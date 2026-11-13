#!/bin/sh
# Read-only pre-live check. Run as root on the server: sh prelive_check.sh
# Sends no order, changes nothing on Binance or the server, prints no secret.
# Covers S0 section 5.3 (per-coin Binance values) and section 6 item 2 (status + state),
# plus clock, timer, env, permissions and recent errors. Output also saved under /tmp.
OUT=/tmp/prelive_$(date -u +%Y%m%dT%H%M%SZ).txt
ENV=/etc/live-trader/env
STATE=/var/lib/live-trader/state/state.json
PY=/tmp/lt_filters.py

cat > "$PY" <<'EOF'
import json, sys
h, s = sys.argv[1:3]
try:
    d = json.load(sys.stdin)
except Exception as e:
    print(h, s, "ERROR not JSON:", e); sys.exit()
if "symbols" not in d:
    print(h, s, "ERROR", d); sys.exit()
y = d["symbols"][0]
f = {x["filterType"]: x for x in y["filters"]}
g = lambda t, k: f.get(t, {}).get(k)
print(h, s, "status=" + y["status"],
      "oco=%s spot=%s quoteQtyMarket=%s" % (y.get("ocoAllowed"), y.get("isSpotTradingAllowed"),
                                          y.get("quoteOrderQtyMarketAllowed")),
      "tick=%s" % g("PRICE_FILTER", "tickSize"), "step=%s" % g("LOT_SIZE", "stepSize"),
      "minQty=%s" % g("LOT_SIZE", "minQty"), "marketStep=%s" % g("MARKET_LOT_SIZE", "stepSize"),
      "minNotional=%s" % (g("NOTIONAL", "minNotional") or g("MIN_NOTIONAL", "minNotional")),
      "applyMinToMarket=%s" % g("NOTIONAL", "applyMinToMarket"),
      "maxAlgo=%s" % g("MAX_NUM_ALGO_ORDERS", "maxNumAlgoOrders"),
      "maxLists=%s" % g("MAX_NUM_ORDER_LISTS", "maxNumOrderLists"),
      "pctUp=%s" % g("PERCENT_PRICE_BY_SIDE", "askMultiplierUp"),
      "pctDown=%s" % g("PERCENT_PRICE_BY_SIDE", "askMultiplierDown"))
EOF

{
echo "=== 1. time and clock"
date -u
timedatectl | grep -iE 'synchronized|NTP service'

echo "=== 2. code on the server"
git -C /opt/live-trader log --oneline -1
git -C /opt/live-trader status --short | head -5

echo "=== 3. env (names and non-secret values only)"
stat -c '%a %U:%G %n' "$ENV"
grep -E '^(MODE|START_EQUITY|COINS|MAX_OPEN_TRADES|TRADER_HOME)=' "$ENV"
for k in BINANCE_API_KEY BINANCE_API_SECRET TELEGRAM_TOKEN TELEGRAM_CHAT; do
  if grep -qE "^$k=.+" "$ENV"; then echo "$k: set"; else echo "$k: MISSING"; fi
done

echo "=== 4. timer, service, failed units"
systemctl is-enabled live-trader.timer; systemctl is-active live-trader.timer
systemctl list-timers live-trader.timer --no-pager | head -3
systemctl --failed --no-pager --no-legend | head -5
echo "--- step time limit (must be 30min, MC4-F-12)"
systemctl show live-trader.service -p TimeoutStartUSec
echo "--- last 24h: lines with error/alert/traceback (empty is good)"
journalctl -u live-trader.service --since -24h --no-pager | grep -iE 'error|traceback|alert|refus|block' | tail -20
echo "--- last 5 runs"
journalctl -u live-trader.service --no-pager -n 200 | grep -vE 'Started|Finished|Deactivated|Consumed|Starting' | tail -5

echo "=== 5. state folder"
ls -la /var/lib/live-trader /var/lib/live-trader/state 2>&1
[ -e /var/lib/live-trader/STOP ] && echo "STOP file PRESENT (no new trades)" || echo "no STOP file"

echo "=== 6. bot status (as trader)"
sudo -u trader sh -c "set -a; . $ENV; set +a; python3 /opt/live-trader/trader.py status" 2>&1

echo "=== 7. state.json (holds no secrets)"
cat "$STATE" 2>&1; echo

echo "=== 8. Binance per-coin values (public GETs, no key)"
for h in https://api.binance.com https://testnet.binance.vision; do
  for s in BTCUSDT ETHUSDT SOLUSDT XRPUSDT; do
    curl -sS "$h/api/v3/exchangeInfo?symbol=$s" | python3 "$PY" "$h" "$s"
    curl -sS "$h/api/v3/ticker/price?symbol=$s"; echo
  done
  curl -sS "$h/api/v3/exchangeInfo?symbol=BTCUSDT" | python3 -c 'import json,sys; print("rateLimits:", json.load(sys.stdin)["rateLimits"])'
  curl -sS -g "$h/api/v3/exchangeInfo?symbols=[%22BTCUSDT%22,%22NOPEUSDT%22]"; echo
  curl -sS "$h/api/v3/ticker/price" | python3 -c 'import json,sys; print("all-symbol prices:", len(json.load(sys.stdin)))'
done
echo "=== done"
} 2>&1 | tee "$OUT"
echo "Saved to $OUT"
