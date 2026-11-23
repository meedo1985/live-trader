# Fetch ~2 years of public 1h klines (no credentials) for the 4 coins into CSV.
import json, sys, time, urllib.request
from pathlib import Path

out = Path(sys.argv[1]); out.mkdir(exist_ok=True)
end = int(time.time() // 3600 * 3600 * 1000)
start = end - 730 * 24 * 3600 * 1000
for coin in ["BTC", "ETH", "SOL", "XRP"]:
    rows, t = [], start
    while t < end:
        url = f"https://api.binance.com/api/v3/klines?symbol={coin}USDT&interval=1h&startTime={t}&limit=1000"
        batch = json.load(urllib.request.urlopen(url, timeout=30))
        if not batch:
            break
        rows += batch
        t = batch[-1][0] + 3600_000
    rows = [r for r in rows if r[6] < end]  # closed candles only
    (out / f"{coin}.csv").write_text("\n".join(f"{r[0]},{r[1]},{r[2]},{r[3]},{r[4]}" for r in rows))
    print(coin, len(rows))
