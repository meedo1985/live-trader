"""Small automatic USDT spot trader for the coins in COINS (default BTC;
owner's rule, 2026-11-03, several coins since the multi-coin change).

Rule: once per hour, the first coin in COINS order with no open trade whose
last closed hourly close is above its 168-hour simple average is market-bought
with 20% of free USDT, but only while BTC's last closed hourly close is above
its 1200-hour (50-day) average (owner, 2026-11-15) (at most one buy per hour, at most MAX_OPEN_TRADES open,
coins held at most 50% of the account), then one OCO sell is placed on
Binance at once: take profit +10% (LIMIT_MAKER) and stop -5% (STOP_LOSS, a
market stop). The exits live on the exchange, so the position stays protected
if this program or the server stops after they are placed.

This rule is NOT shown to make money. It only executes it.

Every step, in this order (Sol review LT1-S-1..8):
1. one process at a time (file lock);
2. finish an interrupted buy: its client order id is saved BEFORE the order
   is sent, and Binance is asked for that order if the reply was lost;
3. open orders (all symbols, read once): only this bot's own two OCO legs
   count as protection; any other order on a coin stops action on that coin
   (alert), and stops new trades everywhere;
4. for each coin on its own (COINS plus any coin the bot still holds): coins
   without exits are protected now, whatever STOP or the halt say; if valid
   exits cannot be placed they are sold at market and the sale verified; one
   coin's error never skips another coin's protection;
5. only then, and only when every coin is flat or already protected (no order
   sent this step) and fewer than MAX_OPEN_TRADES trades are open, may a NEW
   trade start on the first flat listed coin with a signal: not with a STOP
   file, not when halted,
   not below 80% of START_EQUITY, and only if the exits it would need pass
   Binance's filters after fees and rounding.

Testnet unless MODE=live. Standard library only.

Usage: python trader.py            (one hourly step; run it from a timer)
       python trader.py status     (print every coin: balance, price, signal; all open orders)
       python trader.py resume     (allow new trades again after a stop)
       python trader.py clear ID   (after checking Binance: forget order ID)
       python trader.py testnet-flatten       (testnet only: sell the pre-filled listed coins)
       python trader.py testnet-cycle [COIN]  (testnet only: buy -> exits -> cancel -> sell;
                                               every listed coin, or only COIN)
Anything else is refused. Run as the `trader` user, never as root.
"""

from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_UP, Decimal
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

QUOTE = "USDT"


class TraderError(Exception):
    pass

FRACTION = Decimal("0.20")  # of free USDT per trade
TAKE_PROFIT = Decimal("1.10")
STOP = Decimal("0.95")
SMA_HOURS = 168
GATE_HOURS = 1200  # BTC regime gate, owner decision 2026-11-15 (review/backtest-2026-11-15, rule A3)
HOUR_MS = 3_600_000
MAX_EXPOSURE = Decimal("0.50")  # coins held plus a new buy, of the whole account (S0 Q9a)
ENTRY_DEADLINE_S = 600  # a step slower than this buys nothing: the signal may be stale (plan 2.7)
HALT_AT = Decimal("0.80")  # of START_EQUITY
FEE_MARGIN = Decimal("0.002")  # commission headroom, taken in the bought coin (Binance spot is 0.1%)
NOTIONAL_MARGIN = Decimal("1.05")
TP_ID, SL_ID, BUY_ID, SELL_ID = "lt-tp-", "lt-sl-", "lt-buy-", "lt-sell-"
URLS = {"testnet": "https://testnet.binance.vision", "live": "https://api.binance.com"}


@dataclass(frozen=True)
class Market:
    """One USDT spot pair, e.g. symbol BTCUSDT with base BTC."""

    symbol: str
    base: str


COIN_OK = re.compile(r"^[A-Z0-9]{2,10}\Z")  # with it, every client id kind fits 36 characters


def market(base: str) -> Market:
    """The only way a Market is made: a malformed coin name is refused here,
    once, so no id check can fail later in the middle of protection (MC1-F-4)."""
    if not COIN_OK.match(base):
        raise TraderError(f"not a coin name: {base!r}")
    return Market(f"{base}{QUOTE}", base)


BTC = market("BTC")


ID_OK = re.compile(r"^[A-Za-z0-9_-]{1,36}\Z")  # self-imposed: the docs give no limit (S0 record 5.2)


def cid(prefix: str, base: str, n_hex: int) -> str:
    """A client order id that names its coin, e.g. lt-buy-ETH-<hex>; checked
    against the 36-character design limit before it is ever sent."""
    out = f"{prefix}{base}-{uuid.uuid4().hex[:n_hex]}"
    if not ID_OK.match(out):
        raise TraderError(f"client order id {out!r} too long or malformed")
    return out


def tag_base(client_id: str) -> str:
    """The coin an lt-tp-/lt-sl- leg was placed for. Legacy ids from before
    the multi-coin change (lt-tp-<hex>) were all BTCUSDT."""
    tag = client_id.split("-", 2)[2]
    return tag.split("-")[0] if "-" in tag else BTC.base


# --- configuration (multi-coin S3; S0 record decisions) ----------------------

MAX_COINS = 10
MAX_OPEN_CEILING = 3  # code ceiling on open trades, whatever the env file says (S0 Q2)
STABLE = frozenset({"USDT", "USDC", "FDUSD", "TUSD", "DAI", "USDP", "BUSD", "PYUSD", "USDE",
                    "USD1", "EUR", "EURI", "AEUR", "TRY", "BRL"})  # stablecoins and fiat (MC1-F-6)


@dataclass(frozen=True)
class Config:
    coins: tuple[str, ...]  # bases the bot may BUY, in buy order (S0 Q6)
    max_open: int


def load_config(env: Any) -> Config:
    """COINS (e.g. "BTC,ETH,SOL,XRP") and MAX_OPEN_TRADES from the env file.
    Unset means BTC and 1: an env file without these lines behaves exactly as
    before the multi-coin change. Anything doubtful is refused, never guessed."""
    if "COINS" in env and not env["COINS"].strip():
        raise TraderError("COINS is empty: remove the line for BTC only, or list coins (MC1-F-6)")
    raw = env.get("COINS", "").strip()
    coins = tuple(c.strip().upper() for c in raw.split(",")) if raw else (BTC.base,)
    if not 1 <= len(coins) <= MAX_COINS:
        raise TraderError(f"COINS: 1 to {MAX_COINS} coins, got {len(coins)}")
    bad = [c for c in coins if not COIN_OK.match(c)]
    if bad:
        raise TraderError(f"COINS: not a coin name: {bad} (use e.g. COINS=BTC,ETH)")
    if len(set(coins)) != len(coins):
        raise TraderError("COINS: a coin is listed twice")
    stable = [c for c in coins if c in STABLE]
    if stable:
        raise TraderError(f"COINS: {stable} is USDT or a stablecoin, not a coin to trade")
    pairs = [c for c in coins if c.endswith(QUOTE)]
    if pairs:
        raise TraderError(f"COINS: {pairs} look like pairs; list the coin only (e.g. BTC, not BTCUSDT)")
    if "MAX_OPEN_TRADES" in env and not env["MAX_OPEN_TRADES"].strip():
        raise TraderError("MAX_OPEN_TRADES is empty: remove the line for 1, or set 1 to 3")
    text = env.get("MAX_OPEN_TRADES", "1").strip()
    if not re.fullmatch(r"[0-9]{1,3}", text) or not 1 <= int(text) <= MAX_OPEN_CEILING:
        raise TraderError(f"MAX_OPEN_TRADES must be a whole number from 1 to {MAX_OPEN_CEILING}")
    return Config(coins, int(text))


