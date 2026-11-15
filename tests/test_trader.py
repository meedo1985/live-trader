"""Tests with a fake exchange: no network, no keys. Fault-injection cases
cover the Sol findings LT1-S-1..12, LT2-S-1..8 and LT3-S-1..6."""

from __future__ import annotations

import hashlib
import hmac
import http.client
import io
import json
import sys
import time
import urllib.error
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import trader as t  # noqa: E402

FILTERS = {
    "PRICE_FILTER": {"minPrice": "0.01", "maxPrice": "1000000", "tickSize": "0.01000000"},
    "LOT_SIZE": {"minQty": "0.00001", "maxQty": "9000", "stepSize": "0.00001000"},
    "NOTIONAL": {"minNotional": "5.00000000", "maxNotional": "9000000"},
    "PERCENT_PRICE_BY_SIDE": {"askMultiplierUp": "5", "askMultiplierDown": "0.2"},
    "SYMBOL": {"status": "TRADING", "ocoAllowed": True},  # the pair's flags, as Binance.filters() adds them
}
HOUR = 3_600_000


def candles(closes: list[float], now_ms: int) -> list[list[Any]]:
    # as Binance: close time = open + 1h - 1ms; the last candle is still open (closes
    # in the future), the one before it closed just now (LT10-F-9 checks its age)
    n = len(closes)
    return [[0, 0, 0, 0, str(c), 0, now_ms + (i - n + 2) * HOUR - 1] for i, c in enumerate(closes)]


class Fake:
    def __init__(self, usdt: str = "50", btc: str = "0", price: str = "100000", base: str = "BTC") -> None:
        self.base = base  # the one coin this fake trades; `btc` is its starting amount
        self.bal = {"USDT": Decimal(usdt), base: Decimal(btc)}
        self.locked = Decimal(0)
        self.p = Decimal(price)
        self.orders: list[dict[str, Any]] = []
        self.calls: list[tuple[Any, ...]] = []
        self.placed: dict[str, dict[str, Any]] = {}
        self.hidden: set[str] = set()  # placed but not yet visible to get_order
        self.closes = [90000.0] * 168 + [100000.0, 100500.0]  # above the average
        self.buy_fails = self.buy_lost = self.buy_hidden = self.oco_fails = False
        self.sell_partial = self.sell_lost = False
        self.reply_status = ""  # a non-final status in the order reply (LT4-S-2)
        self.symbols: set[str] = set()  # every symbol the bot asked about
        self.status = "TRADING"  # the pair's exchangeInfo status
        self.f: dict[str, Any] = FILTERS  # this pair's filters (MC3-F-4: XRP has its own step and tick)

    def see(self, symbol: str) -> None:
        self.symbols.add(symbol)
        assert symbol == f"{self.base}USDT", f"asked about {symbol}, trades {self.base}"

    def filters(self, symbol: str) -> dict[str, Any]:
        self.see(symbol)
        return {**self.f, "SYMBOL": {**self.f["SYMBOL"], "status": self.status}}

    def price(self, symbol: str) -> Decimal:
        self.see(symbol)
        return self.p

    def avg_price(self, symbol: str) -> Decimal:
        self.see(symbol)
        return self.p

    def balances(self) -> dict[str, Decimal]:
        return {"USDT": self.bal["USDT"], self.base: self.bal[self.base] + self.locked,
                "USDT_free": self.bal["USDT"], f"{self.base}_free": self.bal[self.base]}  # fmt: skip

    def open_orders(self, symbol: str | None = None) -> list[dict[str, Any]]:
        if symbol is not None:
            self.see(symbol)
        return [{"symbol": f"{self.base}USDT", **o} for o in self.orders]  # Binance always names it

    def prices(self) -> dict[str, Decimal]:
        return {f"{self.base}USDT": self.p}

    def klines(self, symbol: str, limit: int) -> list[list[Any]]:
        self.see(symbol)
        return candles(self.closes, int(time.time() * 1000))

    def get_order(self, symbol: str, cid: str) -> dict[str, Any]:
        self.see(symbol)
        if cid not in self.placed or cid in self.hidden:
            raise t.UnknownOrder(cid)
        return self.placed[cid]

    def market_buy(self, symbol: str, quote: Decimal, cid: str) -> dict[str, Any]:
        self.see(symbol)
        self.calls.append(("buy", quote))
        if self.buy_fails:
            raise t.TraderError("HTTP 400 rejected")
        qty = t.floor_to(quote / self.p, self.f["LOT_SIZE"]["stepSize"])
        self.bal["USDT"] -= qty * self.p
        self.bal[self.base] += qty * Decimal("0.999")  # 0.1% fee taken in BTC
        self.placed[cid] = {"status": "FILLED", "executedQty": str(qty),
                            "cummulativeQuoteQty": str(qty * self.p)}  # fmt: skip
        if self.buy_hidden:
            self.hidden.add(cid)
        if self.buy_lost or self.buy_hidden:
            raise t.Ambiguous("timeout")  # executed, reply lost
        return {**self.placed[cid], "status": self.reply_status or "FILLED"}

    def market_sell(self, symbol: str, qty: Decimal, cid: str) -> dict[str, Any]:
        self.see(symbol)
        self.calls.append(("sell", qty))
        done = qty / 2 if self.sell_partial else qty
        self.bal[self.base] -= done
        self.placed[cid] = {"status": "EXPIRED" if self.sell_partial else "FILLED",
                            "executedQty": str(done)}  # fmt: skip
        if self.sell_lost:
            self.hidden.add(cid)
            raise t.Ambiguous("timeout")
        return {**self.placed[cid], **({"status": self.reply_status} if self.reply_status else {})}

    def oco_sell(self, symbol: str, qty: Decimal, take: Decimal, stop: Decimal, tag: str) -> dict[str, Any]:
        self.see(symbol)
        self.calls.append(("oco", qty, take, stop))
        if self.oco_fails:
            raise t.TraderError("HTTP 400 Order would immediately match")
        self.bal[self.base] -= qty
        self.locked += qty
        self.orders = [{**self.leg("LIMIT_MAKER", t.TP_ID + tag, qty, symbol=symbol), "price": str(take)},
                       {**self.leg("STOP_LOSS", t.SL_ID + tag, qty, symbol=symbol), "stopPrice": str(stop)}]  # as openOrders shows them
        return {}

    @staticmethod
    def leg(kind: str, cid: str, qty: Decimal, executed: str = "0", symbol: str = "BTCUSDT") -> dict[str, Any]:
        return {"symbol": symbol, "type": kind, "side": "SELL", "orderListId": 7, "clientOrderId": cid,
                "origQty": str(qty), "executedQty": executed}  # fmt: skip

    def cancel(self, symbol: str, cid: str) -> Any:
        self.see(symbol)
        self.calls.append(("cancel", cid))
        if self.orders:  # Binance cancels the whole list; it locked the quantity once
            o = self.orders[0]
            rest = Decimal(o["origQty"]) - max(Decimal(x["executedQty"]) for x in self.orders)
            self.locked -= rest
            self.bal[self.base] += rest
        self.orders = []
        return {}


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(t, "RECHECK_S", 0)
    # the BTC gate is open unless a test says otherwise (its own tests are below)
    monkeypatch.setattr(t, "btc_gate", lambda ex, now: (True, Decimal(2), Decimal(1)))


def bot(tmp_path: Path, ex: Fake, start: str = "50") -> t.Bot:
    alerts: list[str] = []
    b = t.Bot(ex, tmp_path, Decimal(start), alerts.append)  # type: ignore[arg-type]
    b.alerts = alerts  # type: ignore[attr-defined]
    return b


def kinds(ex: Fake) -> list[str]:
    return [c[0] for c in ex.calls]


# --- pure pieces --------------------------------------------------------------


def test_signal_uses_only_closed_candles() -> None:
    now = 10**13
    go, close, sma = t.signal(candles([100.0] * 168 + [10**9], now), now)
    assert (go, close, sma) == (False, Decimal("100.0"), Decimal("100.0"))
    assert t.signal(candles([100.0] * 167 + [101.0, 50.0], now), now)[0] is True


def test_signal_refuses_short_history() -> None:
    with pytest.raises(t.TraderError):
        t.signal(candles([1.0] * 100, 10**13), 10**13)


def test_exits_never_risk_more_than_5_percent_or_take_more_than_10() -> None:
    entry = Decimal("100000.017")
    e = t.exits(entry, Decimal("0.000099991"), FILTERS)
    assert e.qty == Decimal("0.00009")
    assert entry * Decimal("0.95") <= e.stop < entry * Decimal("0.95") + Decimal("0.01")
    assert entry * Decimal("1.10") - Decimal("0.01") < e.take <= entry * Decimal("1.10")


def test_problems_lists_filter_violations() -> None:
    p = Decimal("100000")
    e = t.Exits(Decimal("0.0001"), Decimal("110000"), Decimal("95000"))
    assert t.problems(e, FILTERS, p, p) == []
    small = t.Exits(Decimal("0.00004"), Decimal("110000"), Decimal("95000"))
    assert any("minimum order" in x for x in t.problems(small, FILTERS, p, p))
    assert any("not between" in x for x in t.problems(e, FILTERS, Decimal("111000"), p))


def test_percent_price_uses_the_average_price_not_the_last() -> None:
    # Sol's example: last 100, average 105, askMultiplierDown 0.95 -> stop >= 99.75
    f = {**FILTERS, "PERCENT_PRICE_BY_SIDE": {"askMultiplierUp": "5", "askMultiplierDown": "0.95"}}
    e = t.Exits(Decimal("1"), Decimal("110"), Decimal("95"))
    assert any("PERCENT_PRICE_BY_SIDE" in x for x in t.problems(e, f, Decimal("100"), Decimal("105")))
    f2 = {**FILTERS, "PERCENT_PRICE": {"multiplierUp": "1.05", "multiplierDown": "0.5"}}
    assert any("take above PERCENT_PRICE" in x for x in t.problems(e, f2, Decimal("100"), Decimal("100")))


def test_signature_matches_binance_docs_example() -> None:
    secret = "NhqPtmdSJYdKjVHjA7PZj4Mge3R5YNiP1e3UZjInClVN65XAbvqqM6A7H5fATj0j"
    body = ("symbol=LTCBTC&side=BUY&type=LIMIT&timeInForce=GTC&quantity=1&price=0.1"
            "&recvWindow=5000&timestamp=1499827319559")
    sig = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    assert sig == "c8db56825ae71d6d79447849e617115f4a920fa2acdcab2b053c4b2838bd6b71"


