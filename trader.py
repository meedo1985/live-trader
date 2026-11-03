"""Small automatic BTCUSDT spot trader (owner's rule, 2026-11-03).

Rule: once per hour, if the account is flat and the last closed hourly close
is above its 168-hour simple average, market-buy BTC with 20% of free USDT,
then immediately place one OCO sell on Binance: take profit +10%
(LIMIT_MAKER) and stop -5% (STOP_LOSS, a market stop). The exits live on the
exchange, so the position stays protected if this program or the server
stops after they are placed.

This rule is NOT shown to make money. It only executes it.

Every step, in this order (Sol review LT1-S-1..8):
1. one process at a time (file lock);
2. finish an interrupted buy: its client order id is saved BEFORE the order
   is sent, and Binance is asked for that order if the reply was lost;
3. open orders: only this bot's own two OCO legs count as protection;
   any other order stops the bot (no action, alert);
4. BTC without exits is protected now, whatever STOP or the halt say; if
   valid exits cannot be placed it is sold at market and the sale verified;
5. only then may a NEW trade start: not with a STOP file, not when halted,
   not below 80% of START_EQUITY, and only if the exits it would need pass
   Binance's filters after fees and rounding.

Testnet unless MODE=live. Standard library only.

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
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_UP, Decimal
from pathlib import Path
from typing import Any, Iterator

SYMBOL, BASE, QUOTE = "BTCUSDT", "BTC", "USDT"
FRACTION = Decimal("0.20")  # of free USDT per trade
TAKE_PROFIT = Decimal("1.10")
STOP = Decimal("0.95")
SMA_HOURS = 168
HALT_AT = Decimal("0.80")  # of START_EQUITY
FEE_MARGIN = Decimal("0.002")  # BTC commission headroom (Binance spot is 0.1%)
NOTIONAL_MARGIN = Decimal("1.05")
TP_ID, SL_ID, BUY_ID, SELL_ID = "lt-tp-", "lt-sl-", "lt-buy-", "lt-sell-"
URLS = {"testnet": "https://testnet.binance.vision", "live": "https://api.binance.com"}


class TraderError(Exception):
    pass


class UnknownOrder(TraderError):
    """Binance answered -2013: no such order."""


# --- Binance REST (signed requests per the Spot API docs) --------------------


class Binance:
    def __init__(self, base: str, key: str, secret: str) -> None:
        self.base, self.key, self.secret = base, key, secret.encode()

    def query(self, params: dict[str, Any], signed: bool) -> str:
        """The request's query string; signed requests end with the HMAC-SHA256
        of everything before it (Binance Spot API, SIGNED endpoints)."""
        q = dict(params)
        if signed:
            q["timestamp"] = int(time.time() * 1000)
            q["recvWindow"] = 5000
        body = urllib.parse.urlencode(q)
        if signed:
            body += "&signature=" + hmac.new(self.secret, body.encode(), hashlib.sha256).hexdigest()
        return body

    def _call(self, method: str, path: str, params: dict[str, Any], signed: bool) -> Any:
        body = self.query(params, signed)
        url = f"{self.base}{path}" + (f"?{body}" if method == "GET" else "")
        data = None if method == "GET" else body.encode()
        req = urllib.request.Request(url, data=data, method=method)
        if signed:
            req.add_header("X-MBX-APIKEY", self.key)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            text = e.read()[:300]
            if b'"code":-2013' in text:
                raise UnknownOrder(f"{path}: no such order") from e
            raise TraderError(f"{method} {path}: HTTP {e.code} {text!r}") from e
        except (OSError, ValueError) as e:  # timeout, reset, bad JSON: outcome unknown
            raise TraderError(f"{method} {path}: {type(e).__name__}: {e}") from e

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
        out: dict[str, Decimal] = {}
        for b in acct["balances"]:
            out[b["asset"]] = Decimal(b["free"]) + Decimal(b["locked"])
            out[f"{b['asset']}_free"] = Decimal(b["free"])
        return out

    def open_orders(self) -> list[dict[str, Any]]:
        return self._call("GET", "/api/v3/openOrders", {"symbol": SYMBOL}, True)

    def get_order(self, client_id: str) -> dict[str, Any]:
        return self._call("GET", "/api/v3/order",
                          {"symbol": SYMBOL, "origClientOrderId": client_id}, True)  # fmt: skip

    def market_buy(self, quote: Decimal, client_id: str) -> dict[str, Any]:
        return self._call("POST", "/api/v3/order", {
            "symbol": SYMBOL, "side": "BUY", "type": "MARKET",
            "quoteOrderQty": str(quote), "newClientOrderId": client_id,
            "newOrderRespType": "FULL"}, True)  # fmt: skip

    def market_sell(self, qty: Decimal, client_id: str) -> dict[str, Any]:
        return self._call("POST", "/api/v3/order", {
            "symbol": SYMBOL, "side": "SELL", "type": "MARKET", "quantity": str(qty),
            "newClientOrderId": client_id, "newOrderRespType": "FULL"}, True)  # fmt: skip

    def oco_sell(self, qty: Decimal, take: Decimal, stop: Decimal, tag: str) -> dict[str, Any]:
        return self._call("POST", "/api/v3/orderList/oco", {
            "symbol": SYMBOL, "side": "SELL", "quantity": str(qty),
            "listClientOrderId": f"lt-oco-{tag}",
            "aboveType": "LIMIT_MAKER", "abovePrice": str(take),
            "aboveClientOrderId": f"{TP_ID}{tag}",
            "belowType": "STOP_LOSS", "belowStopPrice": str(stop),
            "belowClientOrderId": f"{SL_ID}{tag}"}, True)  # fmt: skip


# --- pure logic (tested) -----------------------------------------------------


def floor_to(value: Decimal, step: str) -> Decimal:
    s = Decimal(step).normalize()
    return (value / s).to_integral_value(ROUND_DOWN) * s


def ceil_to(value: Decimal, step: str) -> Decimal:
    s = Decimal(step).normalize()
    return (value / s).to_integral_value(ROUND_UP) * s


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
    """Take profit rounded down to the tick (never above +10%), stop rounded up
    (never a loss beyond 5% by rounding), quantity rounded down to the step."""
    tick = f["PRICE_FILTER"]["tickSize"]
    return Exits(
        floor_to(held, f["LOT_SIZE"]["stepSize"]),
        floor_to(entry * TAKE_PROFIT, tick),
        ceil_to(entry * STOP, tick),
    )


def min_notional(f: dict[str, dict[str, Any]]) -> Decimal:
    flt = f.get("NOTIONAL") or f.get("MIN_NOTIONAL") or {}
    return Decimal(flt.get("minNotional", "5"))


def problems(e: Exits, f: dict[str, dict[str, Any]], last: Decimal) -> list[str]:
    """Why Binance would reject this OCO now (filters doc), [] if placeable.
    PERCENT_PRICE_BY_SIDE is checked against the last price, an approximation
    of Binance's weighted average price."""
    out = []
    if not e.stop < last < e.take:
        out.append(f"price {last} not between stop {e.stop} and take {e.take}")
    lot = f["LOT_SIZE"]
    if e.qty < Decimal(lot.get("minQty", "0")) or e.qty <= 0:
        out.append(f"quantity {e.qty} below minQty")
    if e.qty * e.stop < min_notional(f) * NOTIONAL_MARGIN:
        out.append(f"stop leg {e.qty * e.stop:.2f} USDT too close to minimum order")
    pf = f["PRICE_FILTER"]
    for name, p in (("take", e.take), ("stop", e.stop)):
        lo, hi = Decimal(pf.get("minPrice", "0")), Decimal(pf.get("maxPrice", "0"))
        if (lo and p < lo) or (hi and p > hi):
            out.append(f"{name} {p} outside PRICE_FILTER")
    side = f.get("PERCENT_PRICE_BY_SIDE")
    if side:
        if e.take > last * Decimal(side["askMultiplierUp"]):
            out.append("take above PERCENT_PRICE_BY_SIDE")
        if e.stop < last * Decimal(side["askMultiplierDown"]):
            out.append("stop below PERCENT_PRICE_BY_SIDE")
    return out