def managed(coins: tuple[str, ...], st: dict[str, Any],
            orders: list[dict[str, Any]]) -> dict[str, bool]:  # fmt: skip
    """Every symbol the bot must look after, mapped to whether it may also BUY
    there. A symbol with a recorded trade, an unconfirmed order or an open
    order of this bot stays managed after its coin leaves COINS: it is then
    exit-only (protected, never bought), so no position is ever orphaned."""
    out = {market(c).symbol: True for c in coins}
    held = set(st.get("pos", {})) | {p["symbol"] for p in st.get("pending", [])}
    held |= {o.get("symbol") for o in orders if str(o.get("clientOrderId", "")).startswith("lt-")}
    for sym in sorted(str(s) for s in held):
        if pair(sym):  # e.g. ETHBTC is never ours: its orders stay foreign (MC1-F-8)
            out.setdefault(sym, False)
    return out


def pair(symbol: str) -> Market | None:
    """The Market of a USDT pair the bot could trade; None for any other symbol."""
    base = symbol[: -len(QUOTE)]
    return market(base) if symbol.endswith(QUOTE) and COIN_OK.match(base) else None


def tradable(f: dict[str, dict[str, Any]]) -> bool:
    """Binance takes orders on this pair now (not halted, not in a break)."""
    return f.get("SYMBOL", {}).get("status") == "TRADING"


def can_buy(f: dict[str, dict[str, Any]]) -> bool:
    """A new trade needs its OCO exits to be allowed too."""
    return tradable(f) and f["SYMBOL"].get("ocoAllowed") is True


STATE_V = 2


def migrate(st: dict[str, Any]) -> dict[str, Any]:
    """The state file in the current layout (v2), from either layout:
    v1 (BTC only): {"pending": [...], "entry": "...", "block": "..."}
    v2: {"v": 2, "pending": [{..., "symbol"}], "pos": {SYMBOL: {"entry"}}, "block"}.
    v1 was written only for BTCUSDT, so its entry and pending orders are
    BTCUSDT's. A newer layout is refused, never guessed at."""
    if not isinstance(st, dict):
        raise TraderError("state file is not a JSON object; check it and restore your manual copy")
    v = st.get("v", 1)
    if type(v) is not int or v not in (1, STATE_V):  # JSON true is not 1 (MC2-F-3)
        raise TraderError(f"state file layout {v!r} is not one this code knows; "
                          f"check the file and restore your manual copy")  # fmt: skip
    # Old (v1) code that runs on a v2 file keeps "v" and "pos" but writes its
    # own "entry" and symbol-less intents: those are BTCUSDT's and newer than
    # "pos", so they win whatever "v" says (MC1-F-2).
    out = {k: x for k, x in st.items() if k != "entry"}
    out["v"] = STATE_V
    out["pending"] = [{**p, "symbol": p.get("symbol", BTC.symbol)} for p in st.get("pending", [])]
    out["pos"] = dict(st.get("pos", {})) if v == STATE_V else {}
    if "entry" in st:
        out["pos"][BTC.symbol] = {"entry": st["entry"]}
    return out


def num(x: Decimal) -> str:
    """A Decimal as Binance accepts it: never exponent notation (LT10-F-10:
    str(Decimal("2E+1")) is "2E+1", format gives "20")."""
    return format(x, "f")


class UnknownOrder(TraderError):
    """Binance answered -2013: no such order (yet: a timed-out order may still
    appear, LT2-S-1)."""


class Ambiguous(TraderError):
    """The request's outcome is unknown: timeout, reset or HTTP 5xx (Binance:
    "the execution status is unknown")."""


PAUSED = "paused: open orders not placed by this bot"
PROTECTED = "protected trade open"  # an OCO already open and complete: no order this step
SETTLE_AFTER_S = 3600  # after an hour unconfirmed, the owner is asked to check
NOT_FINAL = ("NEW", "PARTIALLY_FILLED", "PENDING_NEW")  # the order may still execute
RECHECK_S = 3  # wait before asking Binance again about a just-sent buy
GET_TRIES, GET_RETRY_S = 3, 2  # a read that times out or gets a 5xx is asked again (LT10-F-1)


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
        """GETs are retried: they change nothing on Binance, and one failed read
        must not leave a fresh buy without exits for an hour (LT10-F-1).
        Orders and cancels are never retried here."""
        tries = GET_TRIES if method == "GET" else 1
        for n in range(1, tries + 1):
            try:
                return self._once(method, path, params, signed)
            except Ambiguous:
                if n == tries:
                    raise
                time.sleep(GET_RETRY_S)

    def _once(self, method: str, path: str, params: dict[str, Any], signed: bool) -> Any:
        body = self.query(params, signed)  # fresh timestamp on every try
        url = f"{self.base}{path}" + (f"?{body}" if method == "GET" else "")
        data = None if method == "GET" else body.encode()
        req = urllib.request.Request(url, data=data, method=method)
        if signed:
            req.add_header("X-MBX-APIKEY", self.key)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            try:
                text = e.read()[:300]
            except (OSError, ValueError, http.client.HTTPException) as e2:  # body lost: outcome unknown (LT10-F-2)
                raise Ambiguous(f"{method} {path}: HTTP {e.code}, body {type(e2).__name__}") from e
            if b'"code":-2013' in text:
                raise UnknownOrder(f"{path}: no such order") from e
            # -1006/-1007: Binance says the execution status is unknown (LT6-BN-1, LT6-F-6)
            unknown = e.code >= 500 or b'"code":-1006' in text or b'"code":-1007' in text
            kind = Ambiguous if unknown else TraderError
            raise kind(f"{method} {path}: HTTP {e.code} {text!r}") from e
        except (OSError, ValueError, http.client.HTTPException) as e:  # timeout, reset, cut reply: unknown
            # type only: Python's header check puts a malformed key in its text (AS-2)
            raise Ambiguous(f"{method} {path}: {type(e).__name__}") from e

    def klines(self, symbol: str, limit: int, end_ms: int | None = None) -> list[list[Any]]:
        q: dict[str, Any] = {"symbol": symbol, "interval": "1h", "limit": limit}
        if end_ms is not None:
            q["endTime"] = end_ms
        return self._call("GET", "/api/v3/klines", q, False)

    def filters(self, symbol: str) -> dict[str, dict[str, Any]]:
        y = self._call("GET", "/api/v3/exchangeInfo", {"symbol": symbol}, False)["symbols"][0]
        out = {f["filterType"]: f for f in y["filters"]}
        # not a Binance filter: the pair's own flags, read by tradable() and can_buy()
        out["SYMBOL"] = {"status": y.get("status"), "ocoAllowed": y.get("ocoAllowed")}
        return out

    def price(self, symbol: str) -> Decimal:
        return Decimal(self._call("GET", "/api/v3/ticker/price", {"symbol": symbol}, False)["price"])

    def prices(self) -> dict[str, Decimal]:
        """Last price of every symbol (weight 4): a delisted one is absent
        instead of failing the whole call (S0 record 5.2)."""
        return {p["symbol"]: Decimal(p["price"]) for p in self._call("GET", "/api/v3/ticker/price", {}, False)}

    def avg_price(self, symbol: str) -> Decimal:
        """The weighted average price the PERCENT_PRICE filters use."""
        return Decimal(self._call("GET", "/api/v3/avgPrice", {"symbol": symbol}, False)["price"])

    def cancel(self, symbol: str, client_id: str) -> Any:
        """Cancel one order; for an OCO leg Binance cancels the whole list."""
        return self._call("DELETE", "/api/v3/order",
                          {"symbol": symbol, "origClientOrderId": client_id}, True)  # fmt: skip

    def balances(self) -> dict[str, Decimal]:
        acct = self._call("GET", "/api/v3/account", {"omitZeroBalances": "true"}, True)
        out: dict[str, Decimal] = {}
        for b in acct["balances"]:
            out[b["asset"]] = Decimal(b["free"]) + Decimal(b["locked"])
            out[f"{b['asset']}_free"] = Decimal(b["free"])
        return out

    def open_orders(self, symbol: str | None = None) -> list[dict[str, Any]]:
        """One symbol's open orders, or every symbol's (weight 80): the step reads
        all, so an order on a coin the bot does not trade is seen too."""
        return self._call("GET", "/api/v3/openOrders", {"symbol": symbol} if symbol else {}, True)

    def get_order(self, symbol: str, client_id: str) -> dict[str, Any]:
        return self._call("GET", "/api/v3/order",
                          {"symbol": symbol, "origClientOrderId": client_id}, True)  # fmt: skip

    def market_buy(self, symbol: str, quote: Decimal, client_id: str) -> dict[str, Any]:
        return self._call("POST", "/api/v3/order", {
            "symbol": symbol, "side": "BUY", "type": "MARKET",
            "quoteOrderQty": num(quote), "newClientOrderId": client_id,
            "newOrderRespType": "FULL"}, True)  # fmt: skip

    def market_sell(self, symbol: str, qty: Decimal, client_id: str) -> dict[str, Any]:
        return self._call("POST", "/api/v3/order", {
            "symbol": symbol, "side": "SELL", "type": "MARKET", "quantity": num(qty),
            "newClientOrderId": client_id, "newOrderRespType": "FULL"}, True)  # fmt: skip

    def oco_sell(self, symbol: str, qty: Decimal, take: Decimal, stop: Decimal,
                 tag: str) -> dict[str, Any]:  # fmt: skip
        return self._call("POST", "/api/v3/orderList/oco", {
            "symbol": symbol, "side": "SELL", "quantity": num(qty),
            "listClientOrderId": f"lt-oco-{tag}",
            "aboveType": "LIMIT_MAKER", "abovePrice": num(take),
            "aboveClientOrderId": f"{TP_ID}{tag}",
            "belowType": "STOP_LOSS", "belowStopPrice": num(stop),
            "belowClientOrderId": f"{SL_ID}{tag}"}, True)  # fmt: skip