def test_query_signs_exactly_what_it_sends(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(t.time, "time", lambda: 1499827319.559)
    q = t.Binance("x", "k", "secret").query({"symbol": "BTCUSDT", "side": "BUY"}, True)
    body, sig = q.rsplit("&signature=", 1)
    assert body == "symbol=BTCUSDT&side=BUY&timestamp=1499827319559&recvWindow=5000"
    assert sig == hmac.new(b"secret", body.encode(), hashlib.sha256).hexdigest()
    assert t.Binance("x", "k", "secret").query({"a": 1}, False) == "a=1"


class _Resp(io.BytesIO):
    def __enter__(self) -> _Resp:
        return self

    def __exit__(self, *a: object) -> None:
        pass


def test_call_places_params_and_maps_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    """LT2-S-8: GET in the URL, POST in the body with the key header; 4xx is a
    definite rejection, 5xx and network errors are ambiguous, -2013 unknown."""
    seen: list[Any] = []
    outcome: list[Any] = [None]

    def urlopen(req: Any, timeout: int) -> _Resp:
        seen.append(req)
        if outcome[0] is not None:
            raise outcome[0]
        return _Resp(b'{"ok": 1}')

    monkeypatch.setattr(t.urllib.request, "urlopen", urlopen)
    ex = t.Binance("https://h", "KEY", "s")
    ex._call("GET", "/a", {"x": 1}, False)
    assert seen[-1].full_url == "https://h/a?x=1" and seen[-1].data is None
    ex._call("POST", "/b", {"y": 2}, True)
    assert seen[-1].full_url == "https://h/b" and seen[-1].data.startswith(b"y=2&timestamp=")
    assert seen[-1].get_header("X-mbx-apikey") == "KEY"

    def http(code: int, body: bytes) -> urllib.error.HTTPError:
        return urllib.error.HTTPError("u", code, "m", {}, io.BytesIO(body))  # type: ignore[arg-type]

    for error, kind in ((http(400, b'{"code":-1013}'), t.TraderError),
                        (http(400, b'{"code":-2013,"msg":"x"}'), t.UnknownOrder),
                        (http(503, b"busy"), t.Ambiguous),
                        (http(400, b'{"code":-1007,"msg":"Timeout"}'), t.Ambiguous),  # LT6-BN-1
                        (http(400, b'{"code":-1006}'), t.Ambiguous),
                        (TimeoutError("slow"), t.Ambiguous)):  # fmt: skip
        outcome[0] = error
        with pytest.raises(kind) as caught:
            ex._call("POST", "/c", {}, True)
        if kind is t.TraderError:
            assert not isinstance(caught.value, (t.Ambiguous, t.UnknownOrder))


def test_start_equity_must_be_positive(tmp_path: Path) -> None:
    with pytest.raises(t.TraderError):
        bot(tmp_path, Fake(), start="0")


# --- the normal path ----------------------------------------------------------


def test_buy_spends_20_percent_then_protects_with_oco(tmp_path: Path) -> None:
    ex = Fake()
    b = bot(tmp_path, ex)
    assert b.step() == "protected"
    assert ex.calls[0] == ("buy", Decimal("10.00"))
    kind, qty, take, stop = ex.calls[1]
    assert kind == "oco" and qty <= Decimal("0.0001") * Decimal("0.999")
    assert (take, stop) == (Decimal("110000.00"), Decimal("95000.00"))
    assert "pending_buy" not in b.state()


def test_no_second_trade_while_protected(tmp_path: Path) -> None:
    ex = Fake()
    b = bot(tmp_path, ex)
    b.step()
    n = len(ex.calls)
    assert b.step() == "protected trade open"
    assert len(ex.calls) == n


def test_no_buy_below_average(tmp_path: Path) -> None:
    ex = Fake()
    ex.closes = [100000.0] * 168 + [90000.0, 90000.0]
    assert bot(tmp_path, ex).step().startswith("flat; close")
    assert ex.calls == []


def test_closed_trade_clears_entry(tmp_path: Path) -> None:
    ex = Fake()
    ex.closes = [100000.0] * 170
    b = bot(tmp_path, ex)
    b.save({"entry": "100000"})
    b.step()
    assert b.state()["pos"] == {}


# --- LT1-S-1, S-7: protection fails -> verified market sell -------------------


def test_rejected_oco_sells_at_market_and_verifies(tmp_path: Path) -> None:
    ex = Fake()
    ex.oco_fails = True
    assert bot(tmp_path, ex).step() == "closed at market"
    assert kinds(ex) == ["buy", "oco", "sell"]


def test_incomplete_sell_is_reported_and_retried_next_step(tmp_path: Path) -> None:
    ex = Fake(usdt="40", btc="0.0002", price="94000")  # already past the stop
    ex.sell_partial = True  # half sells; the other half (~9.4 USDT) is still sellable
    b = bot(tmp_path, ex, start="40")
    b.save({"entry": "100000"})
    assert b.step() == "sell incomplete (EXPIRED)"
    assert any("Check Binance" in a for a in b.alerts)  # type: ignore[attr-defined]
    ex.sell_partial = False
    assert b.step() == "closed at market"


# --- LT1-S-2, LT2-S-1: buy outcome unknown --------------------------------------












# --- LT1-S-3: protection must be placeable before buying ----------------------


def test_no_buy_when_the_exits_would_be_below_minimums(tmp_path: Path) -> None:
    ex = Fake(usdt="28")
    out = bot(tmp_path, ex, start="28").step()
    assert out.startswith("flat; a 5.60 USDT trade could not be protected")
    assert ex.calls == []


# --- LT1-S-4, LT2-S-2, S-4: only a complete, covering OCO is protection --------


def test_foreign_open_order_pauses_without_action(tmp_path: Path) -> None:
    ex = Fake()
    ex.orders = [{"type": "LIMIT", "side": "BUY", "orderListId": -1, "clientOrderId": "web_1",
                  "origQty": "1", "executedQty": "0"}]  # fmt: skip
    assert bot(tmp_path, ex).step().startswith("paused: open orders not placed by this bot")
    assert ex.calls == []


def test_partly_filled_take_profit_is_cancelled_and_rest_protected(tmp_path: Path) -> None:
    """LT2-S-2: one leg partly filled, the other gone: cancel, protect the rest."""
    ex = Fake(usdt="40")
    ex.orders = [Fake.leg("LIMIT_MAKER", "lt-tp-a", Decimal("0.0002"), executed="0.00008")]
    ex.locked = Decimal("0.00012")
    b = bot(tmp_path, ex, start="40")
    b.save({"entry": "100000"})
    assert b.step() == "protected"
    assert kinds(ex) == ["cancel", "oco"]
    assert ex.calls[1][1] == Decimal("0.00012")


def test_uncovered_btc_beside_an_oco_is_re_protected_in_full(tmp_path: Path) -> None:
    """LT2-S-4: a deposit beside an open OCO is not left without exits."""
    ex = Fake()
    b = bot(tmp_path, ex)
    b.step()  # bought and protected
    ex.bal["BTC"] += Decimal("0.0001")  # about 10 USDT arrives
    ex.calls.clear()
    assert b.step() == "protected"
    assert kinds(ex) == ["cancel", "oco"]
    assert ex.calls[1][1] >= Decimal("0.00019")


# --- LT1-S-5: STOP and halt never block protecting existing BTC ---------------


def test_stop_file_still_protects_unprotected_btc(tmp_path: Path) -> None:
    (tmp_path / "STOP").touch()
    ex = Fake(usdt="40", btc="0.0001")
    b = bot(tmp_path, ex, start="40")
    b.save({"entry": "100000"})
    assert b.step() == "protected"


def test_stop_file_blocks_new_trades(tmp_path: Path) -> None:
    (tmp_path / "STOP").touch()
    ex = Fake()
    assert "STOP" in bot(tmp_path, ex).step()
    assert ex.calls == []




# --- LT1-S-6, S-8, LT2-S-3: lock, state before money, logging never blocks -----


@pytest.mark.skipif(sys.platform == "win32", reason="fcntl lock is Linux-only")
def test_second_concurrent_step_is_refused(tmp_path: Path) -> None:
    with t.single_instance(tmp_path / "state" / "lock"):
        with pytest.raises(t.TraderError, match="another step"):
            bot(tmp_path, Fake()).step()


def test_unwritable_state_means_no_buy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ex = Fake()
    b = bot(tmp_path, ex)

    def fail(s: dict[str, Any]) -> None:
        raise OSError("read-only")

    monkeypatch.setattr(b, "save", fail)
    with pytest.raises(OSError):
        b.step()
    assert ex.calls == []


def test_unwritable_log_does_not_stop_protection(tmp_path: Path) -> None:
    ex = Fake()
    b = bot(tmp_path, ex)
    (tmp_path / "logs").write_text("not a directory")  # every log write fails
    assert b.step() == "protected"
    assert kinds(ex) == ["buy", "oco"]


# --- LT2-S-6: an ambiguous emergency sell is settled before another ------------


# --- LT2-S-1, LT3-S-2..4: uncertain orders block new trades, never protection --


def pending(kind: str, oid: str, age: int = 0) -> dict[str, Any]:
    return {"kind": kind, "id": oid, "at": int(time.time()) - age}


def test_lost_buy_reply_is_settled_and_protected_at_once(tmp_path: Path) -> None:
    """LT6-F-3: the buy is asked about again within the step, not an hour later."""
    ex = Fake()
    ex.buy_lost = True
    b = bot(tmp_path, ex)
    assert b.step() == "protected"  # Binance shows the fill: entry recorded, protected
    assert kinds(ex) == ["buy", "oco"]
    assert Decimal(b.state()["pos"]["BTCUSDT"]["entry"]) == Decimal("100000")
    assert b.state()["pending"] == []


def test_ambiguous_buy_not_yet_visible_blocks_new_buys(tmp_path: Path) -> None:
    ex = Fake()
    ex.buy_hidden = True
    b = bot(tmp_path, ex)
    assert b.step() == "flat; buy outcome unknown, checking again next step"
    assert any("outcome unknown" in a for a in b.alerts)  # type: ignore[attr-defined]  # LT6-F-3
    assert b.step() == "protected"  # its BTC arrived: protected at the current price
    assert len(b.state()["pending"]) == 1  # the buy is still unconfirmed
    ex.hidden.clear()
    assert b.step() == "protected trade open"
    assert b.state()["pending"] == []
    assert kinds(ex).count("buy") == 1


def test_crash_after_submit_unknown_order_stays_pending_until_owner_clears(tmp_path: Path) -> None:
    """LT3-S-3: a submitted intent with no visible order is never cleared by
    itself; after an hour the owner is asked; `clear` removes it."""
    ex = Fake()
    b = bot(tmp_path, ex)
    b.save({"pending": [pending("buy", "lt-buy-gone")]})
    assert b.step() == "flat; waiting for 1 unconfirmed order(s)"
    assert ex.calls == []
    b.save({"pending": [pending("buy", "lt-buy-gone", age=3700)]})
    b.step()
    assert any("trader.py clear lt-buy-gone" in a for a in b.alerts)  # type: ignore[attr-defined]
    assert b.clear("lt-buy-gone") == "cleared lt-buy-gone"
    assert b.step() == "protected"  # a normal new trade
    assert kinds(ex) == ["buy", "oco"]


def test_pending_buy_from_a_crash_is_settled_before_anything_else(tmp_path: Path) -> None:
    ex = Fake()
    b = bot(tmp_path, ex)
    ex.market_buy("BTCUSDT", Decimal("10.00"), "lt-buy-crashed")  # executed; process then died
    ex.calls.clear()
    b.save({"pending": [pending("buy", "lt-buy-crashed")]})
    assert b.step() == "protected"
    assert kinds(ex) == ["oco"]
    assert Decimal(b.state()["pos"]["BTCUSDT"]["entry"]) == Decimal("100000")


def test_rejected_buy_clears_pending_and_stays_flat(tmp_path: Path) -> None:
    ex = Fake()
    ex.buy_fails = True
    b = bot(tmp_path, ex)
    assert b.step() == "flat; buy rejected"
    assert b.state()["pending"] == []
    assert any("rejected" in a for a in b.alerts)  # type: ignore[attr-defined]  # LT10-F-8


def test_gets_are_retried_orders_are_not(monkeypatch: pytest.MonkeyPatch) -> None:
    """LT10-F-1/F-2: a read that fails once is asked again; a cut reply or an
    unreadable error body is ambiguous, never a crash; POST is sent once."""
    monkeypatch.setattr(t, "GET_RETRY_S", 0)
    sent: list[str] = []
    fails: list[Exception] = []

    def urlopen(req: Any, timeout: int) -> _Resp:
        sent.append(req.get_method())
        if fails:
            raise fails.pop(0)
        return _Resp(b'{"ok": 1}')

    monkeypatch.setattr(t.urllib.request, "urlopen", urlopen)
    ex = t.Binance("https://h", "KEY", "s")
    fails[:] = [TimeoutError("slow"), http.client.IncompleteRead(b"")]
    assert ex._call("GET", "/a", {}, True) == {"ok": 1} and sent == ["GET"] * 3
    sent.clear()
    fails[:] = [http.client.IncompleteRead(b"")]
    with pytest.raises(t.Ambiguous):
        ex._call("POST", "/b", {}, True)
    assert sent == ["POST"]

    class BadBody(io.BytesIO):
        def read(self, *a: Any) -> bytes:
            raise TimeoutError("body")

    fails[:] = [urllib.error.HTTPError("u", 400, "m", {}, BadBody())]  # type: ignore[arg-type]
    with pytest.raises(t.Ambiguous):
        ex._call("POST", "/c", {}, True)
    fails[:] = [TimeoutError("x")] * 3
    with pytest.raises(t.Ambiguous):
        ex._call("GET", "/d", {}, False)


def test_gate_floors_to_whole_lots_like_the_fill(tmp_path: Path) -> None:
    """LT10-F-3: 6.50 USDT at 76,000 buys 0.00008 BTC; after fee and rounding the
    stop leg is ~5.05 USDT, below the 5.25 the exits need, so no buy is sent."""
    ex = Fake(usdt="32.5", price="76000")
    b = bot(tmp_path, ex, start="32.5")
    assert "could not be protected" in b.step()
    assert ex.calls == []


@pytest.mark.parametrize("args", [["stauts"], ["clear"], ["--help"], ["resume", "x"]])
def test_unknown_command_never_trades(monkeypatch: pytest.MonkeyPatch, args: list[str]) -> None:
    """LT10-F-4: refused before any env or exchange is touched."""
    monkeypatch.setattr(sys, "argv", ["trader.py", *args])
    assert t._run({}, "live", print) == 2


def test_root_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """LT10-F-5: run as root, state.json would become unreadable for the bot."""
    monkeypatch.setattr(sys, "argv", ["trader.py", "resume"])
    monkeypatch.setattr(t.os, "geteuid", lambda: 0, raising=False)
    with pytest.raises(t.TraderError, match="root"):
        t._run({}, "live", print)


def test_unresolved_sell_blocks_a_new_buy(tmp_path: Path) -> None:
    """LT3-S-2: no new buy while an earlier sell may still execute."""
    ex = Fake()
    b = bot(tmp_path, ex)
    b.save({"pending": [pending("sell", "lt-sell-x")]})
    assert b.step() == "flat; waiting for 1 unconfirmed order(s)"
    assert ex.calls == []


def test_query_errors_do_not_stop_protection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """LT3-S-4: a 429 on the pending-order query still lets BTC be protected."""
    ex = Fake(usdt="40", btc="0.0001")

    def limited(symbol: str, cid: str) -> dict[str, Any]:
        raise t.TraderError("HTTP 429 too many requests")

    monkeypatch.setattr(ex, "get_order", limited)
    b = bot(tmp_path, ex, start="40")
    b.save({"pending": [pending("buy", "lt-buy-x")], "entry": "100000"})
    assert b.step() == "protected"
    assert len(b.state()["pending"]) == 1


def test_halt_below_80_percent_stays_but_still_protects(tmp_path: Path) -> None:
    ex = Fake(usdt="39.99")
    b = bot(tmp_path, ex)
    assert b.step().startswith("equity")
    ex.bal["USDT"] = Decimal("100")
    assert "new trades stopped" in b.step()
    ex.bal["BTC"] = Decimal("0.0001")
    b.save({**b.state(), "pos": {"BTCUSDT": {"entry": "100000"}}})
    assert b.step() == "protected"
    assert kinds(ex) == ["oco"]


# --- LT3-S-1: coverage against total BTC ---------------------------------------


def test_small_btc_beside_an_oco_is_added_to_the_protection(tmp_path: Path) -> None:
    ex = Fake()
    b = bot(tmp_path, ex)
    b.step()  # bought ~0.0000999 and protected 0.00009
    ex.bal["BTC"] += Decimal("0.00004")  # about 4 USDT: alone below the minimum
    ex.calls.clear()
    assert b.step() == "protected"
    assert kinds(ex) == ["cancel", "oco"]
    assert ex.calls[1][1] == Decimal("0.00013")


def test_rounding_dust_beside_an_oco_is_left_alone(tmp_path: Path) -> None:
    ex = Fake()
    b = bot(tmp_path, ex)
    b.step()  # leaves ~0.0000099 BTC below one lot step
    ex.calls.clear()
    assert b.step() == "protected trade open"
    assert ex.calls == []


# --- LT3-S-5: uncertain OCO placement or cancel --------------------------------


def test_ambiguous_oco_not_visible_is_retried_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ex = Fake()
    real = ex.oco_sell
    tries: list[int] = []

    def flaky(symbol: str, qty: Decimal, take: Decimal, stop: Decimal, tag: str) -> dict[str, Any]:
        tries.append(1)
        if len(tries) == 1:
            raise t.Ambiguous("503")  # not accepted
        return real(symbol, qty, take, stop, tag)

    monkeypatch.setattr(ex, "oco_sell", flaky)
    b = bot(tmp_path, ex)
    assert b.step() == "protected"
    assert len(tries) == 2
    assert len(b.state()["pending"]) == 1  # the first, never-visible attempt


def test_ambiguous_oco_that_was_accepted_counts_as_protected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ex = Fake()
    real = ex.oco_sell

    def accepted_reply_lost(symbol: str, qty: Decimal, take: Decimal, stop: Decimal, tag: str) -> dict[str, Any]:
        real(symbol, qty, take, stop, tag)
        raise t.Ambiguous("timeout")

    monkeypatch.setattr(ex, "oco_sell", accepted_reply_lost)
    b = bot(tmp_path, ex)
    assert b.step() == "protected"
    assert kinds(ex) == ["buy", "oco"]
    assert b.state()["pending"] == []


def test_cancel_with_lost_reply_still_reprotects(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ex = Fake()
    b = bot(tmp_path, ex)
    b.step()
    ex.bal["BTC"] += Decimal("0.0001")
    real = ex.cancel

    def lost(symbol: str, cid: str) -> Any:
        real(symbol, cid)
        raise t.Ambiguous("timeout")

    monkeypatch.setattr(ex, "cancel", lost)
    assert b.step() == "protected"


# --- LT3-S-6: a forced liquidation stops new trades until the owner resumes -----


def test_forced_sell_stops_new_trades_until_resume(tmp_path: Path) -> None:
    ex = Fake()
    ex.oco_fails = True
    b = bot(tmp_path, ex)
    assert b.step() == "closed at market"
    ex.oco_fails = False
    assert "new trades stopped: protection failed" in b.step()
    assert kinds(ex) == ["buy", "oco", "sell"]  # no second buy
    b.resume()
    assert b.step() == "protected"
    assert kinds(ex).count("buy") == 2


# --- LT2-S-6: an ambiguous emergency sell is settled before another ------------


def test_ambiguous_sell_is_not_repeated_while_unresolved(tmp_path: Path) -> None:
    ex = Fake(usdt="40", btc="0.0002", price="94000")
    ex.sell_lost = True
    ex.sell_partial = True  # half sold; Binance does not show the order yet
    b = bot(tmp_path, ex, start="40")
    b.save({"entry": "100000"})
    assert b.step() == "sell outcome unknown"
    assert b.step() == "unprotected BTC; an earlier sell is still unresolved"
    assert kinds(ex).count("sell") == 1
    ex.hidden.clear()  # Binance now shows the EXPIRED half sale
    ex.sell_lost = ex.sell_partial = False
    assert b.step() == "closed at market"
    assert kinds(ex).count("sell") == 2


# --- testnet-flatten ------------------------------------------------------------


def test_testnet_flatten_refuses_live_mode() -> None:
    ex = Fake(btc="1")
    assert t.testnet_flatten(ex, "live") == 2  # type: ignore[arg-type]
    assert ex.calls == []


def test_testnet_flatten_sells_all_free_btc() -> None:
    ex = Fake(btc="1.000001234")
    assert t.testnet_flatten(ex, "testnet") == 0  # type: ignore[arg-type]
    assert ex.calls == [("sell", Decimal("1.00000"))]


# --- LT4 repairs --------------------------------------------------------------


def test_non_final_buy_reply_stays_pending_and_blocks_a_second_buy(tmp_path: Path) -> None:
    """LT4-S-2: a NEW reply keeps the buy pending; the next step settles it, no 2nd buy."""
    ex = Fake(usdt="100")
    ex.reply_status = "NEW"
    b = bot(tmp_path, ex)
    assert b.step() == "buy NEW, checking again next step"
    assert [p["kind"] for p in b.state()["pending"]] == ["buy"]
    ex.reply_status = ""
    assert b.step() == "protected"  # settled as FILLED by query, then protected
    assert kinds(ex) == ["buy", "oco"]


def test_non_final_sell_reply_stays_pending(tmp_path: Path) -> None:
    """LT4-S-2: an emergency sell reported PARTIALLY_FILLED is not cleared."""
    ex = Fake(btc="0.0001")
    ex.reply_status = "PARTIALLY_FILLED"
    b = bot(tmp_path, ex)
    b._sell_all(b.state(), t.BTC, Decimal("0.0001"), ex.filters("BTCUSDT"), ex.p, "test")
    assert [p["kind"] for p in b.state()["pending"]] == ["sell"]


def test_own_open_partial_buy_does_not_stop_protection(tmp_path: Path) -> None:
    """LT5-S-1: a pending buy still open (PARTIALLY_FILLED) is ours, not foreign:
    the filled BTC is protected and no second buy is made."""
    ex = Fake(usdt="40", btc="0.0001")
    ex.placed["lt-buy-open"] = {"status": "PARTIALLY_FILLED", "executedQty": "0.0001",
                                "cummulativeQuoteQty": "10"}  # fmt: skip
    ex.orders = [{"type": "MARKET", "side": "BUY", "orderListId": -1, "clientOrderId": "lt-buy-open",
                  "origQty": "0.0002", "executedQty": "0.0001"}]  # fmt: skip
    b = bot(tmp_path, ex)
    b.save({"pending": [pending("buy", "lt-buy-open")]})
    assert b.step() == "protected"
    assert kinds(ex) == ["oco"]
    assert [p["id"] for p in b.state()["pending"]] == ["lt-buy-open"]


def test_unknown_open_buy_id_still_pauses(tmp_path: Path) -> None:
    """LT5-S-1: only ids the bot is waiting for are exempt."""
    ex = Fake(btc="0.0001")
    ex.orders = [{"type": "MARKET", "side": "BUY", "orderListId": -1, "clientOrderId": "lt-buy-other",
                  "origQty": "0.0002", "executedQty": "0"}]  # fmt: skip
    assert bot(tmp_path, ex).step().startswith("paused: open orders not placed by this bot")


# --- review 2026-11-07: crash alert, owner commands take the lock -------------


def test_any_crash_is_alerted_then_raised(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Finding 1: a non-TraderError crash still sends an alert (type only)."""
    alerts: list[str] = []
    monkeypatch.setenv("MODE", "testnet")
    monkeypatch.setenv("BINANCE_API_KEY", "k")
    monkeypatch.setenv("BINANCE_API_SECRET", "s")
    monkeypatch.setenv("START_EQUITY", "50")
    monkeypatch.setenv("TRADER_HOME", str(tmp_path))
    monkeypatch.setattr(t, "telegram", lambda token, chat: alerts.append)
    monkeypatch.setattr(sys, "argv", ["trader.py"])

    def boom(self: t.Bot) -> str:
        raise KeyError("status")

    monkeypatch.setattr(t.Bot, "step", boom)
    with pytest.raises(KeyError):
        t.main()
    assert alerts == ["Trader crashed (testnet): KeyError"]


@pytest.mark.skipif(sys.platform == "win32", reason="fcntl lock is Linux-only")
def test_owner_commands_wait_for_a_running_step(tmp_path: Path) -> None:
    """Finding 2: clear and resume refuse while a step holds the lock, so the
    step cannot save over them; nothing is changed."""
    b = bot(tmp_path, Fake())
    b.save({"pending": [pending("buy", "lt-buy-x")], "block": "test"})
    with t.single_instance(tmp_path / "state" / "lock"):
        with pytest.raises(t.TraderError, match="another step"):
            b.clear("lt-buy-x")
        with pytest.raises(t.TraderError, match="another step"):
            b.resume()
    assert b.state()["pending"] and b.state()["block"] == "test"
    assert b.clear("lt-buy-x") == "cleared lt-buy-x"
    assert "was: test" in b.resume()


# --- Astra AS-1, AS-2: start-up failures alerted; no key in error text -------


def _env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, **extra: str) -> list[str]:
    alerts: list[str] = []
    for k, v in {"MODE": "testnet", "BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s",
                 "START_EQUITY": "50", "TRADER_HOME": str(tmp_path), **extra}.items():  # fmt: skip
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(t, "telegram", lambda token, chat: alerts.append)
    monkeypatch.setattr(sys, "argv", ["trader.py"])
    return alerts


def test_startup_failures_are_alerted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    alerts = _env(monkeypatch, tmp_path)
    monkeypatch.delenv("START_EQUITY")
    with pytest.raises(KeyError):
        t.main()
    assert alerts == ["Trader crashed (testnet): KeyError"]
    alerts = _env(monkeypatch, tmp_path, START_EQUITY="abc")
    with pytest.raises(ArithmeticError):  # decimal.InvalidOperation
        t.main()
    assert alerts == ["Trader crashed (testnet): InvalidOperation"]
    alerts = _env(monkeypatch, tmp_path, START_EQUITY="0")
    assert t.main() == 1 and alerts[0].startswith("Trader error (testnet): START_EQUITY")
    alerts = _env(monkeypatch, tmp_path, MODE="prod")
    assert t.main() == 1 and alerts == ["Trader error (?): MODE must be testnet or live"]


def test_malformed_key_never_reaches_the_error_text() -> None:
    """AS-2: Python's header check quotes the bad value; we keep only its type."""
    ex = t.Binance("http://127.0.0.1:9", "abc\nSENTINEL-KEY", "s")
    with pytest.raises(t.Ambiguous) as err:
        ex.balances()
    assert "SENTINEL-KEY" not in str(err.value)


# --- LT6 (final pre-live check) -------------------------------------------------


def test_never_visible_oco_alerts_the_owner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ex = Fake()

    def lost(symbol: str, qty: Decimal, take: Decimal, stop: Decimal, tag: str) -> dict[str, Any]:
        raise t.Ambiguous("503")

    monkeypatch.setattr(ex, "oco_sell", lost)
    b = bot(tmp_path, ex)
    assert b.step() == "protection outcome unknown, checking next step"
    assert any("unconfirmed after two tries" in a for a in b.alerts)  # type: ignore[attr-defined]


def test_lagging_balance_after_fill_is_read_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """LT6-F-4: a balance that has not caught up with the fill is read once more."""
    ex = Fake()
    real = ex.balances
    reads: list[int] = []

    def lagging() -> dict[str, Decimal]:
        reads.append(1)
        b = real()
        return {**b, "BTC_free": Decimal(0)} if len(reads) == 2 else b  # the read right after the fill

    monkeypatch.setattr(ex, "balances", lagging)
    b = bot(tmp_path, ex)
    assert b.step() == "protected"
    assert "block" not in b.state()


def test_state_save_survives_reload(tmp_path: Path) -> None:
    b = bot(tmp_path, Fake())
    b.save({"v": 2, "pending": [], "pos": {"BTCUSDT": {"entry": "1"}}})
    assert b.state() == {"v": 2, "pending": [], "pos": {"BTCUSDT": {"entry": "1"}}}


def test_telegram_failure_never_raises_or_shows_the_token(monkeypatch: pytest.MonkeyPatch,
                                                          capsys: pytest.CaptureFixture[str]) -> None:
    def bad(*a: Any, **k: Any) -> None:
        raise http.client.InvalidURL("bad url https://api.telegram.org/botSECRET x/sendMessage")

    monkeypatch.setattr(t.urllib.request, "urlopen", bad)
    t.telegram("SECRET x", "1")("hi")  # LT6-SEC-1: a space in the token makes the URL invalid
    assert "SECRET" not in capsys.readouterr().err


def test_testnet_cycle_refuses_live(tmp_path: Path) -> None:
    ex = Fake()
    assert t.testnet_cycle(ex, "live", tmp_path, print) == 2  # type: ignore[arg-type]
    assert ex.calls == []


def test_testnet_cycle_buys_protects_checks_and_flattens(tmp_path: Path) -> None:
    ex = Fake()
    alerts: list[str] = []
    assert t.testnet_cycle(ex, "testnet", tmp_path, alerts.append) == 0  # type: ignore[arg-type]
    assert kinds(ex) == ["buy", "oco", "cancel", "sell"]
    assert ex.orders == [] and not (tmp_path / "state" / "state.json").exists()
    assert alerts and alerts[0].startswith("[testnet-cycle]")


def test_unclear_buy_that_did_not_fill_is_not_reported_as_unknown(tmp_path: Path,
                                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    """LT7-F-1: a final no-fill answer is not an 'unknown outcome' alert."""
    ex = Fake()

    def expired(symbol: str, quote: Decimal, cid: str) -> dict[str, Any]:
        ex.placed[cid] = {"status": "EXPIRED", "executedQty": "0", "cummulativeQuoteQty": "0"}
        raise t.Ambiguous("timeout")

    monkeypatch.setattr(ex, "market_buy", expired)
    b = bot(tmp_path, ex)
    assert b.step() == "flat; buy did not fill"
    assert b.state()["pending"] == [] and b.alerts == []  # type: ignore[attr-defined]


def test_testnet_cycle_leaves_nothing_behind_on_a_crash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """LT7-F-4: an error after the buy still cancels and sells."""
    ex = Fake()

    def boom(*a: Any) -> dict[str, Any]:
        raise RuntimeError("crash")

    monkeypatch.setattr(ex, "oco_sell", boom)
    with pytest.raises(RuntimeError):
        t.testnet_cycle(ex, "testnet", tmp_path, print)  # type: ignore[arg-type]
    assert ex.bal["BTC"] < Decimal("0.00001") and ex.orders == []  # only sub-step fee dust


def test_live_mode_refuses_to_run_without_telegram(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["trader.py"])
    env = {"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s", "START_EQUITY": "50"}
    with pytest.raises(t.TraderError, match="TELEGRAM"):
        t._run(env, "live", print)
    with pytest.raises(t.TraderError, match="TELEGRAM"):
        t._run({**env, "TELEGRAM_TOKEN": "x"}, "live", print)


def test_summary_flat_protected_and_unprotected() -> None:
    ex = Fake()
    s = t.summary(ex, "live", "flat; close 1 <= SMA168 2")  # type: ignore[arg-type]
    assert "alive" in s and "50.00 USDT" in s and "Open trades: 0 of max 1" in s
    ex.orders = [{**Fake.leg("LIMIT_MAKER", t.TP_ID + "a", Decimal("0.0001")), "price": "110000"},
                 {**Fake.leg("STOP_LOSS", t.SL_ID + "a", Decimal("0.0001")), "stopPrice": "95000"}]
    assert "BTC: 0 held, take profit 110000, stop 95000" in t.summary(ex, "live", "protected trade open")  # type: ignore[arg-type]
    ex.orders = []
    ex.bal["BTC"] = Decimal("0.0001")
    assert "WARNING" in t.summary(ex, "live", "x")  # type: ignore[arg-type]
    ex.orders = [Fake.leg("LIMIT_MAKER", t.TP_ID + "a", Decimal("0.0001"))]  # a lone leg (LT9-R-1)
    assert "WARNING" in t.summary(ex, "live", "x")  # type: ignore[arg-type]
    ex.orders = []
    ex.bal["BTC"] = Decimal("0.00002")  # 2 USDT of dust
    s = t.summary(ex, "live", "x")  # type: ignore[arg-type]
    assert "Open trades: 0 of max 1" in s and "Small leftovers: 0.00002 BTC" in s


def test_summary_never_raises() -> None:
    ex = Fake()

    def down() -> dict[str, Decimal]:
        raise t.Ambiguous("timeout")

    ex.balances = down  # type: ignore[method-assign]
    assert "Balances unavailable: Ambiguous" in t.summary(ex, "live", "x")  # type: ignore[arg-type]


def _run_at(hour: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[int, list[str]]:
    ex = Fake()
    alerts: list[str] = []
    monkeypatch.setattr(t, "Binance", lambda *a: ex)
    monkeypatch.setattr(t.sys, "argv", ["trader.py"])
    monkeypatch.setattr(t.time, "gmtime", lambda *a: time.struct_time((2026, 11, 8, hour, 2, 0, 6, 312, 0)))
    env = {"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s", "START_EQUITY": "50", "TRADER_HOME": str(tmp_path)}
    return t._run(env, "testnet", alerts.append), alerts


def test_summary_sent_only_at_summary_hours(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """LT9-R-3: the hour gate."""
    code, alerts = _run_at(12, tmp_path / "a", monkeypatch)
    assert code == 0 and any(a.startswith("Trader check (testnet): alive.") for a in alerts)
    code, alerts = _run_at(13, tmp_path / "b", monkeypatch)
    assert code == 0 and not any("alive" in a for a in alerts)


def test_summary_bug_never_fails_a_good_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*a: Any) -> str:
        raise KeyError("price")

    monkeypatch.setattr(t, "summary", broken)
    code, alerts = _run_at(6, tmp_path, monkeypatch)
    assert code == 0 and alerts[-1] == "Trader check (testnet): alive, but the summary failed: KeyError"  # MC5-F-5


# --- multi-coin S1: the symbol is passed through, behaviour unchanged ----------


def test_num_never_uses_exponent_notation() -> None:
    """LT10-F-10: steps like "10" turn 20 into 2E+1 with str()."""
    assert str(t.floor_to(Decimal("25"), "10")) == "2E+1"
    assert t.num(t.floor_to(Decimal("25"), "10")) == "20"
    assert t.num(Decimal("0.00001000")) == "0.00001000"
    assert t.num(Decimal("1E-7")) == "0.0000001"


def test_order_params_never_use_exponent_notation(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[dict[str, Any]] = []
    ex = t.Binance("https://h", "k", "s")
    monkeypatch.setattr(ex, "_call", lambda m, path, params, signed: sent.append(params) or {})
    ex.market_sell("XRPUSDT", t.floor_to(Decimal("25"), "10"), "id1")
    ex.market_buy("XRPUSDT", Decimal("1E+1"), "id2")
    ex.oco_sell("XRPUSDT", Decimal("2E+1"), Decimal("1E+1"), Decimal("5E-1"), "tag")
    values = [str(v) for p in sent for v in p.values()]
    assert not any("E" in v for v in values if v[:1].isdigit()), values
    assert {p["symbol"] for p in sent} == {"XRPUSDT"}


def test_bot_asks_only_about_its_own_symbol(tmp_path: Path) -> None:
    ex = Fake()
    b = bot(tmp_path, ex)
    assert b.step() == "protected"
    assert ex.symbols == {"BTCUSDT"}


def test_alerts_name_the_coin(tmp_path: Path) -> None:
    ex = Fake(base="ETH")
    alerts: list[str] = []
    b = t.Bot(ex, tmp_path, Decimal(50), alerts.append, t.Config(("ETH",), 1))  # type: ignore[arg-type]
    assert b.step() == "protected"
    assert ex.symbols == {"ETHUSDT"}
    assert alerts and " ETH @ " in alerts[0] and "BTC" not in alerts[0]
    s = t.summary(ex, "testnet", "x", t.Config(("ETH",), 1))  # type: ignore[arg-type]
    assert "ETH: " in s and "take profit" in s and "BTC" not in s


# --- multi-coin S2: state v2, migration, ids with the coin ---------------------


def v1_files() -> list[dict[str, Any]]:
    return [
        {"pending": []},
        {"pending": [], "entry": "76100.09"},
        {"pending": [{"kind": "buy", "id": "lt-buy-abc", "at": 1}]},
        {"pending": [{"kind": "oco", "id": "lt-tp-abc", "at": 1, "asked": True}], "entry": "1"},
        {"pending": [{"kind": "sell", "id": "lt-sell-abc", "at": 1}], "entry": "1", "block": "protection failed: x"},
    ]


@pytest.mark.parametrize("old", v1_files())
def test_migrate_v1_keeps_everything_as_btcusdt(old: dict[str, Any]) -> None:
    new = t.migrate(old)
    assert new["v"] == 2
    assert new["pending"] == [{**p, "symbol": "BTCUSDT"} for p in old["pending"]]
    assert new["pos"] == ({"BTCUSDT": {"entry": old["entry"]}} if "entry" in old else {})
    assert new.get("block") == old.get("block")
    assert "entry" not in new
    assert t.migrate(new) == new  # idempotent
    assert t.migrate(json_roundtrip(new)) == new


def json_roundtrip(d: dict[str, Any]) -> dict[str, Any]:
    return json.loads(json.dumps(d))


def test_unknown_state_layout_is_refused(tmp_path: Path) -> None:
    for v in (3, "2", None):
        with pytest.raises(t.TraderError, match="layout"):
            t.migrate({"v": v, "pending": []})
    b = bot(tmp_path, Fake())
    b.save({"v": 3, "pending": []})
    with pytest.raises(t.TraderError):
        b.step()


def test_v1_file_is_backed_up_once_then_saved_as_v2(tmp_path: Path) -> None:
    ex = Fake(usdt="40", btc="0.0001")
    b = bot(tmp_path, ex, start="40")
    old = '{"pending": [], "entry": "100000"}'
    (tmp_path / "state").mkdir()
    b.state_file.write_text(old)
    assert b.step() == "protected"
    backup = tmp_path / "state" / "state.v1.json"
    assert backup.read_text() == old
    saved = json.loads(b.state_file.read_text())
    assert saved["v"] == 2 and saved["pos"] == {"BTCUSDT": {"entry": "100000"}}
    b.state_file.write_text('{"pending": []}')  # another v1 file never overwrites the first backup
    b.state()
    assert backup.read_text() == old


def test_legacy_open_trade_survives_the_switch(tmp_path: Path) -> None:
    """S0 record section 4: the open testnet trade (v1 state, legacy lt-tp-<hex>
    legs) is still protected after the switch: no cancel, no new OCO."""
    ex = Fake(usdt="40")
    qty = Decimal("0.0001")
    ex.locked = qty
    ex.orders = [{**Fake.leg("LIMIT_MAKER", "lt-tp-0123456789abcdef", qty), "price": "110000"},
                 {**Fake.leg("STOP_LOSS", "lt-sl-0123456789abcdef", qty), "stopPrice": "95000"}]
    b = bot(tmp_path, ex, start="40")
    (tmp_path / "state").mkdir()
    b.state_file.write_text('{"pending": [], "entry": "100000"}')
    assert b.step() == "protected trade open"
    assert ex.calls == []
    assert b.state()["pos"] == {"BTCUSDT": {"entry": "100000"}}


def test_legacy_pending_buy_is_settled_on_btcusdt(tmp_path: Path) -> None:
    ex = Fake()
    b = bot(tmp_path, ex)
    ex.market_buy("BTCUSDT", Decimal("10.00"), "lt-buy-0123456789abcdef0123")
    ex.calls.clear()
    b.save({"pending": [pending("buy", "lt-buy-0123456789abcdef0123")]})  # v1, no symbol
    assert b.step() == "protected"
    assert b.state()["pending"] == []


def test_new_ids_name_the_coin_and_fit_36_characters(tmp_path: Path) -> None:
    ex = Fake()
    b = bot(tmp_path, ex)
    b.step()
    ids = [o["clientOrderId"] for o in ex.orders] + list(ex.placed)
    assert ids and all(i.startswith(("lt-buy-BTC-", "lt-tp-BTC-", "lt-sl-BTC-")) for i in ids), ids
    for prefix, n in ((t.BUY_ID, 16), (t.SELL_ID, 16), (t.TP_ID, 16), ("lt-oco-", 16),
                      (t.BUY_ID + "cycle-", 12), (t.SELL_ID + "flatten-", 8)):
        assert len(t.cid(prefix, "ABCDEFGHIJ", n)) <= 36  # a 10-character coin, the longest allowed
    with pytest.raises(t.TraderError):
        t.cid(t.BUY_ID, "ABCDEFGHIJK", 20)


def test_exit_leg_on_another_symbol_is_foreign() -> None:
    qty = Decimal("1")
    good = [Fake.leg("LIMIT_MAKER", "lt-tp-ETH-ab", qty, symbol="ETHUSDT"),
            Fake.leg("STOP_LOSS", "lt-sl-ETH-ab", qty, symbol="ETHUSDT")]
    assert t.classify(good).pair_qty == qty and not t.classify(good).foreign
    wrong = [Fake.leg("LIMIT_MAKER", "lt-tp-ETH-ab", qty, symbol="SOLUSDT"),
             Fake.leg("STOP_LOSS", "lt-sl-ETH-ab", qty, symbol="SOLUSDT")]
    assert t.classify(wrong).ours == [] and len(t.classify(wrong).foreign) == 2
    legacy_elsewhere = [Fake.leg("LIMIT_MAKER", "lt-tp-abc", qty, symbol="ETHUSDT")]
    assert t.classify(legacy_elsewhere).foreign  # legacy ids were BTCUSDT only



# --- multi-coin S3: configuration ------------------------------------------------


def test_config_default_is_today_btc_only() -> None:
    assert t.load_config({}) == t.Config(("BTC",), 1)
    assert t.load_config({"COINS": "btc, eth,SOL ,XRP", "MAX_OPEN_TRADES": "3"}) == \
        t.Config(("BTC", "ETH", "SOL", "XRP"), 3)


@pytest.mark.parametrize("env, why", [
    ({"COINS": "BTC,"}, "not a coin"),
    ({"COINS": "BTC;ETH"}, "not a coin"),
    ({"COINS": "BTCUSDT2LONG"}, "not a coin"),
    ({"COINS": "B"}, "not a coin"),
    ({"COINS": "BTC,ETH,BTC"}, "twice"),
    ({"COINS": "BTC,USDC"}, "stablecoin"),
    ({"COINS": "USDT"}, "stablecoin"),
    ({"COINS": ",".join(f"C{i:02d}" for i in range(11))}, "1 to 10"),
    ({"MAX_OPEN_TRADES": "4"}, "MAX_OPEN_TRADES"),
    ({"MAX_OPEN_TRADES": "0"}, "MAX_OPEN_TRADES"),
    ({"MAX_OPEN_TRADES": "two"}, "MAX_OPEN_TRADES"),
    ({"MAX_OPEN_TRADES": "-1"}, "MAX_OPEN_TRADES"),
    ({"MAX_OPEN_TRADES": "\u00b2"}, "MAX_OPEN_TRADES"),  # superscript two: isdigit() but not int (MC1-F-6)
    ({"MAX_OPEN_TRADES": " "}, "empty"),
    ({"COINS": ""}, "empty"),
    ({"COINS": "BTCUSDT"}, "pairs"),
    ({"COINS": "BTC,EUR"}, "stablecoin"),
    ({"COINS": "PYUSD"}, "stablecoin"),
])
def test_config_refuses_doubtful_values(env: dict[str, str], why: str) -> None:
    with pytest.raises(t.TraderError, match=why):
        t.load_config(env)


def test_held_coin_outside_the_list_is_managed_exit_only() -> None:
    st = t.migrate({"v": 2, "pos": {"SOLUSDT": {"entry": "1"}},
                    "pending": [{"kind": "sell", "id": "lt-sell-XRP-a", "at": 1, "symbol": "XRPUSDT"}]})
    orders = [Fake.leg("LIMIT_MAKER", "lt-tp-ADA-a", Decimal(1), symbol="ADAUSDT"),
              {"symbol": "DOGEUSDT", "clientOrderId": "web_1"}]  # not ours: not managed
    assert t.managed(("BTC", "ETH"), st, orders) == {
        "BTCUSDT": True, "ETHUSDT": True, "ADAUSDT": False, "SOLUSDT": False, "XRPUSDT": False}
    assert t.managed(("BTC", "SOL"), st, [])["SOLUSDT"] is True  # listed again: may buy again


def test_config_errors_still_stop_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """The BTC-only guard is gone (S6); a doubtful COINS line still stops the run."""
    monkeypatch.setattr(sys, "argv", ["trader.py"])
    env = {"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s", "START_EQUITY": "50"}
    with pytest.raises(t.TraderError, match="not a coin"):
        t._run({**env, "COINS": "BTC,"}, "testnet", print)


# --- MC1 repairs (Fable review of S1-S3 at 0d2a865) ---------------------------


def write_state(b: t.Bot, text: str) -> None:
    b.state_file.parent.mkdir(parents=True, exist_ok=True)
    b.state_file.write_text(text)


def test_file_is_v2_after_the_first_step_even_when_nothing_changes(tmp_path: Path) -> None:
    """MC1-F-1: S0 section 4 condition 3 checks the FILE after the first step,
    with the trade open and protected (a step that saves nothing)."""
    ex = Fake(usdt="40")
    qty = Decimal("0.0001")
    ex.locked = qty
    ex.orders = [{**Fake.leg("LIMIT_MAKER", "lt-tp-0123456789abcdef", qty), "price": "110000"},
                 {**Fake.leg("STOP_LOSS", "lt-sl-0123456789abcdef", qty), "stopPrice": "95000"}]
    b = bot(tmp_path, ex, start="40")
    old = '{"pending": [], "entry": "100000"}'
    write_state(b, old)
    assert b.step() == "protected trade open" and ex.calls == []
    assert json.loads(b.state_file.read_text()) == {"v": 2, "pending": [], "pos": {"BTCUSDT": {"entry": "100000"}}}
    assert (tmp_path / "state" / "state.v1.json").read_text() == old


def test_owner_commands_on_a_v1_file(tmp_path: Path) -> None:
    b = bot(tmp_path, Fake())
    write_state(b, json.dumps({"pending": [pending("sell", "lt-sell-old")], "entry": "1", "block": "x"}))
    assert b.clear("lt-sell-old") == "cleared lt-sell-old"
    assert "was: x" in b.resume()
    saved = json.loads(b.state_file.read_text())
    assert saved == {"v": 2, "pending": [], "pos": {"BTCUSDT": {"entry": "1"}}}


def test_mixed_file_from_older_code_is_healed(tmp_path: Path) -> None:
    """MC1-F-2: a rollback that did not restore the copy lets the old code
    write "entry" and symbol-less intents into a v2 file; they are newer
    than "pos" and are BTCUSDT's, so they win; nothing crashes."""
    mixed = {"v": 2, "pos": {"BTCUSDT": {"entry": "50000"}, "ETHUSDT": {"entry": "3000"}},
             "pending": [{"kind": "sell", "id": "lt-sell-old", "at": 1}], "entry": "100000"}
    st = t.migrate(mixed)
    assert st["pos"] == {"BTCUSDT": {"entry": "100000"}, "ETHUSDT": {"entry": "3000"}}
    assert st["pending"][0]["symbol"] == "BTCUSDT" and "entry" not in st
    ex = Multi({"BTC": ("0.0001", "100000"), "ETH": ("0", "3000")}, usdt="40")
    b = mbot(tmp_path, ex, ("BTC",), start="40")
    write_state(b, json.dumps({**mixed, "pending": []}))
    assert b.step() == "protected"
    assert ex.c["BTCUSDT"].calls[0][2:] == (Decimal("110000.00"), Decimal("95000.00"))  # the newer entry
    assert "ETHUSDT" not in b.state()["pos"]  # ETH (exit-only, nothing held): reported closed


def test_a_second_different_old_file_gets_its_own_backup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """MC1-F-3: after a rollback and a second switch, the current old file is
    copied too, without overwriting the first."""
    b = bot(tmp_path, Fake())
    write_state(b, '{"pending": [], "entry": "1"}')
    b.state()
    write_state(b, '{"pending": [], "entry": "2"}')
    monkeypatch.setattr(t.time, "gmtime", lambda *a: time.struct_time((2026, 11, 12, 9, 0, 0, 3, 316, 0)))
    b.state()
    assert (tmp_path / "state" / "state.v1.json").read_text() == '{"pending": [], "entry": "1"}'
    assert (tmp_path / "state" / "state.v1.20261112T090000Z.json").read_text() == '{"pending": [], "entry": "2"}'
    b.state()  # a v2 file is never copied again
    assert len(list((tmp_path / "state").glob("state.v1*.json"))) == 2


@pytest.mark.parametrize("text", ["[]", "null", '{"v": 3}', '{"v": "2"}'])
def test_unreadable_state_is_refused_and_not_copied(tmp_path: Path, text: str) -> None:
    ex = Fake(btc="0.0001")
    b = bot(tmp_path, ex)
    write_state(b, text)
    with pytest.raises(t.TraderError, match="manual copy"):
        b.step()
    assert ex.calls == [] and not (tmp_path / "state" / "state.v1.json").exists()
    assert b.state_file.read_text() == text


def test_legacy_pending_oco_and_sell_go_through_a_step(tmp_path: Path) -> None:
    ex = Fake(usdt="40")
    b = bot(tmp_path, ex, start="40")
    ex.placed["lt-tp-0123456789abcdef"] = {"status": "NEW", "executedQty": "0"}
    ex.placed["lt-sell-0123456789abcdef0123"] = {"status": "FILLED", "executedQty": "0.0001"}
    write_state(b, json.dumps({"pending": [pending("oco", "lt-tp-0123456789abcdef"),
                                           pending("sell", "lt-sell-0123456789abcdef0123")]}))
    b.step()
    assert b.state()["pending"] == [] and ex.symbols == {"BTCUSDT"}


def test_market_refuses_a_malformed_coin() -> None:
    """MC1-F-4: checked once where a Market is made, never inside protection."""
    for bad in ("", "btc", "B", "ABCDEFGHIJK", "BTC-X", "BTC\n"):  # MC2-F-3: no trailing newline
        with pytest.raises(t.TraderError):
            t.market(bad)



# --- multi-coin S4: every coin protected on its own, entry only when all flat --


class Multi:
    """Several coins on one account: one Fake per coin, sharing the USDT
    balance. Per-symbol calls go to that coin's Fake (whose `see` still
    checks the symbol); each Fake keeps its own call list."""

    def __init__(self, coins: dict[str, tuple[str, str]], usdt: str = "50") -> None:
        self.bal = {"USDT": Decimal(usdt)}
        self.c: dict[str, Fake] = {}
        self.gone: set[str] = set()  # delisted: absent from the all-symbol prices
        for base, (held, price) in coins.items():
            f = Fake(usdt, held, price, base)
            f.bal = self.bal
            self.bal[base] = Decimal(held)
            self.c[f"{base}USDT"] = f

    def __getattr__(self, name: str) -> Any:
        return lambda symbol, *a: getattr(self.c[symbol], name)(symbol, *a)

    def open_orders(self, symbol: str | None = None) -> list[dict[str, Any]]:
        if symbol is not None:
            return self.c[symbol].open_orders(symbol)
        return [o for f in self.c.values() for o in f.open_orders()]

    def prices(self) -> dict[str, Decimal]:
        return {s: f.p for s, f in self.c.items() if s not in self.gone}

    def balances(self) -> dict[str, Decimal]:
        out = {"USDT": self.bal["USDT"], "USDT_free": self.bal["USDT"]}
        for f in self.c.values():
            out[f.base] = self.bal[f.base] + f.locked
            out[f"{f.base}_free"] = self.bal[f.base]
        return out


def mbot(tmp_path: Path, ex: Multi, coins: tuple[str, ...], start: str = "50") -> t.Bot:
    alerts: list[str] = []
    b = t.Bot(ex, tmp_path, Decimal(start), alerts.append, t.Config(coins, 1))  # type: ignore[arg-type]
    b.alerts = alerts  # type: ignore[attr-defined]
    return b


def two(btc: str = "0", eth: str = "0", usdt: str = "50") -> Multi:
    return Multi({"BTC": (btc, "100000"), "ETH": (eth, "2000")}, usdt=usdt)


def test_every_unprotected_coin_is_protected_and_nothing_bought(tmp_path: Path) -> None:
    (tmp_path / "STOP").touch()  # protection ignores STOP
    ex = two(btc="0.0001", eth="0.005")
    b = mbot(tmp_path, ex, ("BTC", "ETH"))
    assert b.step() == "BTCUSDT: protected; ETHUSDT: protected"
    assert kinds(ex.c["BTCUSDT"]) == ["oco"] and kinds(ex.c["ETHUSDT"]) == ["oco"]
    assert set(b.state()["pos"]) == {"BTCUSDT", "ETHUSDT"}  # MC1-F-8: adopted coins are marked
    assert b.step() == "BTCUSDT: protected trade open; ETHUSDT: protected trade open"


@pytest.mark.parametrize("err", [t.TraderError("HTTP 400"), t.Ambiguous("timeout"), RuntimeError("bug")])
def test_one_coins_failure_never_skips_another(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                               err: Exception) -> None:  # fmt: skip
    ex = two(btc="0.0001", eth="0.005")

    def broken(symbol: str) -> Any:
        raise err

    monkeypatch.setattr(ex.c["BTCUSDT"], "filters", broken)
    b = mbot(tmp_path, ex, ("BTC", "ETH"))
    # a TraderError (Ambiguous too) is collected and reported; any other crash is re-raised as itself
    with pytest.raises(t.TraderError if isinstance(err, t.TraderError) else type(err)):
        b.step()
    assert kinds(ex.c["ETHUSDT"]) == ["oco"]  # ETH protected all the same
    assert "buy" not in kinds(ex.c["BTCUSDT"]) + kinds(ex.c["ETHUSDT"])


def test_foreign_order_on_one_coin_pauses_only_that_coin(tmp_path: Path) -> None:
    ex = two(btc="0.0001")
    ex.c["ETHUSDT"].orders = [{"type": "LIMIT", "side": "BUY", "orderListId": -1, "clientOrderId": "web_1",
                               "origQty": "1", "executedQty": "0"}]  # fmt: skip
    b = mbot(tmp_path, ex, ("BTC", "ETH"))
    assert b.step() == f"BTCUSDT: protected; ETHUSDT: {t.PAUSED}"
    assert kinds(ex.c["ETHUSDT"]) == []
    assert [a for a in b.alerts if "paused" in a] == [  # type: ignore[attr-defined]
        "Trader paused: open orders not placed by this bot (ETHUSDT). Check Binance; no action taken there."]
    assert t.PAUSED in b.step()  # still no buy while it stays


def test_order_on_a_symbol_the_bot_cannot_trade_stops_new_trades(tmp_path: Path) -> None:
    """MC1-F-8 (2): even an lt- order on ETHBTC is never managed: foreign."""
    ex = two()
    ex.c["ETHUSDT"].orders = [{"symbol": "ETHBTC", "type": "LIMIT", "side": "SELL", "orderListId": -1,
                               "clientOrderId": "lt-tp-ETH-x", "origQty": "1", "executedQty": "0"}]  # fmt: skip
    b = mbot(tmp_path, ex, ("BTC", "ETH"))
    assert b.step() == f"{t.PAUSED} (ETHBTC)"
    assert "buy" not in kinds(ex.c["BTCUSDT"]) + kinds(ex.c["ETHUSDT"])
    assert "ETHBTC" not in t.managed(("BTC",), b.state(), ex.open_orders())


def test_unconfirmed_sell_on_one_coin_never_blocks_another_coins_emergency_sell(tmp_path: Path) -> None:
    """LT2-S-6 is per coin: an unclear ETH sell must not stop the BTC one."""
    ex = two(btc="0.0001")
    ex.c["BTCUSDT"].oco_fails = True
    b = mbot(tmp_path, ex, ("BTC", "ETH"))
    b.save({"v": 2, "pos": {}, "pending": [{"kind": "sell", "id": "lt-sell-ETH-x", "at": int(time.time()),
                                            "symbol": "ETHUSDT"}]})  # fmt: skip
    assert b.step() == "closed at market"
    assert kinds(ex.c["BTCUSDT"]) == ["oco", "sell"]


def test_closed_trade_is_reported_per_coin(tmp_path: Path) -> None:
    ex = two()
    ex.c["BTCUSDT"].closes = ex.c["ETHUSDT"].closes = [100000.0] * 170  # no signal: no new buy
    b = mbot(tmp_path, ex, ("BTC", "ETH"))
    b.save({"v": 2, "pending": [], "pos": {"ETHUSDT": {"entry": "2000"}}})
    assert b.step().startswith("flat; BTC close")
    assert b.alerts == ["Trader: ETH trade closed."]  # type: ignore[attr-defined]
    assert b.state()["pos"] == {}


def test_halt_counts_every_coin(tmp_path: Path) -> None:
    ex = two(eth="0.002", usdt="37")  # 37 USDT + 4 USDT of ETH (below the minimum: flat) = 41
    ex.c["BTCUSDT"].closes = ex.c["ETHUSDT"].closes = [100000.0] * 170
    b = mbot(tmp_path, ex, ("BTC", "ETH"))
    assert b.step().endswith("equity 41.00") and "block" not in b.state()
    ex.bal["ETH"] = Decimal(0)  # now 37 < 80% of 50
    assert b.step().startswith("equity 37")


def test_delisted_coin_does_not_fail_the_step(tmp_path: Path) -> None:
    ex = two()
    ex.gone.add("BTCUSDT")
    b = mbot(tmp_path, ex, ("BTC", "ETH"))
    assert b.step() == "protected"
    assert kinds(ex.c["ETHUSDT"]) == ["buy", "oco"] and kinds(ex.c["BTCUSDT"]) == []


def test_halted_coin_gets_no_orders_but_an_alert(tmp_path: Path) -> None:
    ex = two(btc="0.0001", eth="0.005")
    ex.c["BTCUSDT"].status = "BREAK"
    b = mbot(tmp_path, ex, ("BTC", "ETH"))
    assert b.step() == "BTCUSDT: BTC not trading now; no orders sent; ETHUSDT: protected"
    assert kinds(ex.c["BTCUSDT"]) == []
    assert any("cannot protect 0.0001 BTC" in a for a in b.alerts)  # type: ignore[attr-defined]


def test_halted_flat_coin_is_skipped_for_buying(tmp_path: Path) -> None:
    ex = two()
    ex.c["BTCUSDT"].status = "BREAK"
    b = mbot(tmp_path, ex, ("BTC", "ETH"))
    assert b.step() == "protected"
    assert kinds(ex.c["ETHUSDT"]) == ["buy", "oco"] and kinds(ex.c["BTCUSDT"]) == []


def test_coin_removed_from_the_list_is_protected_never_bought(tmp_path: Path) -> None:
    ex = two(eth="0.005")
    b = mbot(tmp_path, ex, ("BTC",))
    b.save({"v": 2, "pending": [], "pos": {"ETHUSDT": {"entry": "2000"}}})
    assert b.step() == "protected"
    assert kinds(ex.c["ETHUSDT"]) == ["oco"] and kinds(ex.c["BTCUSDT"]) == []
    ex.c["ETHUSDT"].orders = []  # the take profit filled
    ex.c["ETHUSDT"].locked = Decimal(0)
    assert b.step() == "protected"  # ETH closed and never bought again; BTC bought
    assert kinds(ex.c["ETHUSDT"]) == ["oco"] and kinds(ex.c["BTCUSDT"]) == ["buy", "oco"]
    assert set(b.state()["pos"]) == {"BTCUSDT"}


def test_first_listed_coin_with_a_signal_is_bought_one_buy_only(tmp_path: Path) -> None:
    ex = two()
    ex.c["BTCUSDT"].closes = [100000.0] * 170  # BTC: no signal
    b = mbot(tmp_path, ex, ("BTC", "ETH"))
    assert b.step() == "protected"
    assert kinds(ex.c["ETHUSDT"]) == ["buy", "oco"] and kinds(ex.c["BTCUSDT"]) == []
    ex.c["BTCUSDT"].closes = Fake().closes  # BTC signals now, but ETH is open: no second trade (S4)
    assert b.step() == "protected trade open"
    assert kinds(ex.c["BTCUSDT"]) == []


def test_signal_error_on_one_coin_still_buys_the_next_and_tells_the_owner(tmp_path: Path) -> None:
    ex = two()
    ex.c["BTCUSDT"].closes = [1.0] * 10  # too few candles
    b = mbot(tmp_path, ex, ("BTC", "ETH"))
    assert b.step() == "protected"
    assert kinds(ex.c["ETHUSDT"]) == ["buy", "oco"]
    assert any("skipped: BTC: only" in a for a in b.alerts)  # type: ignore[attr-defined]
    ex2 = two()
    ex2.c["BTCUSDT"].closes = ex2.c["ETHUSDT"].closes = [1.0] * 10
    with pytest.raises(t.TraderError, match="BTC: only.*ETH: only"):  # never silent
        mbot(tmp_path / "2", ex2, ("BTC", "ETH")).step()


def test_cancel_that_leaves_only_dust_starts_no_trade(tmp_path: Path) -> None:
    """LT10-F-7: after our own cancel leaves dust, no buy in the same step."""
    ex = Fake(usdt="40")
    ex.orders = [Fake.leg("LIMIT_MAKER", "lt-tp-a", Decimal("0.0002"), executed="0.00019")]
    ex.locked = Decimal("0.00001")
    b = bot(tmp_path, ex, start="40")
    b.save({"v": 2, "pending": [], "pos": {"BTCUSDT": {"entry": "100000"}}})
    assert b.step().startswith("OCO cancelled, 0.00001 BTC left")
    assert kinds(ex) == ["cancel"]
    assert b.step() == "protected"  # next step: reported closed, then a normal new trade
    assert kinds(ex) == ["cancel", "buy", "oco"]
    assert any("trade closed" in a for a in b.alerts)  # type: ignore[attr-defined]


def test_new_reads_send_the_right_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[str, dict[str, Any]]] = []
    answers = {"/api/v3/ticker/price": [{"symbol": "BTCUSDT", "price": "1.5"}], "/api/v3/openOrders": [],
               "/api/v3/exchangeInfo": {"symbols": [{"status": "BREAK", "ocoAllowed": True,
                                                     "filters": [{"filterType": "LOT_SIZE"}]}]}}  # fmt: skip

    def call(method: str, path: str, params: dict[str, Any], signed: bool) -> Any:
        sent.append((path, params))
        return answers[path]

    ex = t.Binance("x", "k", "s")
    monkeypatch.setattr(ex, "_call", call)
    assert ex.prices() == {"BTCUSDT": Decimal("1.5")} and sent[-1] == ("/api/v3/ticker/price", {})
    ex.open_orders()
    assert sent[-1] == ("/api/v3/openOrders", {})
    ex.open_orders("ETHUSDT")
    assert sent[-1] == ("/api/v3/openOrders", {"symbol": "ETHUSDT"})
    f = ex.filters("SOLUSDT")
    assert sent[-1] == ("/api/v3/exchangeInfo", {"symbol": "SOLUSDT"})
    assert not t.tradable(f) and f["SYMBOL"] == {"status": "BREAK", "ocoAllowed": True}
    assert not t.can_buy({**f, "SYMBOL": {"status": "TRADING", "ocoAllowed": False}})


def test_backup_is_not_repeated_while_the_save_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """MC2-F-2."""
    b = bot(tmp_path, Fake())
    write_state(b, '{"pending": [], "entry": "1"}')
    b.state()
    write_state(b, '{"pending": [], "entry": "2"}')

    def fail(s: dict[str, Any]) -> None:
        raise OSError("read-only")

    monkeypatch.setattr(b, "save", fail)
    for minute in range(3):
        stamp = time.struct_time((2026, 11, 13, 9, minute, 0, 4, 317, 0))
        monkeypatch.setattr(t.time, "gmtime", lambda *a, s=stamp: s)
        with pytest.raises(OSError):
            b.state()
    assert len(list((tmp_path / "state").glob("state.v1*.json"))) == 2


def test_json_true_is_not_layout_1() -> None:
    """MC2-F-3."""
    with pytest.raises(t.TraderError, match="layout"):
        t.migrate({"v": True, "pos": {"BTCUSDT": {"entry": "1"}}})


# --- multi-coin S5: several open trades -----------------------------------------


def four(usdt: str = "50") -> Multi:
    return Multi({"BTC": ("0", "100000"), "ETH": ("0", "2000"), "SOL": ("0", "80"), "XRP": ("0", "1")}, usdt=usdt)


def capped(tmp_path: Path, ex: Multi, n: int, start: str = "50") -> t.Bot:
    b = mbot(tmp_path, ex, ("BTC", "ETH", "SOL", "XRP"), start)
    b.cfg = t.Config(b.cfg.coins, n)
    return b


def buys(ex: Multi) -> dict[str, list[Decimal]]:
    return {s: [c[1] for c in f.calls if c[0] == "buy"] for s, f in ex.c.items() if "buy" in kinds(f)}


def test_fifty_dollars_make_three_trades_one_per_step_then_the_cap(tmp_path: Path) -> None:
    ex = four()
    b = capped(tmp_path, ex, 3)
    assert b.step() == "protected"
    assert buys(ex) == {"BTCUSDT": [Decimal("10.00")]}  # never two buys in one step
    assert b.step() == "protected"
    assert b.step() == "protected"
    assert buys(ex) == {"BTCUSDT": [Decimal("10.00")], "ETHUSDT": [Decimal("8.00")], "SOLUSDT": [Decimal("6.40")]}
    out = b.step()  # 3 of 3: nothing is read for a new trade
    assert out == ("BTCUSDT: protected trade open; ETHUSDT: protected trade open; "
                   "SOLUSDT: protected trade open")  # fmt: skip
    assert "klines" not in str(ex.c["XRPUSDT"].symbols) and kinds(ex.c["XRPUSDT"]) == []
    b.cfg = t.Config(b.cfg.coins, 4)  # above the code ceiling, only to reach the next limit
    assert "would exceed 50%" in b.step()
    assert kinds(ex.c["XRPUSDT"]) == []


def test_a_trade_needs_every_other_coin_flat_or_already_protected(tmp_path: Path) -> None:
    ex = four()
    b = capped(tmp_path, ex, 3)
    b.step()  # BTC bought and protected
    ex.c["BTCUSDT"].bal["BTC"] += Decimal("0.0001")  # uncovered BTC beside the OCO: re-protected first
    assert b.step() == "protected"
    assert kinds(ex.c["BTCUSDT"]) == ["buy", "oco", "cancel", "oco"] and kinds(ex.c["ETHUSDT"]) == []
    assert b.step() == "protected"  # next step: ETH
    assert kinds(ex.c["ETHUSDT"]) == ["buy", "oco"]


def test_unconfirmed_order_on_any_coin_blocks_every_new_trade(tmp_path: Path) -> None:
    ex = four()
    b = capped(tmp_path, ex, 3)
    b.step()
    st = b.state()
    st["pending"].append({"kind": "buy", "id": "lt-buy-SOL-gone", "at": int(time.time()), "symbol": "SOLUSDT"})
    b.save(st)
    assert b.step() == "1 of 3 trades open; waiting for 1 unconfirmed order(s)"
    assert kinds(ex.c["ETHUSDT"]) == []


def test_stop_file_and_halt_name_the_open_trades(tmp_path: Path) -> None:
    ex = four()
    b = capped(tmp_path, ex, 3)
    b.step()
    (tmp_path / "STOP").touch()
    assert b.step() == "1 of 3 trades open; STOP file present, no new trades"


def test_gate_is_one_lot_lower_than_the_last_price_suggests(tmp_path: Path) -> None:
    """LT11-F-1: 7.00 USDT at 76,000 floors to 0.00009 BTC; at the last price the
    stop leg would clear 5.25 USDT, but a fill one lot lower would not."""
    ex = Fake(usdt="35", price="76000")
    out = bot(tmp_path, ex, start="35").step()
    assert "could not be protected" in out and ex.calls == []
    ok = Fake(usdt="40", price="76000")  # 8.00 USDT: enough even one lot lower
    assert bot(tmp_path / "ok", ok, start="40").step() == "protected"


def test_stale_candles_are_never_traded_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """LT10-F-9."""
    now = 10**13
    with pytest.raises(t.TraderError, match="60 min old"):
        t.signal(candles([100.0] * 170, now - 2 * t.HOUR_MS), now)  # newest closed: 1h + 1ms ago
    ex = Fake()
    monkeypatch.setattr(ex, "klines", lambda s, n: candles(ex.closes, int(time.time() * 1000) - 3 * t.HOUR_MS))
    with pytest.raises(t.TraderError, match="min old"):
        bot(tmp_path, ex).step()
    assert ex.calls == []


def test_slow_step_buys_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(t, "ENTRY_DEADLINE_S", -1)  # every step is "too slow"
    ex = Fake()
    out = bot(tmp_path, ex).step()
    assert out.startswith("flat; step took") and out.endswith("no new trade")
    assert ex.calls == []


# --- MC3 repairs (Fable review of S4-S5 at 9f0b28e) -----------------------------


def test_unpriced_dust_neither_alerts_nor_blocks(tmp_path: Path) -> None:
    """MC3-F-1 (a): a cent of a coin missing from the price list is not a holding."""
    ex = two(btc="0.00001")
    ex.gone.add("BTCUSDT")
    b = mbot(tmp_path, ex, ("BTC", "ETH"))
    assert b.step() == "protected"
    assert kinds(ex.c["ETHUSDT"]) == ["buy", "oco"] and kinds(ex.c["BTCUSDT"]) == []
    assert not any("cannot protect" in a for a in b.alerts)  # type: ignore[attr-defined]


def test_unpriced_held_coin_never_sets_a_false_halt(tmp_path: Path) -> None:
    """MC3-F-1 (b): a protected coin without a price is not counted as 0."""
    ex = two(eth="0.005")
    b = mbot(tmp_path, ex, ("BTC", "ETH"))
    b.cfg = t.Config(b.cfg.coins, 2)
    assert b.step() == "protected"  # ETH protected, pos recorded
    ex.gone.add("ETHUSDT")
    ex.bal["USDT"] = Decimal("39")  # without ETH the account looks like 39 < 80% of 50
    out = b.step()
    assert out == "1 of 2 trades open; cannot value the account (ETH has no price), no new trade"
    assert "block" not in b.state() and kinds(ex.c["BTCUSDT"]) == []


def test_status_survives_stale_candles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                       capsys: pytest.CaptureFixture[str]) -> None:  # fmt: skip
    """MC3-F-2: during a halt the owner still sees balances and orders."""
    ex = Fake()
    monkeypatch.setattr(ex, "klines", lambda s, n: candles(ex.closes, int(time.time() * 1000) - 3 * t.HOUR_MS))
    monkeypatch.setattr(t, "Binance", lambda *a: ex)
    monkeypatch.setattr(t.sys, "argv", ["trader.py", "status"])
    env = {"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s", "START_EQUITY": "50", "TRADER_HOME": str(tmp_path)}
    assert t._run(env, "testnet", print) == 0
    out = json.loads(capsys.readouterr().out)
    btc = out["coins"]["BTC"]
    assert btc["buy_signal"] is None and "min old" in btc["signal_error"] and out["usdt"] == "50"


def test_gate_error_skips_only_that_coin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """MC3-F-3."""
    ex = two()

    def limited(symbol: str) -> Decimal:
        raise t.TraderError("HTTP 429")

    monkeypatch.setattr(ex.c["BTCUSDT"], "avg_price", limited)
    b = mbot(tmp_path, ex, ("BTC", "ETH"))
    assert b.step() == "protected"
    assert kinds(ex.c["ETHUSDT"]) == ["buy", "oco"]
    assert any("skipped: BTC: HTTP 429" in a for a in b.alerts)  # type: ignore[attr-defined]


def legacy_oco(f: Fake, qty: str) -> None:
    """A complete OCO of this bot, already open (as Binance shows it)."""
    q = Decimal(qty)
    f.bal[f.base] -= q
    f.locked += q
    f.orders = [{**Fake.leg("LIMIT_MAKER", f"lt-tp-{f.base}-a", q, symbol=f"{f.base}USDT"), "price": "1"},
                {**Fake.leg("STOP_LOSS", f"lt-sl-{f.base}-a", q, symbol=f"{f.base}USDT"), "stopPrice": "1"}]


def test_coin_in_a_trade_without_a_record_is_not_bought_again(tmp_path: Path) -> None:
    """MC3-F-4 (mutant M13): no `pos` entry, but its value says it is in a trade."""
    ex = two(btc="0.0001")
    legacy_oco(ex.c["BTCUSDT"], "0.0001")
    b = mbot(tmp_path, ex, ("BTC", "ETH"))
    b.cfg = t.Config(b.cfg.coins, 2)
    assert b.step() == "protected"
    assert kinds(ex.c["BTCUSDT"]) == [] and kinds(ex.c["ETHUSDT"]) == ["buy", "oco"]


def test_recorded_trade_worth_little_is_not_bought_again(tmp_path: Path) -> None:
    """MC3-F-4 (mutant M14): its value fell below the minimum, but `pos` says it is in a trade."""
    ex = two(btc="0.00004")  # 4 USDT under its OCO
    legacy_oco(ex.c["BTCUSDT"], "0.00004")
    b = mbot(tmp_path, ex, ("BTC", "ETH"))
    b.cfg = t.Config(b.cfg.coins, 2)
    b.save({"v": 2, "pending": [], "pos": {"BTCUSDT": {"entry": "125000"}}})
    assert b.step() == "protected"
    assert kinds(ex.c["BTCUSDT"]) == [] and kinds(ex.c["ETHUSDT"]) == ["buy", "oco"]


def test_deadline_counts_from_the_start_of_the_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """MC3-F-4 (mutant M22): slow reads early in the step count too."""
    clock = [0.0]
    monkeypatch.setattr(t.time, "monotonic", lambda: clock[0])
    ex = Fake()
    slow = ex.prices

    def prices() -> dict[str, Decimal]:
        clock[0] += t.ENTRY_DEADLINE_S + 1
        return slow()

    monkeypatch.setattr(ex, "prices", prices)
    assert bot(tmp_path, ex).step().endswith("no new trade") and ex.calls == []


def test_halted_coin_with_only_dust_is_ignored(tmp_path: Path) -> None:
    """MC3-F-4 (mutant M30): a priced halted coin worth less than the minimum is no holding."""
    ex = two(btc="0.00001")
    ex.c["BTCUSDT"].status = "BREAK"
    b = mbot(tmp_path, ex, ("BTC", "ETH"))
    assert b.step() == "protected"
    assert kinds(ex.c["ETHUSDT"]) == ["buy", "oco"] and b.alerts and "cannot" not in b.alerts[0]  # type: ignore[attr-defined]


@pytest.mark.parametrize("method", ["oco_sell", "cancel"])
def test_order_crash_on_one_coin_still_protects_another(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                         method: str) -> None:  # fmt: skip
    ex = two(btc="0.0001", eth="0.005")
    ex.c["BTCUSDT"].orders = [Fake.leg("LIMIT_MAKER", "lt-tp-BTC-a", Decimal("0.0001"), executed="0.00005")]

    def crash(*a: Any) -> Any:
        raise RuntimeError("bug")

    monkeypatch.setattr(ex.c["BTCUSDT"], method, crash)
    if method == "oco_sell":
        ex.c["BTCUSDT"].orders = []
    with pytest.raises(RuntimeError):
        mbot(tmp_path, ex, ("BTC", "ETH")).step()
    assert kinds(ex.c["ETHUSDT"]) == ["oco"]


def test_block_still_protects_every_coin(tmp_path: Path) -> None:
    ex = two(btc="0.0001", eth="0.005")
    b = mbot(tmp_path, ex, ("BTC", "ETH"))
    b.save({"v": 2, "pending": [], "pos": {}, "block": "protection failed: x"})
    assert b.step() == "BTCUSDT: protected; ETHUSDT: protected"
    assert b.state()["block"] == "protection failed: x"


def test_exposure_cap_alone(tmp_path: Path) -> None:
    ex = two(btc="0.0003", usdt="20")  # 30 USDT of BTC + 4 USDT new > 50% of 50
    legacy_oco(ex.c["BTCUSDT"], "0.0003")
    b = mbot(tmp_path, ex, ("BTC", "ETH"))
    b.cfg = t.Config(b.cfg.coins, 3)
    assert b.step() == "1 of 3 trades open; coins 30.00 + 4.00 USDT would exceed 50% of 50.00"
    assert kinds(ex.c["ETHUSDT"]) == []


XRP_FILTERS = {  # BINANCE_CHECK_MULTI_C050A3A.md
    "PRICE_FILTER": {"minPrice": "0.0001", "maxPrice": "10000", "tickSize": "0.00010000"},
    "LOT_SIZE": {"minQty": "0.10000000", "maxQty": "9222449", "stepSize": "0.10000000"},
    "NOTIONAL": {"minNotional": "5.00000000", "maxNotional": "9000000"},
    "PERCENT_PRICE_BY_SIDE": {"askMultiplierUp": "2", "askMultiplierDown": "0.8"},
    "SYMBOL": {"status": "TRADING", "ocoAllowed": True},
}


def test_xrp_trade_uses_its_own_step_and_tick(tmp_path: Path) -> None:
    """MC3-F-4: XRP's lot (0.1) and tick (0.0001), not BTC's."""
    ex = Fake(price="1.0314", base="XRP")
    ex.f = XRP_FILTERS
    ex.closes = [0.9] * 168 + [1.0314, 1.04]
    b = t.Bot(ex, tmp_path, Decimal(50), print, t.Config(("XRP",), 1))  # type: ignore[arg-type]
    assert b.step() == "protected"
    assert ex.calls[1] == ("oco", Decimal("9.5"), Decimal("1.1345"), Decimal("0.9799"))


# --- multi-coin S6: owner surface for every coin --------------------------------


def test_summary_two_protected_one_unprotected_and_dust(tmp_path: Path) -> None:
    ex = Multi({"BTC": ("0.0001", "100000"), "ETH": ("0.005", "2000"), "SOL": ("0.1", "150"),
                "XRP": ("20", "0.5")})  # fmt: skip
    b = mbot(tmp_path, ex, ("BTC", "ETH"))
    assert b.step() == "BTCUSDT: protected; ETHUSDT: protected"  # SOL and XRP are not listed
    ex.bal["XRP"] = Decimal("2")  # 1 USDT: dust
    s = t.summary(ex, "testnet", "x", t.Config(("BTC", "ETH", "SOL", "XRP"), 3))  # type: ignore[arg-type]
    assert "BTC: 0.0001 held, take profit 110000, stop 95000" in s
    assert "ETH: 0.005 held, take profit 2200, stop 1900" in s
    assert "WARNING: 0.1 SOL held without complete exit orders" in s
    assert "Open trades: 3 of max 3" in s and "Small leftovers: 2 XRP" in s
    assert "Account: 86.00 USDT (50.00 USDT + coins)" in s  # 50 + 10 + 10 + 15 + 1 (dust counts)


def test_status_lists_every_coin_and_all_open_orders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                     capsys: pytest.CaptureFixture[str]) -> None:  # fmt: skip
    ex = two(btc="0.0001")
    ex.c["ETHUSDT"].orders = [{"clientOrderId": "web_1", "type": "LIMIT", "side": "BUY"}]  # foreign (MC3-F-5)
    monkeypatch.setattr(t, "Binance", lambda *a: ex)
    monkeypatch.setattr(t.sys, "argv", ["trader.py", "status"])
    env = {"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s", "START_EQUITY": "50", "TRADER_HOME": str(tmp_path),
           "COINS": "BTC,ETH", "MAX_OPEN_TRADES": "2"}  # fmt: skip
    assert t._run(env, "testnet", print) == 0
    out = json.loads(capsys.readouterr().out)
    assert set(out["coins"]) == {"BTC", "ETH"} and out["coins"]["BTC"]["held"] == "0.0001"
    assert out["coins"]["ETH"]["buy_signal"] is True and out["account_value_usdt"] == "60.00"
    assert [o["symbol"] for o in out["open_orders_all_symbols"]] == ["ETHUSDT"]
    assert not (tmp_path / "state").exists()  # status changes nothing


def test_testnet_cycle_refuses_a_coin_not_listed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ex = Fake()
    monkeypatch.setattr(t, "Binance", lambda *a: ex)
    monkeypatch.setattr(t.sys, "argv", ["trader.py", "testnet-cycle", "DOGE"])
    env = {"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s", "START_EQUITY": "50", "TRADER_HOME": str(tmp_path)}
    assert t._run(env, "testnet", print) == 2 and ex.calls == []
    monkeypatch.setattr(t.sys, "argv", ["trader.py", "testnet-cycle", "btc"])
    assert t._run(env, "testnet", print) == 0 and kinds(ex) == ["buy", "oco", "cancel", "sell"]


def test_testnet_cycle_per_coin_cleans_up_on_a_crash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ex = Fake(base="ETH", price="2000")

    def boom(*a: Any) -> dict[str, Any]:
        raise RuntimeError("crash")

    monkeypatch.setattr(ex, "oco_sell", boom)
    with pytest.raises(RuntimeError):
        t.testnet_cycle(ex, "testnet", tmp_path, print, t.market("ETH"))  # type: ignore[arg-type]
    assert ex.bal["ETH"] < Decimal("0.00001") and ex.orders == [] and ex.symbols == {"ETHUSDT"}


def test_testnet_flatten_every_listed_coin_skips_dust(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ex = two(btc="1", eth="0.001")  # ETH: 2 USDT, below the minimum order
    monkeypatch.setattr(t, "Binance", lambda *a: ex)
    monkeypatch.setattr(t.sys, "argv", ["trader.py", "testnet-flatten"])
    env = {"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s", "START_EQUITY": "50", "TRADER_HOME": str(tmp_path),
           "COINS": "BTC,ETH"}  # fmt: skip
    assert t._run(env, "testnet", print) == 0
    assert kinds(ex.c["BTCUSDT"]) == ["sell"] and kinds(ex.c["ETHUSDT"]) == []
    ex.c["BTCUSDT"].bal["BTC"] = Decimal(1)
    assert t._run({**env, "TELEGRAM_TOKEN": "x", "TELEGRAM_CHAT": "y"}, "live", print) == 2  # live: refused
    assert kinds(ex.c["BTCUSDT"]) == ["sell"]


def test_alert_texts_never_show_exponents_or_lose_small_prices(tmp_path: Path) -> None:
    """MC1-F-9: XRP-sized steps and prices."""
    ex = Fake(usdt="50", btc="20", price="0.5", base="XRP")
    ex.f = {**FILTERS, "LOT_SIZE": {"minQty": "1", "maxQty": "9000000", "stepSize": "10"},
            "PRICE_FILTER": {"minPrice": "0.0001", "maxPrice": "1000", "tickSize": "0.0001"}}  # fmt: skip
    alerts: list[str] = []
    b = t.Bot(ex, tmp_path, Decimal(50), alerts.append, t.Config(("XRP",), 1))  # type: ignore[arg-type]
    assert b.step() == "protected"
    assert alerts[0] == "Trader holds 20 XRP @ 0.5000; take profit 0.550, stop 0.475."
    assert "E+" not in (tmp_path / "logs" / "trades.jsonl").read_text()


# --- MC4 repairs (Fable review of S6-S7 at 0c60926) ----------------------------


def _status(ex: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
            **extra: str) -> dict[str, Any]:  # fmt: skip
    monkeypatch.setattr(t, "Binance", lambda *a: ex)
    monkeypatch.setattr(t.sys, "argv", ["trader.py", "status"])
    env = {"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s", "START_EQUITY": "50", "TRADER_HOME": str(tmp_path),
           **extra}  # fmt: skip
    assert t._run(env, "testnet", print) == 0
    out: dict[str, Any] = json.loads(capsys.readouterr().out)
    return out


def test_status_shows_the_state_and_never_saves_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                   capsys: pytest.CaptureFixture[str]) -> None:  # fmt: skip
    """M01, M03, M04, M06, M07, M08, M42, MC4-F-3: an exit-only coin from the state, pending, block."""
    ex = Multi({"BTC": ("0", "100000"), "ETH": ("0", "2000"), "SOL": ("0.1", "150")})
    (tmp_path / "state").mkdir()
    v1 = json.dumps({"pending": [{"kind": "buy", "id": "lt-buy-x", "at": 1}], "block": "test stop"})
    (tmp_path / "state" / "state.json").write_text(v1)  # a v1 file: status must not migrate or save it
    out = _status(ex, tmp_path, monkeypatch, capsys, COINS="BTC,ETH", MAX_OPEN_TRADES="2")
    assert (tmp_path / "state" / "state.json").read_text() == v1 and not list((tmp_path / "state").glob("*.v1*"))
    assert out["state_found"] is True and out["state_error"] is None and out["max_open_trades"] == 2
    assert out["pending"][0]["id"] == "lt-buy-x" and out["pending"][0]["symbol"] == "BTCUSDT"
    assert out["block"] == "test stop"
    assert out["coins"]["BTC"]["may_buy"] is True and out["coins"]["ETH"]["may_buy"] is True
    state = {"v": 2, "pending": [], "pos": {"SOLUSDT": {"entry": "140"}}}
    (tmp_path / "state" / "state.json").write_text(json.dumps(state))
    out = _status(ex, tmp_path, monkeypatch, capsys, COINS="BTC,ETH")
    sol = out["coins"]["SOL"]
    assert sol["may_buy"] is False and "buy_signal" not in sol and sol["trade_recorded"] == {"entry": "140"}
    assert kinds(ex.c["SOLUSDT"]) == [] and "SOLUSDT" not in ex.c["SOLUSDT"].symbols  # no klines for it


@pytest.mark.parametrize("text", ["", "{not json", '{"v": 9}'])
def test_status_survives_a_broken_state_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                             capsys: pytest.CaptureFixture[str], text: str) -> None:  # fmt: skip
    """MC4-F-2: balances and open orders are still printed."""
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "state.json").write_text(text)
    out = _status(Fake(), tmp_path, monkeypatch, capsys)
    assert out["state_error"] and out["usdt"] == "50" and out["open_orders_all_symbols"] == []


def oco(f: Fake, qty: str, take: str = "110000", stop: str = "95000") -> None:
    """The bot's complete OCO on this coin, as openOrders shows it."""
    sym = f"{f.base}USDT"
    f.orders = [{**Fake.leg("LIMIT_MAKER", f"{t.TP_ID}{f.base}-a", Decimal(qty), symbol=sym), "price": take},
                {**Fake.leg("STOP_LOSS", f"{t.SL_ID}{f.base}-a", Decimal(qty), symbol=sym), "stopPrice": stop}]


def test_summary_rules_per_coin() -> None:
    """M09-M14: exit-only coin with an OCO, no price, partial cover, lone leg."""
    ex = Multi({"BTC": ("0.0002", "100000"), "ETH": ("0", "2000"), "SOL": ("0.1", "150"), "XRP": ("20", "0.5")})
    oco(ex.c["BTCUSDT"], "0.0001")  # covers only half of the BTC held (LT9-R-1)
    ex.c["ETHUSDT"].orders = [Fake.leg("LIMIT_MAKER", f"{t.TP_ID}ETH-a", Decimal("0.005"), symbol="ETHUSDT")]
    oco(ex.c["SOLUSDT"], "0.1", "165", "142.5")  # SOL not listed: exit-only, known from its OCO
    ex.gone.add("XRPUSDT")  # no price
    s = t.summary(ex, "testnet", "x", t.Config(("BTC", "ETH", "XRP"), 3))  # type: ignore[arg-type]
    assert "WARNING: 0.0002 BTC held without complete" in s
    assert "WARNING: 0 ETH held without complete" in s
    assert "SOL: 0.1 held, take profit 165, stop 142.5" in s
    assert "WARNING: 20 XRP has no price now" in s
    assert "Open trades: 4 of max 3" in s


def test_summary_lists_an_exit_only_coin_from_the_state() -> None:
    """MC4-F-1: a held coin left the list and has no order yet."""
    ex = Multi({"BTC": ("0", "100000"), "SOL": ("0.1", "150")})
    st = {"v": 2, "pending": [], "pos": {"SOLUSDT": {"entry": "150"}}}
    s = t.summary(ex, "testnet", "x", t.Config(("BTC",), 1), st)  # type: ignore[arg-type]
    assert "WARNING: 0.1 SOL held without complete" in s and "Account: 65.00 USDT" in s


def test_summary_never_raises_on_any_error() -> None:
    """MC4-F-10."""
    ex = Fake()
    ex.prices = lambda: {"BTCUSDT": "not a number"}  # type: ignore[method-assign,dict-item,return-value]
    assert "Balances unavailable" in t.summary(ex, "live", "x")  # type: ignore[arg-type]


def test_hourly_summary_gets_the_coins_and_the_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """M39 and MC4-F-1 on the real path."""
    seen: list[Any] = []
    monkeypatch.setattr(t, "summary", lambda ex, mode, result, cfg, st: seen.append((cfg, st)) or "s")
    ex = two()
    ex.c["BTCUSDT"].closes = ex.c["ETHUSDT"].closes = [100000.0] * 170  # no signal: nothing bought
    monkeypatch.setattr(t, "Binance", lambda *a: ex)
    monkeypatch.setattr(t.sys, "argv", ["trader.py"])
    monkeypatch.setattr(t.time, "gmtime", lambda *a: time.struct_time((2026, 11, 8, 12, 2, 0, 6, 312, 0)))
    env = {"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s", "START_EQUITY": "50", "TRADER_HOME": str(tmp_path),
           "COINS": "BTC,ETH", "MAX_OPEN_TRADES": "2"}  # fmt: skip
    assert t._run(env, "testnet", print) == 0
    assert seen[0][0] == t.Config(("BTC", "ETH"), 2) and seen[0][1]["v"] == 2


def _testnet(ex: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *args: str) -> int:
    monkeypatch.setattr(t, "Binance", lambda *a: ex)
    monkeypatch.setattr(t.sys, "argv", ["trader.py", *args])
    env = {"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s", "START_EQUITY": "50", "TRADER_HOME": str(tmp_path),
           "COINS": "BTC,ETH"}  # fmt: skip
    return t._run(env, "testnet", print)


def test_testnet_commands_reach_every_listed_coin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """M18, M21, M24."""
    ex = two(btc="1", eth="1")
    assert _testnet(ex, tmp_path, monkeypatch, "testnet-flatten") == 0
    assert kinds(ex.c["BTCUSDT"]) == ["sell"] and kinds(ex.c["ETHUSDT"]) == ["sell"]
    ex = two()
    assert _testnet(ex, tmp_path, monkeypatch, "testnet-cycle") == 0
    assert kinds(ex.c["BTCUSDT"]) == kinds(ex.c["ETHUSDT"]) == ["buy", "oco", "cancel", "sell"]
    ex = two()
    assert _testnet(ex, tmp_path, monkeypatch, "testnet-cycle", "eth") == 0
    assert kinds(ex.c["BTCUSDT"]) == [] and kinds(ex.c["ETHUSDT"]) == ["buy", "oco", "cancel", "sell"]


def test_one_coin_failing_still_runs_the_others_and_exits_non_zero(tmp_path: Path,
                                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    """M20, M28, MC4-F-7, MC4-F-8."""
    ex = two()
    ex.c["BTCUSDT"].orders = [{"clientOrderId": "web_1"}]  # BTC: open order, cycle refused
    assert _testnet(ex, tmp_path, monkeypatch, "testnet-cycle") == 2
    assert kinds(ex.c["BTCUSDT"]) == [] and kinds(ex.c["ETHUSDT"]) == ["buy", "oco", "cancel", "sell"]
    ex = two(btc="1", eth="1")

    def down(*a: Any) -> Any:
        raise t.Ambiguous("timeout")

    monkeypatch.setattr(ex.c["BTCUSDT"], "filters", down)
    assert _testnet(ex, tmp_path, monkeypatch, "testnet-flatten") == 1
    assert kinds(ex.c["ETHUSDT"]) == ["sell"]
    ex = two(eth="1")
    ex.c["ETHUSDT"].sell_partial = True  # EXPIRED half sale: not a clean flatten
    assert _testnet(ex, tmp_path, monkeypatch, "testnet-flatten") == 1


def test_low_priced_coin_texts_use_plain_numbers(tmp_path: Path) -> None:
    """M33-M36: steps of 10 and a SMA note at the close's precision."""
    ex = Fake(usdt="50", price="104", base="XRP")
    ex.closes = [0.123456] * 170  # no signal; the note keeps the close's precision
    ex.f = {**FILTERS, "LOT_SIZE": {"minQty": "10", "maxQty": "9000000", "stepSize": "10"},
            "PRICE_FILTER": {"minPrice": "10", "maxPrice": "100000", "tickSize": "10"}}  # fmt: skip
    b = t.Bot(ex, tmp_path, Decimal(50), print, t.Config(("XRP",), 1))  # type: ignore[arg-type]
    assert b.step().endswith("SMA168 0.123456; equity 50.00")
    alerts: list[str] = []
    b = t.Bot(ex, tmp_path / "b", Decimal(50), alerts.append, t.Config(("XRP",), 1))  # type: ignore[arg-type]
    ex.bal["XRP"] = Decimal("25")
    st = t.migrate({"v": 2, "pos": {"XRPUSDT": {"entry": "100"}}})
    assert b._protect(st, t.market("XRP"), Decimal("25"), ex.f) == "protected"
    assert alerts[-1] == "Trader holds 20 XRP @ 100; take profit 110, stop 100."
    ex.orders, ex.locked, ex.bal["XRP"] = [], Decimal(0), Decimal("25")
    b._sell_all(st, t.market("XRP"), Decimal("25"), ex.f, Decimal(100), "test")
    assert "sold 20 XRP" in alerts[-1] and "E+" not in " ".join(alerts)


# --- MC5 repairs (Fable re-check at 7cfff33) ------------------------------------


def test_cycle_with_a_sale_not_filled_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """MC5-F-2 and the coin named in the line (MC5-F-6)."""
    ex = Fake(base="ETH", price="2000")
    ex.sell_partial = True  # the final sale EXPIRED half filled
    assert t.testnet_cycle(ex, "testnet", tmp_path, print, t.market("ETH")) == 1  # type: ignore[arg-type]
    assert "ETH: CYCLE FAILED" in capsys.readouterr().out


def test_cycle_refusal_names_the_coin(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ex = Fake(base="SOL", price="150")
    ex.orders = [{"clientOrderId": "web_1"}]
    assert t.testnet_cycle(ex, "testnet", tmp_path, print, t.market("SOL")) == 2  # type: ignore[arg-type]
    assert "SOL: refused: open orders exist" in capsys.readouterr().out


def test_each_coin_lets_a_crash_through() -> None:
    """Only TraderError is per coin; a bug still reaches main's crash alert."""
    def run(m: t.Market) -> int:
        raise RuntimeError("bug")

    with pytest.raises(RuntimeError):
        t.each_coin(["BTC", "ETH"], run)


def test_status_names_its_state_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                     capsys: pytest.CaptureFixture[str]) -> None:  # fmt: skip
    out = _status(Fake(), tmp_path, monkeypatch, capsys)
    assert out["state_file"] == str(tmp_path / "state" / "state.json") and out["state_found"] is False


@pytest.mark.parametrize("text", ['{"v": 2, "pending": [1]}', '{"v": 2, "pos": 5}'])
def test_status_survives_valid_json_of_the_wrong_shape(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                       capsys: pytest.CaptureFixture[str], text: str) -> None:  # fmt: skip
    """MC5-F-4."""
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "state.json").write_text(text)
    out = _status(Fake(), tmp_path, monkeypatch, capsys)
    assert out["state_error"] and out["state_found"] is True and out["usdt"] == "50"


def test_status_survives_an_unreadable_state_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                  capsys: pytest.CaptureFixture[str]) -> None:  # fmt: skip
    (tmp_path / "state" / "state.json").mkdir(parents=True)  # a folder where the file should be: OSError
    out = _status(Fake(), tmp_path, monkeypatch, capsys)
    assert out["state_error"].startswith(("IsADirectoryError", "PermissionError"))


