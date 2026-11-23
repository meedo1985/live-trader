# Backtest of the live-trader rule family: buy at the close when close > SMA(N) and flat,
# then OCO exit at +TP (maker) / -SL (market stop). Fees 0.1% each side, stop slips 0.05%.
# shortcut: each coin traded on its own slot (no MAX_OPEN_TRADES cap); same-bar TP+SL counts as SL.
import sys
from pathlib import Path

FEE, SLIP = 0.001, 0.0005
data = {}
for f in Path(sys.argv[1]).glob("*.csv"):
    data[f.stem] = [tuple(map(float, l.split(",")[1:])) for l in f.read_text().splitlines()]

def run(bars, n, tp, sl, lo, hi):
    eq, peak, dd, trades, wins = 1.0, 1.0, 0.0, 0, 0
    closes = [b[3] for b in bars]
    s = sum(closes[:n]) if n else 0
    pos = None
    for i in range(max(n, 1), len(bars)):
        o, h, l, c = bars[i]
        if pos is not None:
            stop, take = pos * (1 - sl), pos * (1 + tp)
            ex = None
            if l <= stop:
                ex = stop * (1 - SLIP)
            elif h >= take:
                ex = take
            if ex is not None:
                r = ex / pos * (1 - FEE) * (1 - FEE)
                eq *= r; trades += 1; wins += r > 1; pos = None
                peak = max(peak, eq); dd = max(dd, 1 - eq / peak)
        if n:
            s += c - closes[i - n]
            sma = s / n
        if pos is None and lo <= i < hi and (n == 0 or c > sma):
            pos = c
    if pos is not None:  # mark open trade at last close
        eq *= closes[-1] / pos * (1 - FEE) * (1 - FEE)
    return eq - 1, trades, wins, dd

combos = [(n, tp, sl) for n in (168, 48, 24, 12, 0) for tp, sl in ((0.10, 0.05), (0.03, 0.015), (0.02, 0.01), (0.01, 0.005), (0.01, 0.01))]
L = min(len(v) for v in data.values()); half = L // 2
print(f"{L} hourly bars per coin (~{L/24/365:.1f} years). Return = one slot fully in per trade, compounded.")
for name, lo, hi in (("FIRST YEAR", 200, half), ("SECOND YEAR", half, L)):
    print(f"\n== {name} ==   buy&hold: " + "  ".join(f"{k} {data[k][hi-1][3]/data[k][lo][3]-1:+.0%}" for k in sorted(data)))
    print(f"{'SMA':>4} {'TP':>4} {'SL':>5} | " + " | ".join(f"{k:>18}" for k in sorted(data)) + " |  avg ret  trades")
    for n, tp, sl in combos:
        res = {k: run(data[k][:hi], n, tp, sl, lo, hi) for k in sorted(data)}
        avg = sum(r[0] for r in res.values()) / 4
        cells = " | ".join(f"{r[0]:+6.0%} {r[1]:4d}t dd{r[3]:3.0%}" for r in res.values())
        print(f"{n or 'none':>4} {tp:4.0%} {sl:5.1%} | {cells} | {avg:+7.0%} {sum(r[1] for r in res.values()):6d}")
