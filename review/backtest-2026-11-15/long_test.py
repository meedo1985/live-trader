# Long test, PRE-DECLARED before the first run (2026-11-15), exactly two rules:
#   B0  current rule: close > SMA168h -> buy; OCO +10% / -5%.
#   A3  B0, only while BTC close > BTC SMA1200h (50 days).
# Reused from Fable BT1 fable_alt.py: fixed-exit model and account() (20% of free USDT, <=3 open,
# <=50% exposure, 80% halt, min notional). Fee 0.1%/side, stop slip 0.05%, stop checked before take.
# Windows: the last 6 x 8760 hourly bars, each year a fresh 50 USDT account; plus one continuous 6-year account.
# Usage: python -I long_test.py fetch DIR   (public klines from 2020-08-12)   |   python -I long_test.py run DIR
import json, sys, time, urllib.request
from pathlib import Path

COINS, FEE, SLIP = ["BTC", "ETH", "SOL", "XRP"], 0.001, 0.0005
cmd, d = sys.argv[1], Path(sys.argv[2])

if cmd == "fetch":
    d.mkdir(exist_ok=True)
    end = int(time.time() // 3600 * 3600 * 1000); start = 1597190400000  # 2020-08-12 00:00Z
    for c in COINS:
        rows, t = [], start
        while t < end:
            b = json.load(urllib.request.urlopen(f"https://api.binance.com/api/v3/klines?symbol={c}USDT&interval=1h&startTime={t}&limit=1000", timeout=30))
            if not b: break
            rows += b; t = b[-1][0] + 3600_000
        rows = [r for r in rows if r[6] < end]
        (d / f"{c}.csv").write_text("\n".join(",".join(str(x) for x in r[:5]) for r in rows)); print(c, len(rows))
    sys.exit()

raw = {c: {int(r[0]): tuple(map(float, r[1:5])) for r in (l.split(",") for l in (d / f"{c}.csv").read_text().splitlines())} for c in COINS}
ts = sorted(set.intersection(*(set(v) for v in raw.values())))  # shortcut: missing hours dropped (exchange outages), not filled
D = {c: [raw[c][t] for t in ts] for c in COINS}; C = {c: [r[3] for r in D[c]] for c in COINS}; L = len(ts)
gaps = sum(1 for a, b in zip(ts, ts[1:]) if b - a != 3600_000)
print(f"{L} common hourly bars {time.strftime('%Y-%m-%d', time.gmtime(ts[0]/1000))} .. {time.strftime('%Y-%m-%d %H:00Z', time.gmtime(ts[-1]/1000))}, {gaps} gaps")

def sma(xs, n):
    p = [0.0]
    for x in xs: p.append(p[-1] + x)
    return [None if i + 1 < n else (p[i + 1] - p[i + 1 - n]) / n for i in range(len(xs))]
S168 = {c: sma(C[c], 168) for c in COINS}; G = sma(C["BTC"], 1200)
above = lambda c, i: C[c][i] > S168[c][i]
RULES = {"B0 current": above, "A3 + BTC>SMA1200h": lambda c, i: above(c, i) and C["BTC"][i] > G[i]}

def exit_px(p, c, i):
    o, h, l, cl = D[c][i]
    if l <= p * 0.95: return p * 0.95 * (1 - SLIP)
    if h >= p * 1.10: return p * 1.10

def account(ent, lo, hi, start=50.0):
    usdt, pos, n, wins, blocked, low = start, {}, 0, 0, False, start
    for i in range(lo, hi):
        for c in list(pos):
            x = exit_px(pos[c]["p"], c, i)
            if x: usdt += pos[c]["q"] * x * (1 - FEE); n += 1; wins += x > pos[c]["p"]; del pos[c]
        held = sum(p["q"] * C[c][i] for c, p in pos.items()); eq = usdt + held; low = min(low, eq)
        if eq < 0.8 * start: blocked = True
        for c in COINS:
            spend = 0.2 * usdt
            if blocked or len(pos) >= 3 or held + spend > 0.5 * eq or spend * 0.95 < 5.25: break
            if c not in pos and ent(c, i):
                pos[c] = {"p": C[c][i], "q": spend * (1 - FEE) / C[c][i]}; usdt -= spend; held += spend
    end = usdt + sum(p["q"] * C[c][hi - 1] * (1 - FEE) for c, p in pos.items())
    return end, n, wins, low, blocked

Y = 8760; assert L - 6 * Y >= 1200, "not enough warm-up"
wins = [(L - (k + 1) * Y, L - k * Y) for k in reversed(range(6))]
for lo, hi in wins + [(wins[0][0], L)]:
    label = f"{time.strftime('%Y-%m', time.gmtime(ts[lo]/1000))}..{time.strftime('%Y-%m', time.gmtime(ts[hi-1]/1000))}"
    bh = "  ".join(f"{c} {C[c][hi-1]/C[c][lo]-1:+.0%}" for c in COINS)
    cells = []
    for k, ent in RULES.items():
        e, n, w, low, b = account(ent, lo, hi)
        cells.append(f"{k}: {e:6.1f} ({n}t, win {w/max(n,1):.0%}, low {low:.1f}{', HALT' if b else ''})")
    print(f"{label:16} | {' | '.join(cells)} | buy&hold {bh}")