# --- BTC regime gate (owner decision 2026-11-15) -------------------------------


REAL_GATE = t.btc_gate


class GateEx:
    """Serves 2,000 BTC hourly candles the way Binance pages them (max 1000, endTime)."""

    def __init__(self, closes: list[float], now_ms: int) -> None:
        n = len(closes)  # the last candle is still open, the one before it closed just now
        self.k = [[(i - n + 1) * HOUR + now_ms, 0, 0, 0, str(c), 0, (i - n + 2) * HOUR + now_ms - 1]
                  for i, c in enumerate(closes)]  # fmt: skip
        self.asked: list[tuple[str, int, int | None]] = []

    def klines(self, symbol: str, limit: int, end_ms: int | None = None) -> list[list[Any]]:
        self.asked.append((symbol, limit, end_ms))
        rows = [k for k in self.k if end_ms is None or k[0] <= end_ms]
        return rows[-limit:]


def test_btc_gate_uses_two_pages_and_the_1200_hour_mean() -> None:
    now = 10**13
    ex = GateEx([1.0] * 800 + [100.0] * 1199 + [130.0, 10**9], now)  # the open candle is ignored
    go, close, sma = REAL_GATE(ex, now)  # type: ignore[arg-type]
    assert [a[0] for a in ex.asked] == ["BTCUSDT", "BTCUSDT"]
    assert ex.asked[1][2] == ex.k[-1000][0] - 1  # second page ends just before the first
    assert (go, close) == (True, Decimal("130.0")) and sma == Decimal(100 * 1199 + 130) / 1200
    ex = GateEx([200.0] * 1000 + [100.0] * 1001, now)
    assert REAL_GATE(ex, now)[0] is False  # below its average: closed


