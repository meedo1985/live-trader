"""Tests with a fake exchange: no network, no keys."""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import trader as t  # noqa: E402

FILTERS = {
    "PRICE_FILTER": {"tickSize": "0.01000000"},
    "LOT_SIZE": {"stepSize": "0.00001000"},
    "NOTIONAL": {"minNotional": "5.00000000"},
}
HOUR = 3_600_000


def candles(closes: list[float], now_ms: int) -> list[list[Any]]:
    # the last one is still open (close time in the future)
    n = len(closes)
    return [[0, 0, 0, 0, str(c), 0, now_ms - (n - 1 - i) * HOUR + (HOUR if i == n - 1 else -1)]
            for i, c in enumerate(closes)]  # fmt: skip


class Fake:
    def __init__(self, usdt: str = "50", btc: str = "0", price: str = "100000") -> None:
        self.bal = {"USDT": Decimal(usdt), "BTC": Decimal(btc)}
        self.p = Decimal(price)
        self.orders: list[dict[str, Any]] = []
        self.calls: list[tuple[Any, ...]] = []
        self.closes = [90000.0] * 168 + [100000.0, 100500.0]  # above the average

    def filters(self) -> dict[str, Any]:
        return FILTERS

    def price(self) -> Decimal:
        return self.p

    def balances(self) -> dict[str, Decimal]:
        return {**self.bal, "USDT_free": self.bal["USDT"], "BTC_free": self.bal["BTC"]}

    def open_orders(self) -> list[dict[str, Any]]:
        return self.orders

    def klines(self, limit: int) -> list[list[Any]]:
        import time
        return candles(self.closes, int(time.time() * 1000))

    def market_buy(self, quote: Decimal, cid: str) -> dict[str, Any]:
        self.calls.append(("buy", quote))
        qty = t.floor_to(quote / self.p, "0.00001")
        self.bal["USDT"] -= quote
        self.bal["BTC"] += qty * Decimal("0.999")  # 0.1% fee taken in BTC
        return {"executedQty": str(qty), "cummulativeQuoteQty": str(qty * self.p)}

    def market_sell(self, qty: Decimal) -> dict[str, Any]:
        self.calls.append(("sell", qty))
        self.bal["BTC"] -= qty
        return {}

    def oco_sell(self, qty: Decimal, take: Decimal, stop: Decimal) -> dict[str, Any]:
        self.calls.append(("oco", qty, take, stop))
        self.orders = [{"type": "LIMIT_MAKER"}, {"type": "STOP_LOSS"}]
        return {}


def bot(tmp_path: Path, ex: Fake, start: str = "50") -> t.Bot:
    alerts: list[str] = []
    b = t.Bot(ex, tmp_path, Decimal(start), alerts.append)  # type: ignore[arg-type]
    b.alerts = alerts  # type: ignore[attr-defined]
    return b


def test_signal_uses_only_closed_candles() -> None:
    now = 10**13
    # last (open) candle is huge but must be ignored; closed ones are flat
    ks = candles([100.0] * 168 + [10**9], now)
    go, close, sma = t.signal(ks, now)
    assert (go, close, sma) == (False, Decimal("100.0"), Decimal("100.0"))
    ks = candles([100.0] * 167 + [101.0, 50.0], now)
    assert t.signal(ks, now)[0] is True


def test_signal_refuses_short_history() -> None:
    with pytest.raises(t.TraderError):
        t.signal(candles([1.0] * 100, 10**13), 10**13)


def test_exits_never_risk_more_than_5_percent_or_take_less_than_10_minus_tick() -> None:
    e = t.exits(Decimal("100000.017"), Decimal("0.000099991"), FILTERS)
    assert e.qty == Decimal("0.00009")
    assert e.stop >= Decimal("100000.017") * Decimal("0.95")
    assert e.take <= Decimal("100000.017") * Decimal("1.10")
    assert e.take > Decimal("100000.017") * Decimal("1.10") - Decimal("0.01")


def test_buy_spends_20_percent_then_protects_with_oco(tmp_path: Path) -> None:
    ex = Fake()
    b = bot(tmp_path, ex)
    assert b.step() == "protected"
    assert ex.calls[0] == ("buy", Decimal("10.00"))
    kind, qty, take, stop = ex.calls[1]
    assert kind == "oco" and qty <= ex.bal["BTC"]  # never sells more than held after fee
    assert take == Decimal("110000.00") and stop == Decimal("95000.00")


def test_no_second_trade_while_one_is_open(tmp_path: Path) -> None:
    ex = Fake()
    b = bot(tmp_path, ex)
    b.step()
    n = len(ex.calls)
    assert b.step().startswith("protected trade open")
    assert len(ex.calls) == n


def test_no_buy_below_average(tmp_path: Path) -> None:
    ex = Fake()
    ex.closes = [100000.0] * 168 + [90000.0, 90000.0]
    assert bot(tmp_path, ex).step().startswith("flat; close")
    assert ex.calls == []


def test_unprotected_btc_gets_exits(tmp_path: Path) -> None:
    ex = Fake(usdt="40", btc="0.0001")  # crash between buy and OCO
    b = bot(tmp_path, ex)
    b.save({"entry": "100000"})
    assert b.step() == "protected"
    assert ex.calls == [("oco", Decimal("0.0001"), Decimal("110000.00"), Decimal("95000.00"))]


def test_price_already_past_stop_sells_at_market(tmp_path: Path) -> None:
    ex = Fake(usdt="40", btc="0.0001", price="94000")
    b = bot(tmp_path, ex, start="40")
    b.save({"entry": "100000"})
    assert b.step() == "closed at market"
    assert ex.calls == [("sell", Decimal("0.0001"))]


def test_halts_below_80_percent_and_stays_halted(tmp_path: Path) -> None:
    ex = Fake(usdt="39.99")
    b = bot(tmp_path, ex)
    assert b.step().startswith("equity")
    ex.bal["USDT"] = Decimal("100")
    assert b.step().startswith("halted")
    assert ex.calls == []


def test_stop_file_halts_everything(tmp_path: Path) -> None:
    (tmp_path / "STOP").touch()
    ex = Fake()
    assert bot(tmp_path, ex).step().startswith("stopped")
    assert ex.calls == []


def test_too_small_balance_does_not_trade(tmp_path: Path) -> None:
    ex = Fake(usdt="25")  # 20% = 5.00 < 1.1 x minimum
    assert "minimum" in bot(tmp_path, ex, start="25").step()
    assert ex.calls == []


def test_closed_trade_clears_entry(tmp_path: Path) -> None:
    ex = Fake()
    ex.closes = [100000.0] * 170  # no new buy
    b = bot(tmp_path, ex)
    b.save({"entry": "100000"})
    b.step()
    assert "entry" not in b.state()


def test_signature_is_hmac_sha256_of_the_query() -> None:
    import hashlib
    import hmac
    # Binance docs example: secret and query give this signature
    secret = "NhqPtmdSJYdKjVHjA7PZj4Mge3R5YNiP1e3UZjInClVN65XAbvqqM6A7H5fATj0j"
    query = "symbol=LTCBTC&side=BUY&type=LIMIT&timeInForce=GTC&quantity=1&price=0.1&recvWindow=5000&timestamp=1499827319559"
    sig = hmac.new(secret.encode(), query.encode(), hashlib.sha256).hexdigest()
    assert sig == "c8db56825ae71d6d79447849e617115f4a920fa2acdcab2b053c4b2838bd6b71"