# --- pure logic (tested) -----------------------------------------------------


def floor_to(value: Decimal, step: str) -> Decimal:
    s = Decimal(step).normalize()
    return (value / s).to_integral_value(ROUND_DOWN) * s


def ceil_to(value: Decimal, step: str) -> Decimal:
    s = Decimal(step).normalize()
    return (value / s).to_integral_value(ROUND_UP) * s


def signal(klines: list[list[Any]], now_ms: int, n: int = SMA_HOURS) -> tuple[bool, Decimal, Decimal]:
    """Closed hourly candles only (close time < now). True iff the last close is
    above the mean of the last n closes."""
    closed = [k for k in klines if int(k[6]) < now_ms]
    if len(closed) < n:
        raise TraderError(f"only {len(closed)} closed candles, need {n}")
    age = now_ms - int(closed[-1][6])
    if age >= HOUR_MS:  # LT10-F-9: halted or stale data; never buy on an old close
        raise TraderError(f"newest closed candle is {age // 60000} min old")
    closes = [Decimal(k[4]) for k in closed[-n:]]
    sma = sum(closes, Decimal(0)) / n
    return closes[-1] > sma, closes[-1], sma


def btc_gate(ex: Binance, now_ms: int) -> tuple[bool, Decimal, Decimal]:
    """BTC's last closed hourly close vs its GATE_HOURS mean. Binance sends at most
    1000 candles per request, so two requests: the newest 1000 and the 1000 before
    (endTime is inclusive on open time: no overlap, no missing hour; BG1 measured).
    Callers pass PUBLIC: testnet keeps too little history for 1200 hours (BG1-F-1)."""
    new = ex.klines(BTC.symbol, 1000)
    if not new:
        raise TraderError("BTC gate: no candles")
    old = ex.klines(BTC.symbol, 1000, end_ms=int(new[0][0]) - 1)
    return signal(old + new, now_ms, GATE_HOURS)


PUBLIC = Binance(URLS["live"], "", "")  # unsigned market data only, in every mode; never sees a key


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


def problems(e: Exits, f: dict[str, dict[str, Any]], last: Decimal, avg: Decimal) -> list[str]:
    """Why Binance would reject this SELL OCO now (filters doc), [] if
    placeable. `last` is the last trade price (OCO price ordering), `avg` the
    weighted average price the PERCENT_PRICE filters use (LT2-S-7). Both legs
    have the same quantity, so the stop leg (the lower price) bounds the
    minimum notional and the take-profit leg the maximum."""
    out = []
    if not e.stop < last < e.take:
        out.append(f"price {last} not between stop {e.stop} and take {e.take}")
    lot = f["LOT_SIZE"]
    if e.qty <= 0 or e.qty < Decimal(lot.get("minQty", "0")):
        out.append(f"quantity {e.qty} below minQty")
    if Decimal(lot.get("maxQty", "0")) and e.qty > Decimal(lot["maxQty"]):
        out.append(f"quantity {e.qty} above maxQty")
    if e.qty * e.stop < min_notional(f) * NOTIONAL_MARGIN:
        out.append(f"stop leg {e.qty * e.stop:.2f} USDT too close to minimum order")
    cap = Decimal((f.get("NOTIONAL") or {}).get("maxNotional", "0"))
    if cap and e.qty * e.take > cap:
        out.append("take leg above maxNotional")
    pf = f["PRICE_FILTER"]
    for name, p in (("take", e.take), ("stop", e.stop)):
        lo, hi = Decimal(pf.get("minPrice", "0")), Decimal(pf.get("maxPrice", "0"))
        if (lo and p < lo) or (hi and p > hi):
            out.append(f"{name} {p} outside PRICE_FILTER")
    for name, up, down in (("PERCENT_PRICE_BY_SIDE", "askMultiplierUp", "askMultiplierDown"),
                           ("PERCENT_PRICE", "multiplierUp", "multiplierDown")):  # fmt: skip
        flt = f.get(name)
        if flt:
            if e.take > avg * Decimal(flt[up]):
                out.append(f"take above {name}")
            if e.stop < avg * Decimal(flt[down]):
                out.append(f"stop below {name}")
    return out


@dataclass(frozen=True)
class Orders:
    """One symbol's open orders, classified (LT1-S-4, LT2-S-2, S-4)."""

    foreign: list[dict[str, Any]]  # not placed by this bot
    ours: list[dict[str, Any]]  # this bot's OCO legs
    pair_qty: Decimal | None  # covered quantity iff `ours` is one complete SELL OCO