def test_btc_gate_refuses_short_or_stale_history() -> None:
    now = 10**13
    with pytest.raises(t.TraderError, match="need 1200"):
        REAL_GATE(GateEx([1.0] * 1100, now), now)  # type: ignore[arg-type]
    with pytest.raises(t.TraderError, match="min old"):
        REAL_GATE(GateEx([1.0] * 2001, now - 3 * HOUR), now)  # type: ignore[arg-type]


def test_closed_btc_gate_buys_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ex = Fake()  # ETH-style signal present, but BTC is below its 50-day average
    monkeypatch.setattr(t, "btc_gate", lambda e, now: (False, Decimal("64000"), Decimal("71234.5678")))
    out = bot(tmp_path, ex).step()
    assert out == "flat; BTC close 64000 <= SMA1200 71235, no new trade; equity 50.00"
    assert ex.calls == []


def test_closed_btc_gate_still_protects_a_held_coin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ex = Fake(btc="0.0001")  # held without exits: protection runs before any gate
    monkeypatch.setattr(t, "btc_gate", lambda e, now: (False, Decimal(1), Decimal(2)))
    bot(tmp_path, ex).step()
    assert kinds(ex) == ["oco"]


def test_btc_gate_error_is_never_silent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(e: Any, now: int) -> Any:
        raise t.TraderError("BTC gate: no candles")
    ex = Fake()
    monkeypatch.setattr(t, "btc_gate", broken)
    with pytest.raises(t.TraderError, match="BTC gate"):
        bot(tmp_path, ex).step()
    assert ex.calls == []


