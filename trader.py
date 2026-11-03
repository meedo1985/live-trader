"""Small automatic BTCUSDT spot trader (owner's rule, 2026-11-03).

Rule: once per hour, if no trade is open and the last closed hourly close is
above its 168-hour simple average, market-buy BTC with 20% of free USDT, then
immediately place one OCO sell on Binance: take profit +10% (LIMIT_MAKER)
and stop -5% (STOP_LOSS, a market stop). The exits live on the exchange, so
the position stays protected if this program or the server stops.

This rule is NOT shown to make money. It only executes it.

Safety: one open trade at most; a STOP file halts everything; the bot halts
itself if account value falls below 80% of START_EQUITY; it runs on the Binance
Spot Testnet unless MODE=live. Standard library only.

Usage: python trader.py            (one hourly step; run it from a timer)
       python trader.py status     (print balances, open orders, signal)
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal
from pathlib import Path
from typing import Any

SYMBOL, BASE, QUOTE = "BTCUSDT", "BTC", "USDT"
FRACTION = Decimal("0.20")  # of free USDT per trade
TAKE_PROFIT = Decimal("1.10")
STOP = Decimal("0.95")
SMA_HOURS = 168
HALT_AT = Decimal("0.80")  # of START_EQUITY
URLS = {"testnet": "https://testnet.binance.vision", "live": "https://api.binance.com"}


class TraderError(Exception):
    pass


# --- Binance REST (signed requests per the Spot API docs) --------------------


class Binance:
    def __init__(self, base: str, key: str, secret: str) -> None:
        self.base, self.key, self.secret = base, key, secret.encode()

    def _call(self, method: str, path: str, params: dict[str, Any], signed: bool) -> Any:
        query = dict(params)
        if signed:
            query["timestamp"] = int(time.time() * 1000)
            query["recvWindow"] = 5000
        body = urllib.parse.urlencode(query)
        if signed:
            sig = hmac.new(self.secret, body.encode(), hashlib.sha256).hexdigest()
            body += f"&signature={sig}"
        url = f"{self.base}{path}" + (f"?{body}" if method == "GET" else "")
        data = None if method == "GET" else body.encode()
        req = urllib.request.Request(url, data=data, method=method)
        if signed:
            req.add_header("X-MBX-APIKEY", self.key)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise TraderError(f"{method} {path}: HTTP {e.code} {e.read()[:300]!r}") from e

    def klines(self, limit: int) -> list[list[Any]]:
        return self._call("GET", "/api/v3/klines",
                          {"symbol": SYMBOL, "interval": "1h", "limit": limit}, False)  # fmt: skip

    def filters(self) -> dict[str, dict[str, Any]]:
        info = self._call("GET", "/api/v3/exchangeInfo", {"symbol": SYMBOL}, False)
        return {f["filterType"]: f for f in info["symbols"][0]["filters"]}

    def price(self) -> Decimal:
        return Decimal(self._call("GET", "/api/v3/ticker/price", {"symbol": SYMBOL}, False)["price"])

    def balances(self) -> dict[str, Decimal]:
        acct = self._call("GET", "/api/v3/account", {"omitZeroBalances": "true"}, True)
        return {b["asset"]: Decimal(b["free"]) + Decimal(b["locked"]) for b in acct["balances"]} | {
            f"{b['asset']}_free": Decimal(b["free"]) for b in acct["balances"]
        }

    def open_orders(self) -> list[dict[str, Any]]:
        return self._call("GET", "/api/v3/openOrders", {"symbol": SYMBOL}, True)

    def market_buy(self, quote: Decimal, client_id: str) -> dict[str, Any]:
        return self._call("POST", "/api/v3/order", {
            "symbol": SYMBOL, "side": "BUY", "type": "MARKET",
            "quoteOrderQty": str(quote), "newClientOrderId": client_id,
            "newOrderRespType": "FULL"}, True)  # fmt: skip

    def market_sell(self, qty: Decimal) -> dict[str, Any]:
        return self._call("POST", "/api/v3/order", {
            "symbol": SYMBOL, "side": "SELL", "type": "MARKET", "quantity": str(qty),
            "newOrderRespType": "FULL"}, True)  # fmt: skip

    def oco_sell(self, qty: Decimal, take: Decimal, stop: Decimal) -> dict[str, Any]:
        return self._call("POST", "/api/v3/orderList/oco", {
            "symbol": SYMBOL, "side": "SELL", "quantity": str(qty),
            "aboveType": "LIMIT_MAKER", "abovePrice": str(take),
            "belowType": "STOP_LOSS", "belowStopPrice": str(stop)}, True)  # fmt: skip


# --- pure logic (tested) -----------------------------------------------------


def floor_to(value: Decimal, step: str) -> Decimal:
    s = Decimal(step).normalize()
    return (value / s).to_integral_value(ROUND_DOWN) * s


def signal(klines: list[list[Any]], now_ms: int) -> tuple[bool, Decimal, Decimal]:
    """Closed hourly candles only (close time < now). True iff the last close is
    above the mean of the last 168 closes."""
    closed = [k for k in klines if int(k[6]) < now_ms]
    if len(closed) < SMA_HOURS:
        raise TraderError(f"only {len(closed)} closed candles, need {SMA_HOURS}")
    closes = [Decimal(k[4]) for k in closed[-SMA_HOURS:]]
    sma = sum(closes, Decimal(0)) / SMA_HOURS
    return closes[-1] > sma, closes[-1], sma


@dataclass(frozen=True)
class Exits:
    qty: Decimal
    take: Decimal
    stop: Decimal


def exits(entry: Decimal, held: Decimal, f: dict[str, dict[str, Any]]) -> Exits:
    """OCO sizes from the entry price, rounded to the symbol's filters: the take
    profit rounded down to the tick (still >= +10% minus one tick), the stop
    rounded up so the loss is never more than 5% by rounding."""
    tick = f["PRICE_FILTER"]["tickSize"]
    take = floor_to(entry * TAKE_PROFIT, tick)
    stop = floor_to(entry * STOP, tick)
    if stop < entry * STOP:
        stop += Decimal(tick).normalize()
    qty = floor_to(held, f["LOT_SIZE"]["stepSize"])
    return Exits(qty, take, stop)


def min_notional(f: dict[str, dict[str, Any]]) -> Decimal:
    flt = f.get("NOTIONAL") or f.get("MIN_NOTIONAL") or {}
    return Decimal(flt.get("minNotional", "5"))


# --- the hourly step ---------------------------------------------------------


class Bot:
    def __init__(self, ex: Binance, home: Path, start_equity: Decimal, alert: Any) -> None:
        self.ex, self.home, self.start, self.alert = ex, home, start_equity, alert
        self.state_file = home / "state" / "state.json"
        self.log_file = home / "logs" / "trades.jsonl"

    def log(self, event: str, **data: Any) -> None:
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        rec = {"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "event": event,
               **{k: str(v) for k, v in data.items()}}  # fmt: skip
        with self.log_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
        print(json.dumps(rec))

    def state(self) -> dict[str, Any]:
        return json.loads(self.state_file.read_text()) if self.state_file.exists() else {}

    def save(self, s: dict[str, Any]) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(s))
        tmp.replace(self.state_file)

    def step(self) -> str:
        if (self.home / "STOP").exists():
            return "stopped (STOP file present)"
        st = self.state()
        if st.get("halted"):
            return f"halted: {st['halted']}"
        f = self.ex.filters()
        price = self.ex.price()
        bal = self.ex.balances()
        equity = bal.get(QUOTE, Decimal(0)) + bal.get(BASE, Decimal(0)) * price
        if equity < self.start * HALT_AT:
            st["halted"] = f"equity {equity:.2f} < {HALT_AT} x start {self.start}"
            self.save(st)
            self.log("HALT", equity=equity)
            self.alert(f"Trader HALTED: account {equity:.2f} USDT is below 80% of {self.start}.")
            return st["halted"]
        if self.ex.open_orders():
            return f"protected trade open; equity {equity:.2f}"
        held = bal.get(f"{BASE}_free", Decimal(0))
        if held * price >= min_notional(f):  # BTC without exits: protect it now
            return self._protect(st, held, price, f, recovered=True)
        if "entry" in st:  # the last trade has closed (an exit filled)
            self.log("CLOSED", entry=st.pop("entry"), equity=equity)
            self.save(st)
            self.alert(f"Trader trade closed; account {equity:.2f} USDT.")
        go, close, sma = signal(self.ex.klines(SMA_HOURS + 2), int(time.time() * 1000))
        if not go:
            return f"flat; close {close} <= SMA168 {sma:.2f}; equity {equity:.2f}"
        spend = floor_to(bal.get(f"{QUOTE}_free", Decimal(0)) * FRACTION, "0.01")
        if spend < min_notional(f) * Decimal("1.1"):
            return f"flat; 20% of USDT ({spend}) is too close to Binance's minimum order"
        order = self.ex.market_buy(spend, f"lt-{int(time.time())}")
        qty, cost = Decimal(order["executedQty"]), Decimal(order["cummulativeQuoteQty"])
        if qty == 0:
            raise TraderError(f"buy did not fill: {order}")
        entry = cost / qty
        st.update(entry=str(entry), bought_at=int(time.time()))
        self.save(st)
        self.log("BUY", qty=qty, cost=cost, entry=entry, sma=sma)
        held = self.ex.balances().get(f"{BASE}_free", Decimal(0))  # after any BTC fee
        return self._protect(st, held, entry, f, recovered=False)

    def _protect(self, st: dict[str, Any], held: Decimal, price: Decimal,
                 f: dict[str, dict[str, Any]], recovered: bool) -> str:  # fmt: skip
        entry = Decimal(st["entry"]) if "entry" in st else price
        e = exits(entry, held, f)
        last = self.ex.price()
        if not e.stop < last < e.take:  # price already past an exit: close now
            self.ex.market_sell(e.qty)
            self.log("SELL_NOW", qty=e.qty, last=last, entry=entry)
            self.alert(f"Trader sold {e.qty} BTC at market (price {last} already past an exit).")
            return "closed at market"
        self.ex.oco_sell(e.qty, e.take, e.stop)
        self.log("OCO", qty=e.qty, take=e.take, stop=e.stop, entry=entry, recovered=recovered)
        self.alert(f"Trader {'re-protected' if recovered else 'bought'} {e.qty} BTC @ {entry:.2f}; "
                   f"take profit {e.take}, stop {e.stop}.")  # fmt: skip
        return "protected"


def telegram(token: str, chat: str) -> Any:
    def send(text: str) -> None:
        if not token:
            return
        data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
        try:
            urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data, timeout=15)
        except OSError as e:  # an alert failure never blocks trading
            print(f"telegram failed: {e}", file=sys.stderr)
    return send


def main() -> int:
    env = os.environ
    mode = env.get("MODE", "testnet")
    if mode not in URLS:
        raise TraderError("MODE must be testnet or live")
    ex = Binance(URLS[mode], env["BINANCE_API_KEY"], env["BINANCE_API_SECRET"])
    alert = telegram(env.get("TELEGRAM_TOKEN", ""), env.get("TELEGRAM_CHAT", ""))
    home = Path(env.get("TRADER_HOME", Path(__file__).parent))
    bot = Bot(ex, home, Decimal(env["START_EQUITY"]), alert)
    if sys.argv[1:] == ["status"]:
        go, close, sma = signal(ex.klines(SMA_HOURS + 2), int(time.time() * 1000))
        print(json.dumps({"mode": mode, "balances": {k: str(v) for k, v in ex.balances().items()},
                          "open_orders": ex.open_orders(), "buy_signal": go,
                          "close": str(close), "sma168": f"{sma:.2f}"}, indent=1))  # fmt: skip
        return 0
    try:
        print(f"[{mode}] {bot.step()}")
    except TraderError as e:
        bot.log("ERROR", error=e)
        alert(f"Trader error ({mode}): {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
