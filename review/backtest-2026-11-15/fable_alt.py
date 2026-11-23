# Fable review scratch: independent re-implementation + PRE-DECLARED alternatives (declared before first run).
# Common: fee 0.1%/side, market/stop sells slip 0.05%, entry at signal close, stop checked before take in a bar.
# B0  baseline: close > SMA168h -> buy; OCO +10% / -5%.                       (cross-check vs repo sim.py)
# A1  SMA168h entry; exit at close when close < SMA168h; -5% stop kept; no TP.
# A2  DAILY: at 00:00Z, buy if daily close > SMA of 30 daily closes; sell when daily close < it; -10% stop; no TP.
# A3  B0, but only while BTC close > BTC SMA 1200h (50 days) "market regime" gate.
# A4  SMA168h entry; no TP; 5% trailing stop under the highest high since entry (highs up to the previous bar).
# A5  SMA168h entry; volatility-scaled: d = stdev(hourly log returns, 168h)*sqrt(24); stop 2d, take 4d.
# A6  DCA: equal BTC (and 4-coin) buy every 168h, never sell (reference, not "small risk").
# Windows: Y1 entries i in [1200, half), Y2 in [half, L) (1200 = warm-up for A3; B0 re-run on same windows).
import math, sys
from pathlib import Path

FEE, SLIP, COINS = 0.001, 0.0005, ["BTC", "ETH", "SOL", "XRP"]
D = {c: [tuple(map(float, l.split(","))) for l in (Path(sys.argv[1]) / f"{c}.csv").read_text().splitlines()] for c in COINS}
L = len(D["BTC"]); half = L // 2
assert all(len(D[c]) == L and [r[0] for r in D[c]] == [r[0] for r in D["BTC"]] for c in COINS)
C = {c: [r[4] for r in D[c]] for c in COINS}

def sma(xs, n):  # out[i] = mean(xs[i-n+1..i]) (includes the current close, as trader.py signal() does)
    p = [0.0]
    for x in xs: p.append(p[-1] + x)
    return [None if i + 1 < n else (p[i + 1] - p[i + 1 - n]) / n for i in range(len(xs))]

S168 = {c: sma(C[c], 168) for c in COINS}
BTC1200 = sma(C["BTC"], 1200)
DAY = [i for i in range(L) if D["BTC"][i][0] % 86400000 == 23 * 3600000]  # bar closing at 00:00Z
S30D = {}
for c in COINS:
    s = sma([C[c][i] for i in DAY], 30); S30D[c] = dict(zip(DAY, s))
def vol(c, i):
    r = [math.log(C[c][j] / C[c][j - 1]) for j in range(i - 167, i + 1)]
    m = sum(r) / len(r)
    return math.sqrt(sum((x - m) ** 2 for x in r) / (len(r) - 1) * 24)

above = lambda c, i: C[c][i] > S168[c][i]
# strategy = (entry(c,i)->bool, open(c,i)->state dict, exit(state,c,i)->price or None)
def fixed(tp, sl, gate=above, tp_first=False):
    def ex(st, c, i):
        _, o, h, l, cl = D[c][i]
        hit_sl, hit_tp = l <= st["p"] * (1 - sl), h >= st["p"] * (1 + tp)
        if hit_tp and (tp_first or not hit_sl): return st["p"] * (1 + tp)
        if hit_sl: return st["p"] * (1 - sl) * (1 - SLIP)
    return gate, lambda c, i: {"p": C[c][i]}, ex
def a1_exit(st, c, i):
    _, o, h, l, cl = D[c][i]
    if l <= st["p"] * 0.95: return st["p"] * 0.95 * (1 - SLIP)
    if cl < S168[c][i]: return cl * (1 - SLIP)
def a2_exit(st, c, i):
    _, o, h, l, cl = D[c][i]
    if l <= st["p"] * 0.90: return st["p"] * 0.90 * (1 - SLIP)
    if S30D[c].get(i) is not None and cl < S30D[c][i]: return cl * (1 - SLIP)