def test_status_shows_the_btc_gate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                   capsys: pytest.CaptureFixture[str]) -> None:  # fmt: skip
    ex = Fake()
    monkeypatch.setattr(t, "btc_gate", lambda e, now: (False, Decimal("64000.5"), Decimal("71234.5678")))
    monkeypatch.setattr(t, "Binance", lambda *a: ex)
    monkeypatch.setattr(t.sys, "argv", ["trader.py", "status"])
    env = {"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s", "START_EQUITY": "50", "TRADER_HOME": str(tmp_path)}
    assert t._run(env, "testnet", print) == 0
    gate = json.loads(capsys.readouterr().out)["btc_gate"]
    assert gate == {"open": False, "close": "64000.5", "sma1200": "71234.6"}
    def broken(e: Any, now: int) -> Any:
        raise ValueError("bad reply")  # BG1-F-5: any error
    monkeypatch.setattr(t, "btc_gate", broken)
    assert t._run(env, "testnet", print) == 0  # status still prints balances and orders
    assert json.loads(capsys.readouterr().out)["btc_gate"] == {"open": None, "error": "ValueError: bad reply"}


def test_btc_gate_equal_to_average_is_closed() -> None:  # BG1-F-4: strictly above only
    now = 10**13
    assert REAL_GATE(GateEx([100.0] * 2001, now), now)[0] is False  # type: ignore[arg-type]