def classify(orders: list[dict[str, Any]]) -> Orders:
    # an exit leg is ours only on the symbol its id names (multi-coin S2)
    ours = [o for o in orders if str(o.get("clientOrderId", "")).startswith((TP_ID, SL_ID))
            and o.get("symbol") == f"{tag_base(o['clientOrderId'])}{QUOTE}"]  # fmt: skip
    foreign = [o for o in orders if o not in ours]
    complete = (
        len(ours) == 2
        and {o["type"] for o in ours} == {"LIMIT_MAKER", "STOP_LOSS"}
        and {o["side"] for o in ours} == {"SELL"}
        and ours[0]["orderListId"] == ours[1]["orderListId"] != -1
        and ours[0]["origQty"] == ours[1]["origQty"]
        and all(Decimal(o.get("executedQty", "0")) == 0 for o in ours)
        and len({o["clientOrderId"].split("-", 2)[2] for o in ours}) == 1  # one tag
    )
    return Orders(foreign, ours, Decimal(ours[0]["origQty"]) if complete else None)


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
    """One hourly step. When the outcome of an order is uncertain the bot never
    guesses: it keeps protecting what it holds and refuses NEW trades until
    Binance confirms the outcome or the owner clears it (LT3-S-2..6)."""

    def __init__(self, ex: Binance, home: Path, start_equity: Decimal, alert: Any,
                 cfg: Config = Config((BTC.base,), 1)) -> None:  # fmt: skip
        if start_equity <= 0:
            raise TraderError("START_EQUITY must be positive (LT1-S-12)")
        self.ex, self.home, self.start, self.alert, self.cfg = ex, home, start_equity, alert, cfg
        self.state_file = home / "state" / "state.json"
        self.log_file = home / "logs" / "trades.jsonl"

    def log(self, event: str, **data: Any) -> None:
        """Best effort: a log failure never stops protection (LT2-S-3)."""
        rec = {"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "event": event,
               **{k: num(v) if isinstance(v, Decimal) else str(v) for k, v in data.items()}}  # MC1-F-9
        print(json.dumps(rec))
        try:
            self.log_file.parent.mkdir(parents=True, exist_ok=True)
            with self.log_file.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec) + "\n")
        except OSError as e:
            print(f"log write failed: {e}", file=sys.stderr)

    def state(self) -> dict[str, Any]:
        """The state, always in the current layout. An older or mixed file is
        copied aside first, then saved in the new layout at once, so the file
        on disk is v2 after the first step (MC1-F-1). Step, resume and
        clear hold the step's lock; the summary reads it after the step,
        when the file is already v2 and nothing is written."""
        if not self.state_file.exists():
            return migrate({"v": STATE_V})
        text = self.state_file.read_text()
        raw = json.loads(text)
        st = migrate(raw)  # refuses a non-object or unknown file before anything is copied
        if st != raw:
            self._backup(text)
            self.save(st)
        return st

    def _backup(self, text: str) -> None:
        """state.v1.json is the first old file seen; a different later one
        (after a rollback and a second switch) gets its own dated copy, so the
        file to restore is never overwritten or skipped (MC1-F-3)."""
        first = self.state_file.with_name("state.v1.json")
        if any(p.read_text() == text for p in self.state_file.parent.glob("state.v1*.json")):
            return  # already copied: a save that keeps failing must not copy it every hour (MC2-F-2)
        if not first.exists():
            self._write(first, text)
        else:
            stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
            self._write(self.state_file.with_name(f"state.v1.{stamp}.json"), text)

    def save(self, s: dict[str, Any]) -> None:
        self._write(self.state_file, json.dumps(s))

    def _write(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as fh:  # fsync: no empty state after power loss (LT6-F-5)
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        tmp.replace(path)
        if hasattr(os, "O_DIRECTORY"):  # make the rename durable too (LT7-F-3); POSIX only
            fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)

    def step(self) -> str:
        with single_instance(self.home / "state" / "lock"):
            return self._step()

    # -- owner commands --------------------------------------------------------

    # Owner commands take the step's lock, so a running step cannot save over
    # their change (review 2026-11-07 finding 2).

    def resume(self) -> str:
        with single_instance(self.home / "state" / "lock"):
            st = self.state()
            was = st.pop("block", None)
            self.save(st)
        self.log("RESUME", was=was)
        return f"new trades allowed again (was: {was})"

    def clear(self, order_id: str) -> str:
        """The owner checked Binance and confirms order `order_id` needs no
        further tracking."""
        with single_instance(self.home / "state" / "lock"):
            st = self.state()
            kept = [p for p in st["pending"] if p["id"] != order_id]
            if len(kept) == len(st["pending"]):
                return f"no pending order {order_id}"
            st["pending"] = kept
            self.save(st)
        self.log("CLEARED", order=order_id)
        return f"cleared {order_id}"

    # -- the step --------------------------------------------------------------

    def _step(self) -> str:
        t0 = time.monotonic()
        st = self.state()
        for p in list(st["pending"]):  # 2: settle what can be settled
            self._settle(st, p)
        every = self.ex.open_orders()  # all symbols: an order on a coin not traded is seen too
        prices = self.ex.prices()
        bal = self.ex.balances()
        syms = managed(self.cfg.coins, st, every)
        mine = {p["id"] for p in st["pending"]}  # LT5-S-1: our own still-open market order
        out: dict[str, str | None] = {}
        fs: dict[str, dict[str, dict[str, Any]]] = {}
        errors: list[str] = []
        crash: Exception | None = None
        for m in filter(None, map(pair, syms)):  # 3-5 per coin: one coin's failure never skips another
            try:
                fs[m.symbol] = self.ex.filters(m.symbol)
                out[m.symbol] = self._guard(st, m, fs[m.symbol], [o for o in every if o.get("symbol") == m.symbol],
                                            prices.get(m.symbol), bal, mine)  # fmt: skip
            except TraderError as e:
                errors.append(f"{m.base}: {e}")
            except Exception as e:  # a bug: the other coins are still protected, then the crash alert (AS-1)
                crash = crash or e
        strays = sorted({str(o.get("symbol")) for o in every
                         if o.get("symbol") not in syms and o.get("clientOrderId") not in mine})  # fmt: skip
        paused = [s for s, r in out.items() if r == PAUSED] + strays
        if paused:  # one alert for all; those symbols get no action, the others are protected
            self.alert(f"Trader paused: open orders not placed by this bot ({', '.join(paused)}). "
                       f"Check Binance; no action taken there.")  # fmt: skip
        if crash:
            if errors:  # MC3-F-6: the crash alert names only the crash; keep the others in the log
                self.log("ERROR", error="; ".join(errors))
            raise crash
        if errors:
            raise TraderError("; ".join(errors))
        busy = {s: r for s, r in out.items() if r is not None}
        if strays:
            busy["other"] = f"{PAUSED} ({', '.join(strays)})"
        # 6: a new trade only when every coin is flat or protected by an OCO that was
        # already open (no order sent this step, so `bal` is still current) and fewer
        # than MAX_OPEN_TRADES trades are open (multi-coin S5)
        if all(r.endswith(PROTECTED) for r in busy.values()) and len(busy) < self.cfg.max_open:
            return self._maybe_enter(st, fs, prices, bal, len(busy), t0)
        if len(busy) == 1:
            return next(iter(busy.values()))
        return "; ".join(f"{s}: {r}" for s, r in busy.items())

    def _guard(self, st: dict[str, Any], m: Market, f: dict[str, dict[str, Any]],
               raw: list[dict[str, Any]], price: Decimal | None, bal: dict[str, Decimal],
               mine: set[str]) -> str | None:  # fmt: skip
        """Steps 3-5 for one coin, whatever STOP, the halt or `block` say. None
        means flat (no trade, nothing to do): a new trade may start."""
        orders = classify(raw)
        if any(o.get("clientOrderId") not in mine for o in orders.foreign):  # 3
            return PAUSED
        free = bal.get(f"{m.base}_free", Decimal(0))
        if price is None or not tradable(f):  # halted or delisted: Binance would refuse any order
            total = bal.get(m.base, Decimal(0))
            # nothing held here (no order, and dust or, without a price, no recorded
            # trade: MC3-F-1): this coin is simply not bought
            if not orders.ours and (total * price < min_notional(f) if price else m.symbol not in st["pos"]):
                return None
            if orders.pair_qty is not None:
                return f"{m.base} not trading now; {PROTECTED}"
            self.alert(f"Trader cannot protect {total} {m.base} now: {m.symbol} is not trading. Check Binance.")
            return f"{m.base} not trading now; no orders sent"
        step_size = Decimal(f["LOT_SIZE"]["stepSize"]).normalize()
        cancelled = False
        if orders.ours:  # 4: is the bot's OCO complete and covering everything?
            covered = orders.pair_qty or Decimal(0)
            extra = floor_to(free, str(step_size))
            whole = (free + covered) * price >= min_notional(f)
            if orders.pair_qty is not None and not (extra > 0 and whole):
                return PROTECTED
            why = ("incomplete or partly filled OCO" if orders.pair_qty is None
                   else f"{free} {m.base} not covered by the open OCO")  # fmt: skip
            self.log("CANCEL_OCO", symbol=m.symbol, reason=why)
            try:
                self.ex.cancel(m.symbol, orders.ours[0]["clientOrderId"])
            except TraderError as e:  # LT3-S-5: re-read instead of trusting the reply
                self.log("CANCEL_UNCLEAR", symbol=m.symbol, error=e)
            if classify(self.ex.open_orders(m.symbol)).ours:
                self.alert(f"Trader: could not cancel its {m.base} OCO to re-protect; next step retries.")
                return "cancel unresolved, retry next step"
            free = self.ex.balances().get(f"{m.base}_free", Decimal(0))
            cancelled = True
        if free * price >= min_notional(f):  # 5: coins without exits
            # a market order fills at once or never, so free coins were not taken
            # by any unconfirmed sell: protecting it is always safe
            return self._protect(st, m, free, f)
        if m.symbol in st["pos"] and not orders.ours:  # the last trade has closed
            self.log("CLOSED", symbol=m.symbol, entry=st["pos"].pop(m.symbol)["entry"], leftover=free)
            self.save(st)
            self.alert(f"Trader: {m.base} trade closed.")
        if cancelled:  # LT10-F-7: our cancel left only dust; no new trade this step
            return f"OCO cancelled, {free} {m.base} left below the minimum order"
        return None

    def _maybe_enter(self, st: dict[str, Any], fs: dict[str, dict[str, dict[str, Any]]],
                     prices: dict[str, Decimal], bal: dict[str, Decimal], n_open: int, t0: float) -> str:  # fmt: skip
        head = f"{n_open} of {self.cfg.max_open} trades open" if n_open else "flat"
        if st["pending"]:  # LT3-S-2: any uncertain order blocks new trades
            return f"{head}; waiting for {len(st['pending'])} unconfirmed order(s)"
        if st.get("block"):
            return f"{head}; new trades stopped: {st['block']} (run: trader.py resume)"
        if (self.home / "STOP").exists():
            return f"{head}; STOP file present, no new trades"
        # the whole account: USDT plus every coin the bot looks after, at its last price
        coins = [m for m in map(pair, fs) if m]
        unpriced = [m.base for m in coins if m.symbol not in prices and m.symbol in st["pos"]]  # dust: ignored
        if unpriced:  # MC3-F-1: counting it as 0 could set a false 80% halt
            return f"{head}; cannot value the account ({', '.join(unpriced)} has no price), no new trade"
        usdt = bal.get(QUOTE, Decimal(0))
        equity = usdt + sum((bal.get(m.base, Decimal(0)) * prices.get(m.symbol, Decimal(0)) for m in coins),
                            Decimal(0))  # fmt: skip
        if equity < self.start * HALT_AT:
            st["block"] = f"equity {equity:.2f} < {HALT_AT} x start {self.start}"
            self.save(st)
            self.log("HALT", equity=equity)
            self.alert(f"Trader stopped new trades: account {equity:.2f} USDT is below "
                       f"80% of {self.start}.")  # fmt: skip
            return st["block"]
        spend = floor_to(bal.get(f"{QUOTE}_free", Decimal(0)) * FRACTION, "0.01")
        if equity - usdt + spend > equity * MAX_EXPOSURE:  # a second, independent limit (plan 1)
            return f"{head}; coins {equity - usdt:.2f} + {spend} USDT would exceed 50% of {equity:.2f}"
        gate: tuple[bool, Decimal, Decimal] | None = None
        many = len(self.cfg.coins) > 1
        notes: list[str] = []
        errors: list[str] = []
        for base in self.cfg.coins:  # list order; the first coin that may trade is bought (S0 Q6)
            m = market(base)
            name = f"{base} " if many else ""
            f, price = fs[m.symbol], prices.get(m.symbol)
            if price is None or not can_buy(f):
                notes.append(f"{base} not trading")
                continue
            if self._holds(m, bal, price, f, st):
                continue  # a coin already in a trade is never bought again
            try:  # every read for this coin: an error skips this coin only (MC3-F-3), reported below
                kl = self.ex.klines(m.symbol, SMA_HOURS + 2)
                go, close, sma = signal(kl, int(time.time() * 1000))  # the clock after the reply
                if not go:
                    notes.append(f"{name}close {close} <= SMA168 {num(sma.quantize(close))}")
                    continue
                # LT1-S-3: a gate only; the real exits are checked again after the fill.
                # Whole lots are bought, then the fee: floor first, as the fill will (LT10-F-3),
                # and one lot fewer: the market buy fills at the ask, maybe above `price` (LT11-F-1)
                step = f["LOT_SIZE"]["stepSize"]
                guess = exits(price, (floor_to(spend / price, step) - Decimal(step)) * (1 - FEE_MARGIN), f)
                why = problems(guess, f, price, self.ex.avg_price(m.symbol))
            except TraderError as e:
                errors.append(f"{base}: {e}")
                continue
            if why:
                notes.append(f"{name}a {spend} USDT trade could not be protected: {'; '.join(why)}")
                continue
            if errors:
                self.alert(f"Trader skipped: {'; '.join(errors)}")
            if gate is None:  # read only when a coin would be bought (BG1-F-2); an error is raised, never silent
                gate = btc_gate(PUBLIC, int(time.time() * 1000))
            if not gate[0]:
                return (f"{head}; BTC close {gate[1]} <= SMA{GATE_HOURS} {num(gate[2].quantize(gate[1]))}, "
                        f"no new trade; equity {equity:.2f}")  # fmt: skip
            took = time.monotonic() - t0
            if took > ENTRY_DEADLINE_S:  # the signal and prices are too old to act on
                return f"{head}; step took {took:.0f}s, no new trade"
            return self._buy(st, m, f, price, spend)
        if errors:  # never silent: a coin that could not be checked is an error
            raise TraderError("; ".join(errors))
        return "; ".join([head, *notes, f"equity {equity:.2f}"])  # no empty part when every coin is held (MC3-F-7)

    @staticmethod
    def _holds(m: Market, bal: dict[str, Decimal], price: Decimal, f: dict[str, dict[str, Any]],
               st: dict[str, Any]) -> bool:  # fmt: skip
        """An open trade on this coin: recorded, or worth at least the minimum order."""
        return m.symbol in st["pos"] or bal.get(m.base, Decimal(0)) * price >= min_notional(f)

    def _buy(self, st: dict[str, Any], m: Market, f: dict[str, dict[str, Any]],
             price: Decimal, spend: Decimal) -> str:  # fmt: skip
        oid = cid(BUY_ID, m.base, 16)
        intent = {"kind": "buy", "id": oid, "at": int(time.time()), "symbol": m.symbol}
        st["pending"].append(intent)
        self.save(st)  # written before any money moves (LT1-S-2, S-8)
        try:
            o = self.ex.market_buy(m.symbol, spend, oid)
        except Ambiguous as e:
            self.log("BUY_UNCLEAR", client_id=oid, error=e)
            time.sleep(RECHECK_S)  # LT6-F-3: ask again now, not in an hour
            self._settle(st, intent)
            if m.symbol not in st["pos"] and intent not in st["pending"]:  # final, nothing filled (LT7-F-1)
                return "flat; buy did not fill"
            if m.symbol not in st["pos"]:
                self.alert(f"Trader: buy {oid} outcome unknown. New trades paused; "
                           f"any {m.base} it bought is protected next step.")  # fmt: skip
                return "flat; buy outcome unknown, checking again next step"
            return self._protect(st, m, self._held_after_fill(m, price, f), f)
        except TraderError as e:  # a definite rejection: no order exists
            self._done(st, intent, "REJECTED", Decimal(0), Decimal(0))
            self.log("BUY_REJECTED", client_id=oid, error=e)
            self.alert(f"Trader: buy rejected by Binance, nothing bought: {e}")  # LT10-F-8: e.g. key lacks Spot
            return "flat; buy rejected"
        if o["status"] in NOT_FINAL:  # LT4-S-2: keep it pending; settled next step
            self.log("BUY_NOT_FINAL", client_id=oid, status=o["status"])
            return f"buy {o['status']}, checking again next step"
        self._done(st, intent, o["status"], Decimal(o["executedQty"]),
                   Decimal(o["cummulativeQuoteQty"]))  # fmt: skip
        if m.symbol not in st["pos"]:
            return "flat; buy did not fill"
        return self._protect(st, m, self._held_after_fill(m, price, f), f)

    def _held_after_fill(self, m: Market, price: Decimal, f: dict[str, dict[str, Any]]) -> Decimal:
        """Free coins after the fill and its fee; read once more if the balance has
        not caught up with the fill yet (LT6-F-4, LT6-BN-4)."""
        held = self.ex.balances().get(f"{m.base}_free", Decimal(0))
        if held * price < min_notional(f):
            time.sleep(RECHECK_S)
            held = self.ex.balances().get(f"{m.base}_free", Decimal(0))
        return held

    def _done(self, st: dict[str, Any], intent: dict[str, Any], status: str,
              qty: Decimal, cost: Decimal) -> None:  # fmt: skip
        st["pending"] = [p for p in st["pending"] if p["id"] != intent["id"]]
        if intent["kind"] == "buy" and qty > 0:
            st["pos"][intent["symbol"]] = {"entry": str(cost / qty)}
        self.log("SETTLED", order=intent["id"], status=status, executed=qty)
        self.save(st)

    def _settle(self, st: dict[str, Any], intent: dict[str, Any]) -> None:
        """Record a pending order's outcome if Binance gives a final one. Every
        other answer keeps it pending (LT3-S-3, S-4); after an hour the owner
        is asked to check Binance and clear it."""
        try:
            o = self.ex.get_order(intent["symbol"], intent["id"])
        except TraderError as e:  # -2013, 429, 5xx, timeout: no final answer
            o = None
            self.log("UNCONFIRMED", order=intent["id"], error=e)
        if o is not None and o["status"] not in NOT_FINAL:
            self._done(st, intent, o["status"], Decimal(o["executedQty"]),
                       Decimal(o.get("cummulativeQuoteQty", "0")))  # fmt: skip
            return
        if o is not None and intent["kind"] == "oco":  # the OCO exists: it is open
            self._done(st, intent, o["status"], Decimal(0), Decimal(0))
            return
        if time.time() - intent["at"] > SETTLE_AFTER_S and not intent.get("asked"):
            intent["asked"] = True
            self.save(st)
            self.alert(f"Trader cannot confirm order {intent['id']} ({intent['kind']}). "
                       f"New trades are paused. Check Binance, then run: "
                       f"trader.py clear {intent['id']}")  # fmt: skip

    def _protect(self, st: dict[str, Any], m: Market, held: Decimal, f: dict[str, dict[str, Any]]) -> str:
        last = self.ex.price(m.symbol)
        pos = st["pos"].get(m.symbol)
        entry = Decimal(pos["entry"]) if pos else last
        # MC1-F-8: pos marks every coin this bot holds, so it stays managed (protected)
        # even after it leaves COINS; saved with the intent or the block below
        st["pos"].setdefault(m.symbol, {"entry": str(entry)})
        e = exits(entry, held, f)
        why = problems(e, f, last, self.ex.avg_price(m.symbol))
        for _ in range(2):  # LT3-S-5: one retry after an uncertain placement
            if why:
                break
            tag = cid("", m.base, 16)  # BASE-<hex>: lt-tp-BASE-<hex>, lt-sl-..., lt-oco-...
            intent = {"kind": "oco", "id": f"{TP_ID}{tag}", "at": int(time.time()), "symbol": m.symbol}
            st["pending"].append(intent)
            self.save(st)
            try:
                self.ex.oco_sell(m.symbol, e.qty, e.take, e.stop, tag)
            except Ambiguous as err:
                self.log("OCO_UNCLEAR", error=err)
                if classify(self.ex.open_orders(m.symbol)).pair_qty is not None:
                    self._done(st, intent, "NEW", Decimal(0), Decimal(0))
                    return "protected"
                continue  # not visible: the intent stays pending; try once more
            except TraderError as err:
                self._done(st, intent, "REJECTED", Decimal(0), Decimal(0))
                why = [f"OCO rejected: {err}"]
                break
            self._done(st, intent, "NEW", Decimal(0), Decimal(0))
            tick = Decimal(f["PRICE_FILTER"]["tickSize"]).normalize()  # MC1-F-9: the coin's own precision
            self.alert(f"Trader holds {num(e.qty)} {m.base} @ {num(entry.quantize(tick))}; "
                       f"take profit {num(e.take)}, stop {num(e.stop)}.")  # fmt: skip
            self.log("OCO", qty=e.qty, take=e.take, stop=e.stop, entry=entry)
            return "protected"
        if not why:
            self.alert(f"Trader: exits for {e.qty} {m.base} unconfirmed after two tries; "
                       f"checking next step. Look at Binance.")  # LT6-F-3  # fmt: skip
            return "protection outcome unknown, checking next step"
        st["block"] = f"protection failed: {'; '.join(why)}"  # LT3-S-6: no buy/sell loop
        self.save(st)
        return self._sell_all(st, m, held, f, last, "; ".join(why))  # LT1-S-1

    def _sell_all(self, st: dict[str, Any], m: Market, held: Decimal, f: dict[str, dict[str, Any]],
                  last: Decimal, reason: str) -> str:  # fmt: skip
        qty = floor_to(held, f["LOT_SIZE"]["stepSize"])
        if qty * last < min_notional(f):
            self.alert(f"Trader: {held} {m.base} unprotected and below Binance's minimum to sell.")
            return "unprotected dust"
        if any(p["kind"] == "sell" and p["symbol"] == m.symbol for p in st["pending"]):  # LT2-S-6, per coin
            self.alert(f"Trader: {held} {m.base} unprotected; an earlier sell is unconfirmed. "
                       f"Check Binance now.")  # fmt: skip
            return f"unprotected {m.base}; an earlier sell is still unresolved"
        oid = cid(SELL_ID, m.base, 16)
        intent = {"kind": "sell", "id": oid, "at": int(time.time()), "symbol": m.symbol}
        st["pending"].append(intent)
        self.save(st)
        try:
            o = self.ex.market_sell(m.symbol, qty, oid)
        except Ambiguous as err:
            self.log("SELL_UNCLEAR", client_id=oid, error=err)
            self.alert(f"Trader: emergency sell of {num(qty)} {m.base} unconfirmed ({reason}). "
                       f"Check Binance now.")  # fmt: skip
            return "sell outcome unknown"
        except TraderError as err:
            self._done(st, intent, "REJECTED", Decimal(0), Decimal(0))
            self.alert(f"Trader: emergency sell of {num(qty)} {m.base} REJECTED ({err}). Check Binance now.")
            return "sell rejected"
        if o["status"] not in NOT_FINAL:  # LT4-S-2: else it stays pending
            self._done(st, intent, o["status"], Decimal(o["executedQty"]), Decimal(0))
        self.log("SELL", client_id=oid, qty=qty, status=o["status"],
                 executed=o["executedQty"], reason=reason)  # fmt: skip
        if o["status"] != "FILLED" or Decimal(o["executedQty"]) != qty:  # LT1-S-7
            self.alert(f"Trader: emergency sell of {num(qty)} {m.base} is {o['status']} "
                       f"({reason}). Check Binance now.")  # fmt: skip
            return f"sell incomplete ({o['status']})"
        self.alert(f"Trader sold {num(qty)} {m.base} at market: {reason}. New trades stopped "
                   f"until you run: trader.py resume")  # fmt: skip
        return "closed at market"