def own_protection(orders: list[dict[str, Any]]) -> str | None:
    """None iff the open orders are exactly this bot's OCO: one SELL LIMIT_MAKER
    and one SELL STOP_LOSS in the same order list, with this bot's ids
    (LT1-S-4); otherwise why not."""
    ours = sorted(
        (o["type"], o["side"], o["orderListId"])
        for o in orders
        if str(o.get("clientOrderId", "")).startswith((TP_ID, SL_ID))
    )
    if len(ours) != len(orders):
        return "open orders not placed by this bot"
    if len(ours) != 2 or {t for t, _, _ in ours} != {"LIMIT_MAKER", "STOP_LOSS"}:
        return f"incomplete protection: {ours}"
    if {s for _, s, _ in ours} != {"SELL"} or ours[0][2] != ours[1][2] or ours[0][2] == -1:
        return f"protection legs not one SELL OCO: {ours}"
    return None


@contextmanager
def single_instance(path: Path) -> Iterator[None]:
    """One step at a time (LT1-S-6). shortcut: no-op where fcntl is missing
    (Windows development only; the server is Linux)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        import fcntl
    except ImportError:
        yield
        return
    with path.open("w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            raise TraderError("another step is running") from e
        yield


# --- the hourly step ---------------------------------------------------------


class Bot:
    def __init__(self, ex: Binance, home: Path, start_equity: Decimal, alert: Any) -> None:
        if start_equity <= 0:
            raise TraderError("START_EQUITY must be positive (LT1-S-12)")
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
        with single_instance(self.home / "state" / "lock"):
            return self._step()

    def _step(self) -> str:
        st = self.state()
        f = self.ex.filters()
        if "pending_buy" in st:  # 2: a buy whose outcome was not recorded
            self._settle_buy(st, st["pending_buy"])
        orders = self.ex.open_orders()
        if orders:  # 3
            why = own_protection(orders)
            if why is None:
                return "protected trade open"
            self.alert(f"Trader paused: {why}. Check Binance; no action taken.")
            return f"paused: {why}"
        price = self.ex.price()
        bal = self.ex.balances()
        held = bal.get(f"{BASE}_free", Decimal(0))
        if held * price >= min_notional(f):  # 4: BTC without exits
            return self._protect(st, held, f)
        if "entry" in st:  # the last trade has closed (an exit filled)
            self.log("CLOSED", entry=st.pop("entry"), leftover_btc=held)
            self.save(st)
            self.alert("Trader: trade closed.")
        return self._maybe_enter(st, f, price, bal)  # 5

    def _maybe_enter(self, st: dict[str, Any], f: dict[str, dict[str, Any]],
                     price: Decimal, bal: dict[str, Decimal]) -> str:  # fmt: skip
        if (self.home / "STOP").exists():
            return "flat; STOP file present, no new trades"
        if st.get("halted"):
            return f"flat; halted: {st['halted']}"
        equity = bal.get(QUOTE, Decimal(0)) + bal.get(BASE, Decimal(0)) * price
        if equity < self.start * HALT_AT:
            st["halted"] = f"equity {equity:.2f} < {HALT_AT} x start {self.start}"
            self.save(st)
            self.log("HALT", equity=equity)
            self.alert(f"Trader HALTED: account {equity:.2f} USDT is below 80% of {self.start}.")
            return st["halted"]
        go, close, sma = signal(self.ex.klines(SMA_HOURS + 2), int(time.time() * 1000))
        if not go:
            return f"flat; close {close} <= SMA168 {sma:.2f}; equity {equity:.2f}"
        spend = floor_to(bal.get(f"{QUOTE}_free", Decimal(0)) * FRACTION, "0.01")
        # LT1-S-3: the exits this buy would need must be placeable after fees
        guess = exits(price, spend / price * (1 - FEE_MARGIN), f)
        why = problems(guess, f, price)
        if why:
            return f"flat; a {spend} USDT trade could not be protected: {'; '.join(why)}"
        cid = f"{BUY_ID}{uuid.uuid4().hex[:20]}"
        st["pending_buy"] = cid
        self.save(st)  # written before any money moves (LT1-S-2, S-8)
        try:
            self.ex.market_buy(spend, cid)
        except TraderError as e:
            self.log("BUY_UNCLEAR", client_id=cid, error=e)
        if not self._settle_buy(st, cid):
            return "flat; buy did not fill"
        held = self.ex.balances().get(f"{BASE}_free", Decimal(0))  # after the BTC fee
        return self._protect(st, held, f)

    def _settle_buy(self, st: dict[str, Any], cid: str) -> bool:
        """Ask Binance what the buy `cid` did; record its fill. True iff it bought."""
        try:
            o = self.ex.get_order(cid)
        except UnknownOrder:
            o = {"status": "UNKNOWN", "executedQty": "0", "cummulativeQuoteQty": "0"}
        qty, cost = Decimal(o["executedQty"]), Decimal(o["cummulativeQuoteQty"])
        if o["status"] in ("NEW", "PARTIALLY_FILLED", "PENDING_NEW"):
            raise TraderError(f"buy {cid} still {o['status']}; will settle next step")
        st.pop("pending_buy", None)
        if qty > 0:
            st["entry"] = str(cost / qty)
            self.log("BUY", client_id=cid, qty=qty, cost=cost, entry=st["entry"])
        self.save(st)
        return qty > 0

    def _protect(self, st: dict[str, Any], held: Decimal, f: dict[str, dict[str, Any]]) -> str:
        last = self.ex.price()
        entry = Decimal(st["entry"]) if "entry" in st else last
        e = exits(entry, held, f)
        why = problems(e, f, last)
        if not why:
            try:
                self.ex.oco_sell(e.qty, e.take, e.stop, uuid.uuid4().hex[:16])
                self.log("OCO", qty=e.qty, take=e.take, stop=e.stop, entry=entry)
                self.alert(f"Trader holds {e.qty} BTC @ {entry:.2f}; "
                           f"take profit {e.take}, stop {e.stop}.")  # fmt: skip
                return "protected"
            except TraderError as err:
                why = [f"OCO rejected: {err}"]
        return self._sell_all(held, f, last, "; ".join(why))  # LT1-S-1

    def _sell_all(self, held: Decimal, f: dict[str, dict[str, Any]], last: Decimal,
                  reason: str) -> str:  # fmt: skip
        qty = floor_to(held, f["LOT_SIZE"]["stepSize"])
        if qty * last < min_notional(f):
            self.alert(f"Trader: {held} BTC unprotected and below Binance's minimum to sell.")
            return "unprotected dust"
        cid = f"{SELL_ID}{uuid.uuid4().hex[:20]}"
        try:
            self.ex.market_sell(qty, cid)
        except TraderError as err:
            self.log("SELL_UNCLEAR", client_id=cid, error=err)
        try:
            o = self.ex.get_order(cid)
        except UnknownOrder:
            o = {"status": "UNKNOWN", "executedQty": "0"}
        done = o["status"] == "FILLED" and Decimal(o["executedQty"]) == qty
        self.log("SELL", client_id=cid, qty=qty, status=o["status"],
                 executed=o["executedQty"], reason=reason)  # fmt: skip
        if not done:  # LT1-S-7: next step finds the BTC and tries again
            self.alert(f"Trader: emergency sell of {qty} BTC is {o['status']} "
                       f"({reason}). Check Binance now.")  # fmt: skip
            return f"sell incomplete ({o['status']})"
        self.alert(f"Trader sold {qty} BTC at market: {reason}.")
        return "closed at market"


def telegram(token: str, chat: str) -> Any:
    def send(text: str) -> None:
        if not token:
            return
        data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
        try:
            urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data, timeout=15)
        except OSError as e:  # an alert failure never blocks trading
            print(f"telegram failed: {type(e).__name__}", file=sys.stderr)
    return send


def main() -> int:
    env = os.environ
    mode = env.get("MODE", "testnet")
    if mode not in URLS:
        raise TraderError("MODE must be testnet or live")
    os.umask(0o077)  # state and logs readable by the trader user only (LT1-S-10)
    ex = Binance(URLS[mode], env["BINANCE_API_KEY"], env["BINANCE_API_SECRET"])
    alert = telegram(env.get("TELEGRAM_TOKEN", ""), env.get("TELEGRAM_CHAT", ""))
    home = Path(env.get("TRADER_HOME", Path(__file__).parent))
    if sys.argv[1:] == ["status"]:
        go, close, sma = signal(ex.klines(SMA_HOURS + 2), int(time.time() * 1000))
        print(json.dumps({"mode": mode, "balances": {k: str(v) for k, v in ex.balances().items()},
                          "open_orders": ex.open_orders(), "buy_signal": go,
                          "close": str(close), "sma168": f"{sma:.2f}"}, indent=1))  # fmt: skip
        return 0
    bot = Bot(ex, home, Decimal(env["START_EQUITY"]), alert)
    try:
        print(f"[{mode}] {bot.step()}")
    except TraderError as e:
        bot.log("ERROR", error=e)
        alert(f"Trader error ({mode}): {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