def test_btc_gate_read_failure_does_not_fail_a_step_without_a_buy(tmp_path: Path,
                                                                   monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    """BG1-F-2: no coin signals, so the gate is never read."""
    def broken(e: Any, now: int) -> Any:
        raise t.TraderError("BTC gate: no candles")
    ex = Fake()
    ex.closes = [100000.0] * 168 + [90000.0, 90000.0]
    monkeypatch.setattr(t, "btc_gate", broken)
    assert bot(tmp_path, ex).step().startswith("flat; close")


def test_real_btc_gate_through_the_bot_reads_live_public_data(tmp_path: Path,
                                                              monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    """BG1-F-1, BG1-F-3: the real gate, fed from PUBLIC (not the trading account)."""
    now = int(time.time() * 1000)
    monkeypatch.setattr(t, "btc_gate", REAL_GATE)
    assert t.PUBLIC.base == t.URLS["live"] and t.PUBLIC.key == ""
    pub = GateEx([100.0] * 1000 + [200.0] * 1000 + [50.0, 50.0], now)  # below its average: closed
    monkeypatch.setattr(t, "PUBLIC", pub)
    ex = Fake()
    own: list[int] = []  # klines asked of the trading account: the coin's own SMA168 only
    real = ex.klines
    monkeypatch.setattr(ex, "klines", lambda sym, n: own.append(n) or real(sym, n))
    out = bot(tmp_path, ex).step()
    assert out.startswith("flat; BTC close 50.0 <= SMA1200") and ex.calls == []
    assert len(pub.asked) == 2 and own == [t.SMA_HOURS + 2]  # gate pages came from PUBLIC
    pub.k = GateEx([100.0] * 2000 + [150.0, 150.0], now).k  # above: open, the buy goes ahead
    assert bot(tmp_path, ex).step() == "protected" and kinds(ex) == ["buy", "oco"]