def telegram(token: str, chat: str) -> Any:
    def send(text: str) -> None:
        if not token:
            return
        data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
        try:
            urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data, timeout=15)
        except Exception as e:  # an alert failure never blocks trading; InvalidURL text holds the token (LT6-SEC-1)
            print(f"telegram failed: {type(e).__name__}", file=sys.stderr)
    return send


def testnet_flatten(ex: Binance, mode: str, m: Market = BTC) -> int:
    """Testnet only: sell the coins the testnet account is pre-filled with, so
    the test starts like the real account (USDT only). Refused in live mode."""
    if mode != "testnet":
        print("refused: testnet-flatten works only with MODE=testnet")
        return 2
    f = ex.filters(m.symbol)
    qty = floor_to(ex.balances().get(f"{m.base}_free", Decimal(0)), f["LOT_SIZE"]["stepSize"])
    if qty <= 0 or qty * ex.price(m.symbol) < min_notional(f):  # Binance would refuse dust
        print(f"{m.base}: nothing to sell")
        return 0
    o = ex.market_sell(m.symbol, qty, cid(f"{SELL_ID}flatten-", m.base, 8))
    print(json.dumps({"coin": m.base, "sold": o.get("executedQty"), "status": o.get("status"),
                      "usdt": o.get("cummulativeQuoteQty")}))  # fmt: skip
    return 0 if o.get("status") == "FILLED" else 1  # MC4-F-8