def a4_exit(st, c, i):
    _, o, h, l, cl = D[c][i]
    stop = st["hi"] * 0.95; st["hi"] = max(st["hi"], h)
    if l <= stop: return min(stop, o) * (1 - SLIP)
def a5_open(c, i):
    d = vol(c, i); return {"p": C[c][i], "sl": 2 * d, "tp": 4 * d}
def a5_exit(st, c, i):
    _, o, h, l, cl = D[c][i]
    if l <= st["p"] * (1 - st["sl"]): return st["p"] * (1 - st["sl"]) * (1 - SLIP)
    if h >= st["p"] * (1 + st["tp"]): return st["p"] * (1 + st["tp"])
STRATS = {
    "B0 SMA168 +10/-5 (current)": fixed(0.10, 0.05),
    "A1 SMA168 in/out, -5% stop": (above, lambda c, i: {"p": C[c][i]}, a1_exit),
    "A2 daily SMA30d in/out, -10%": (lambda c, i: S30D[c].get(i) is not None and C[c][i] > S30D[c][i], lambda c, i: {"p": C[c][i]}, a2_exit),
    "A3 B0 + BTC>SMA1200h gate": fixed(0.10, 0.05, lambda c, i: above(c, i) and C["BTC"][i] > BTC1200[i]),
    "A4 SMA168, 5% trailing, no TP": (above, lambda c, i: {"p": C[c][i], "hi": C[c][i]}, a4_exit),
    "A5 SMA168, vol stop 2d/take 4d": (above, a5_open, a5_exit),
}

def slot(strat, c, lo, hi):  # one coin, fully invested per trade, compounded (same metric as repo sim.py)
    ent, op, ex = strat; eq, st, n, w, inm = 1.0, None, 0, 0, 0
    for i in range(lo, hi):
        if st:
            inm += 1; x = ex(st, c, i)
            if x:
                r = x / st["p"] * (1 - FEE) ** 2; eq *= r; n += 1; w += r > 1; st = None
        if st is None and ent(c, i): st = op(c, i)
    if st: eq *= C[c][hi - 1] / st["p"] * (1 - FEE) ** 2
    return eq - 1, n, w, inm / (hi - lo)

def account(strat, lo, hi, halt=True, start=50.0):  # mimics trader.py: 20% of free USDT, <=3 open, <=50% exposure, 80% halt, 1 buy/h in list order
    ent, op, ex = strat; usdt, pos, n, blocked, low = start, {}, 0, False, start
    for i in range(lo, hi):
        for c in list(pos):
            x = ex(pos[c], c, i)
            if x: usdt += pos[c]["q"] * x * (1 - FEE); del pos[c]; n += 1
        held = sum(p["q"] * C[c][i] for c, p in pos.items()); eq = usdt + held; low = min(low, eq)
        if halt and eq < 0.8 * start: blocked = True
        for c in COINS:  # several buys in one hour allowed (bot: 1/h) so a once-a-day signal is not starved
            spend = 0.2 * usdt
            if blocked or len(pos) >= 3 or held + spend > 0.5 * eq or spend * 0.95 < 5.25: break
            if c not in pos and ent(c, i):
                pos[c] = op(c, i); pos[c]["q"] = spend * (1 - FEE) / C[c][i]; usdt -= spend; held += spend
    return usdt + sum(p["q"] * C[c][hi - 1] * (1 - FEE) for c, p in pos.items()), n, low, blocked