def testnet_cycle(ex: Binance, mode: str, home: Path, alert: Any, m: Market = BTC) -> int:
    """Testnet only: one real buy -> OCO through the bot's own protection code,
    check the OCO on Binance, then cancel and sell. Refused in live mode."""
    if mode != "testnet":
        print("refused: testnet-cycle works only with MODE=testnet")
        return 2
    with single_instance(home / "state" / "lock"):  # never beside a real step
        if ex.open_orders(m.symbol):
            print(f"{m.base}: refused: open orders exist")
            return 2
        f = ex.filters(m.symbol)
        price = ex.price(m.symbol)
        ok = False
        try:  # LT7-F-4: whatever fails, leave no OCO and no coins behind
            o = ex.market_buy(m.symbol, Decimal("10.00"), cid(f"{BUY_ID}cycle-", m.base, 12))
            print(json.dumps({"buy": o["status"], "qty": o["executedQty"], "usdt": o["cummulativeQuoteQty"]}))
            if o["status"] == "FILLED":
                with tempfile.TemporaryDirectory() as tmp:  # the real state.json is never touched
                    bot = Bot(ex, Path(tmp), Decimal(1), lambda x: alert(f"[testnet-cycle] {x}"),
                              Config((m.base,), 1))
                    entry = Decimal(o["cummulativeQuoteQty"]) / Decimal(o["executedQty"])
                    st = migrate({"v": STATE_V, "pos": {m.symbol: {"entry": str(entry)}}})
                    result = bot._protect(st, m, bot._held_after_fill(m, price, f), f)
                seen = classify(ex.open_orders(m.symbol))
                print(json.dumps({"protect": result, "oco_on_binance_qty": str(seen.pair_qty)}))
                ok = result == "protected" and seen.pair_qty is not None
        finally:
            seen = classify(ex.open_orders(m.symbol))
            if seen.ours:
                ex.cancel(m.symbol, seen.ours[0]["clientOrderId"])
                time.sleep(RECHECK_S)  # let Binance unlock the coins before selling them
            ok = testnet_flatten(ex, mode, m) == 0 and ok  # MC5-F-2: a sale not FILLED is a failed cycle
            print(f"{m.base}: CYCLE OK" if ok else f"{m.base}: CYCLE FAILED", "- now run: trader.py status")
        return 0 if ok else 1


def each_coin(coins: Iterable[str], run: Callable[[Market], int]) -> int:
    """A testnet command for each coin: one coin's error is printed and the
    others still run (MC4-F-7); the exit code is the worst one."""
    code = 0
    for c in coins:
        try:
            code = max(code, run(market(c)))
        except TraderError as e:
            print(f"{c}: error: {e} (something may be left on Binance; run: trader.py status)")  # MC5-F-3
            code = max(code, 1)
    return code


def main() -> int:
    """Alerts are set up first, so every failure, start-up included, reaches
    the owner (AS-1): a TraderError exits 1, anything else is re-raised."""
    env = os.environ
    alert = telegram(env.get("TELEGRAM_TOKEN", ""), env.get("TELEGRAM_CHAT", ""))
    mode = env.get("MODE", "testnet")
    shown = mode if mode in URLS else "?"
    try:
        return _run(env, mode, alert)
    except TraderError as e:
        alert(f"Trader error ({shown}): {e}")
        return 1
    except Exception as e:  # any other crash; type only, no request text
        alert(f"Trader crashed ({shown}): {type(e).__name__}")
        raise


COMMANDS = ([], ["status"], ["testnet-flatten"], ["testnet-cycle"], ["resume"])
WITH_ARG = ("clear", "testnet-cycle")  # clear ID, testnet-cycle COIN