for name, lo, hi in (("YEAR 1", 1200, half), ("YEAR 2", half, L)):
    print(f"\n== {name} ==  buy&hold: " + "  ".join(f"{c} {C[c][hi-1]/C[c][lo]-1:+.0%}" for c in COINS))
    print(f"{'per-slot: ret trades win% in-mkt%':32}| " + " | ".join(f"{c:^20}" for c in COINS) + " | avg  | 50 USDT account: end (trades, low) [no-halt end]")
    for k, s in STRATS.items():
        r = [slot(s, c, lo, hi) for c in COINS]
        a, n, low, b = account(s, lo, hi); a2 = account(s, lo, hi, halt=False)[0]
        print(f"{k:32}| " + " | ".join(f"{x[0]:+5.0%} {x[1]:3d}t {x[2]/max(x[1],1):3.0%} {x[3]:4.0%}" for x in r)
              + f" | {sum(x[0] for x in r)/4:+4.0%} | {a:5.1f} ({n}t, low {low:.1f}{', HALTED' if b else ''}) [{a2:.1f}]")
    for label, cs in (("A6 DCA weekly BTC", ["BTC"]), ("A6 DCA weekly 4 coins", COINS)):
        tot = []
        for c in cs:
            buys = range(lo, hi, 168); q = sum((1 - FEE) / C[c][i] for i in buys); tot.append(q * C[c][hi - 1] / len(buys) - 1)
        print(f"{label:32}| return on money put in: {sum(tot)/len(tot):+.0%}")

# ROBUSTNESS ONLY (added after first run, not candidates): neighbours of A2 and A3, reported in full
def daily(nd, stop=0.10):
    sd = {}
    for c in COINS: sd[c] = dict(zip(DAY, sma([C[c][i] for i in DAY], nd)))
    def ex(st, c, i):
        _, o, h, l, cl = D[c][i]
        if l <= st["p"] * (1 - stop): return st["p"] * (1 - stop) * (1 - SLIP)
        if sd[c].get(i) is not None and cl < sd[c][i]: return cl * (1 - SLIP)
    return (lambda c, i: sd[c].get(i) is not None and C[c][i] > sd[c][i]), (lambda c, i: {"p": C[c][i]}), ex
def gated(n):
    g = sma(C["BTC"], n); return fixed(0.10, 0.05, lambda c, i: above(c, i) and C["BTC"][i] > g[i])
print()
for k, s in (("A2 nbr daily SMA20d", daily(20)), ("A2 nbr daily SMA50d", daily(50)), ("A3 nbr gate 720h", gated(720)), ("A3 nbr gate 1000h", gated(1000))):
    out = []
    for lo, hi in ((1200, half), (half, L)):
        r = [slot(s, c, lo, hi)[0] for c in COINS]; a = account(s, lo, hi)
        out.append(" ".join(f"{x:+.0%}" for x in r) + f" avg {sum(r)/4:+.0%} acct {a[0]:.1f} ({a[1]}t)")
    print(f"{k:22}| Y1 {out[0]} | Y2 {out[1]}")

# cross-check vs repo RESULTS.txt on the repo's own windows (lo=200): expect Y1 -38/-37/-68/-7, Y2 -27/-25/-47/-61
both = lambda s: ([f"{slot(s, c, 200, half)[0]:+.0%}" for c in COINS], [f"{slot(s, c, half, L)[0]:+.0%}" for c in COINS])
b0 = STRATS["B0 SMA168 +10/-5 (current)"]
print("\ncross-check B0 on repo windows:", *both(b0))
# sensitivity: same-bar ambiguity resolved in favour of TP (optimistic bound)
for tp, sl in ((0.01, 0.005), (0.02, 0.01), (0.03, 0.015), (0.10, 0.05)):
    print(f"TP-first (optimistic bound) SMA168 {tp:.0%}/{sl:.1%}:", *both(fixed(tp, sl, tp_first=True)))
# zero-cost check: is the loss fees or the rule itself?
FEE = SLIP = 0.0
print("B0 with NO fees/slip:", *both(b0))
print("SMA168 1%/0.5% with NO fees/slip:", *both(fixed(0.01, 0.005)))
print("SMA168 1%/0.5% NO fees/slip, TP-first:", *both(fixed(0.01, 0.005, tp_first=True)))