def _run(env: Any, mode: str, alert: Any) -> int:
    args = sys.argv[1:]
    if args not in COMMANDS and not (len(args) == 2 and args[0] in WITH_ARG):
        # LT10-F-4: a typo must never fall through to a real trading step
        print("unknown command; use: status | resume | clear ID | testnet-flatten | testnet-cycle [COIN]",
              file=sys.stderr)  # fmt: skip
        return 2
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        # LT10-F-5: root would leave state.json unreadable for the bot
        raise TraderError("do not run as root; use: sudo -u trader ... trader.py")
    if mode not in URLS:
        raise TraderError("MODE must be testnet or live")
    if mode == "live" and not (env.get("TELEGRAM_TOKEN") and env.get("TELEGRAM_CHAT")):
        # real money never runs silent: alerts were found unset on 2026-11-08
        raise TraderError("MODE=live needs TELEGRAM_TOKEN and TELEGRAM_CHAT in the env file")
    cfg = load_config(env)
    os.umask(0o077)  # state and logs readable by the trader user only (LT1-S-10)
    ex = Binance(URLS[mode], env["BINANCE_API_KEY"], env["BINANCE_API_SECRET"])
    home = Path(env.get("TRADER_HOME", Path(__file__).parent))
    if args == ["status"]:
        print(json.dumps(status(ex, mode, cfg, home), indent=1))
        return 0
    if args == ["testnet-flatten"]:
        return each_coin(cfg.coins, lambda m: testnet_flatten(ex, mode, m))
    if args[:1] == ["testnet-cycle"]:
        chosen = [a.upper() for a in args[1:]] or list(cfg.coins)
        if not set(chosen) <= set(cfg.coins):
            print(f"refused: {chosen[0]} is not in COINS ({','.join(cfg.coins)})")
            return 2
        return each_coin(chosen, lambda m: testnet_cycle(ex, mode, home, alert, m))
    bot = Bot(ex, home, Decimal(env["START_EQUITY"]), alert, cfg)
    if sys.argv[1:] == ["resume"]:
        print(bot.resume())
        return 0
    if len(sys.argv) == 3 and sys.argv[1] == "clear":
        print(bot.clear(sys.argv[2]))
        return 0
    try:
        result = bot.step()
        print(f"[{mode}] {result}")
    except TraderError as e:
        alert(f"Trader error ({mode}): {e}")  # before the log (LT2-S-3)
        bot.log("ERROR", error=e)
        return 1
    if time.gmtime().tm_hour in SUMMARY_HOURS_UTC:
        try:  # the state after the step: an exit-only coin is still listed (MC4-F-1)
            alert(summary(ex, mode, result, cfg, bot.state()))
        except Exception as e:  # a summary bug never fails a good step
            print(f"summary failed: {type(e).__name__}", file=sys.stderr)
            alert(f"Trader check ({mode}): alive, but the summary failed: {type(e).__name__}")  # MC5-F-5
    return 0


SUMMARY_HOURS_UTC = (6, 12, 18)  # owner: three "alive" messages a day (UTC; local time shifts with DST)


def plain(x: Any) -> str:
    """A Binance number for people: no trailing zeros, no exponent (MC1-F-9)."""
    return num(Decimal(x).normalize())


def status(ex: Binance, mode: str, cfg: Config, home: Path) -> dict[str, Any]:
    """What `trader.py status` prints: every coin the bot looks after (listed,
    recorded in the state or with an order of this bot) and the open orders
    of ALL symbols, so a foreign order anywhere is seen (MC3-F-5). Reads the
    state file without saving it: status takes no lock and changes nothing."""
    path = home / "state" / "state.json"
    st: dict[str, Any] = {}
    state_error = None
    try:  # a broken file must not hide balances and orders (MC4-F-2)
        st = migrate(json.loads(path.read_text())) if path.exists() else {}
        managed(cfg.coins, st, [])  # the shape the coin list needs, checked inside the try
    except Exception as e:  # MC5-F-4: any broken content, also valid JSON of the wrong shape
        state_error = f"{type(e).__name__}: {e}"
    every, prices, bal = ex.open_orders(), ex.prices(), ex.balances()
    try:
        go, close, sma = btc_gate(PUBLIC, int(time.time() * 1000))
        gate: dict[str, Any] = {"open": go, "close": plain(close), f"sma{GATE_HOURS}": plain(sma.quantize(close))}
    except Exception as e:  # BG1-F-5: status must survive anything
        gate = {"open": None, "error": f"{type(e).__name__}: {e}"}
    value = bal.get(QUOTE, Decimal(0))
    coins: dict[str, Any] = {}
    for sym, may_buy in managed(cfg.coins, st, every).items():
        m = market(sym[: -len(QUOTE)])  # managed() returns USDT pairs only
        held, price = bal.get(m.base, Decimal(0)), prices.get(m.symbol)
        row: dict[str, Any] = {"held": plain(held), "price": plain(price) if price else None, "may_buy": may_buy,
                               "trade_recorded": st.get("pos", {}).get(m.symbol)}  # MC4-F-3  # fmt: skip
        value += held * (price or 0)
        if may_buy:
            try:  # MC3-F-2: stale candles (a halt) must not hide balances and orders
                go, close, sma = signal(ex.klines(m.symbol, SMA_HOURS + 2), int(time.time() * 1000))
                row |= {"buy_signal": go, "close": plain(close), "sma168": plain(sma.quantize(close))}
            except TraderError as e:
                row |= {"buy_signal": None, "signal_error": str(e)}
        coins[m.base] = row
    return {"mode": mode, "state_file": str(path), "state_found": path.exists(), "state_error": state_error,
            "usdt": plain(bal.get(QUOTE, 0)), "account_value_usdt": f"{value:.2f}",
            "max_open_trades": cfg.max_open, "btc_gate": gate, "coins": coins, "pending": st.get("pending", []),
            "block": st.get("block"), "open_orders_all_symbols": every}  # fmt: skip


def summary(ex: Binance, mode: str, result: str, cfg: Config = Config((BTC.base,), 1),
            st: dict[str, Any] | None = None) -> str:  # fmt: skip
    """The thrice-daily "I am alive" message, one line per coin held. Never
    raises, whatever the error (MC4-F-10): a summary failure must not turn a
    good step into an error, and the hour still gets its message."""
    try:
        return _summary(ex, mode, result, cfg, st or {})
    except Exception as e:
        return f"Trader check ({mode}): alive. Last step: {result}. Balances unavailable: {type(e).__name__}"


def _summary(ex: Binance, mode: str, result: str, cfg: Config, st: dict[str, Any]) -> str:
    bal, prices, every = ex.balances(), ex.prices(), ex.open_orders()
    usdt = bal.get(QUOTE, Decimal(0))
    value, trades, leftovers = usdt, [], []
    dust = Decimal(5)  # shortcut: fixed ~min notional, alert text only; read NOTIONAL if it ever matters
    for sym in managed(cfg.coins, st, every):
        m = market(sym[: -len(QUOTE)])
        coin, price = bal.get(m.base, Decimal(0)), prices.get(m.symbol)
        orders = classify([o for o in every if o.get("symbol") == m.symbol])
        if price is None:
            if coin or orders.ours:
                trades.append(f"WARNING: {plain(coin)} {m.base} has no price now. Check Binance.")
            continue
        value += coin * price
        if orders.pair_qty is not None and (coin - orders.pair_qty) * price < dust:  # LT9-R-1: complete, covering
            legs = {o["type"]: o for o in orders.ours}
            trades.append(f"{m.base}: {plain(coin)} held, take profit {plain(legs['LIMIT_MAKER']['price'])}, "
                          f"stop {plain(legs['STOP_LOSS']['stopPrice'])}")  # fmt: skip
        elif orders.ours or coin * price >= dust:
            trades.append(f"WARNING: {plain(coin)} {m.base} held without complete exit orders. Check Binance.")
        elif coin > 0:  # owner decision Q8: leftovers are listed (MC4-F-6)
            leftovers.append(f"{plain(coin)} {m.base}")
    lines = [f"Trader check ({mode}): alive.", f"Last step: {result}",
             f"Account: {value:.2f} USDT ({usdt:.2f} USDT + coins)",
             f"Open trades: {len(trades)} of max {cfg.max_open}", *trades]  # fmt: skip
    if leftovers:
        lines.append(f"Small leftovers: {', '.join(leftovers)}")
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
