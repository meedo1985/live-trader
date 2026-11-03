"""Tests with a fake exchange: no network, no keys. Fault-injection cases
cover the Sol review findings LT1-S-1..12."""

from __future__ import annotations

import sys
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import trader as t  # noqa: E402

FILTERS = {
    "PRICE_FILTER": {"minPrice": "0.01", "maxPrice": "1000000", "tickSize": "0.01000000"},
    "LOT_SIZE": {"minQty": "0.00001", "stepSize": "0.00001000"},
    "NOTIONAL": {"minNotional": "5.00000000"},
    "PERCENT_PRICE_BY_SIDE": {"askMultiplierUp": "5", "askMultiplierDown": "0.2"},
}
HOUR = 3_600_000


def candles(closes: list[float], now_ms: int) -> list[list[Any]]:
    # the last candle is still open (close time in the future)
    n = len(closes)
    return [[0, 0, 0, 0, str(c), 0, now_ms - (n - 1 - i) * HOUR + (HOUR if i == n - 1 else -1)]
            for i, c in enumerate(closes)]  # fmt: skip


class Fake:
    def __init__(self, usdt: str = "50", btc: str = "0", price: str = "100000") -> None:
        self.bal = {"USDT": Decimal(usdt), "BTC": Decimal(btc)}
        self.p = Decimal(price)
        self.orders: list[dict[str, Any]] = []
        self.calls: list[tuple[Any, ...]] = []
        self.placed: dict[str, dict[str, Any]] = {}
        self.closes = [90000.0] * 168 + [100000.0, 100500.0]  # above the average
        self.buy_fails = self.buy_lost = self.oco_fails = self.sell_partial = False

    def filters(self) -> dict[str, Any]:
        return FILTERS

    def price(self) -> Decimal:
        return self.p

    def balances(self) -> dict[str, Decimal]:
        return {**self.bal, "USDT_free": self.bal["USDT"], "BTC_free": self.bal["BTC"]}

    def open_orders(self) -> list[dict[str, Any]]:
        return self.orders

    def klines(self, limit: int) -> list[list[Any]]:
        return candles(self.closes, int(time.time() * 1000))

    def get_order(self, cid: str) -> dict[str, Any]:
        if cid not in self.placed:
            raise t.UnknownOrder(cid)
        return self.placed[cid]

    def market_buy(self, quote: Decimal, cid: str) -> dict[str, Any]:
        self.calls.append(("buy", quote))
        if self.buy_fails:
            raise t.TraderError("HTTP 400 rejected")
        qty = t.floor_to(quote / self.p, "0.00001")
        self.bal["USDT"] -= qty * self.p
        self.bal["BTC"] += qty * Decimal("0.999")  # 0.1% fee taken in BTC
        self.placed[cid] = {"status": "FILLED", "executedQty": str(qty),
                            "cummulativeQuoteQty": str(qty * self.p)}  # fmt: skip
        if self.buy_lost:
            raise t.TraderError("timeout")  # executed, reply lost
        return self.placed[cid]

    def market_sell(self, qty: Decimal, cid: str) -> dict[str, Any]:
        self.calls.append(("sell", qty))
        done = qty / 2 if self.sell_partial else qty
        self.bal["BTC"] -= done
        self.placed[cid] = {"status": "EXPIRED" if self.sell_partial else "FILLED",
                            "executedQty": str(done)}  # fmt: skip
        return self.placed[cid]

    def oco_sell(self, qty: Decimal, take: Decimal, stop: Decimal, tag: str) -> dict[str, Any]:
        self.calls.append(("oco", qty, take, stop))
        if self.oco_fails:
            raise t.TraderError("HTTP 400 Order would immediately match")
        self.bal["BTC"] -= qty  # locked by the OCO
        self.orders = [
            {"type": "LIMIT_MAKER", "side": "SELL", "orderListId": 7, "clientOrderId": t.TP_ID + tag},
            {"type": "STOP_LOSS", "side": "SELL", "orderListId": 7, "clientOrderId": t.SL_ID + tag},
        ]
        return {}


def bot(tmp_path: Path, ex: Fake, start: str = "50") -> t.Bot:
    alerts: list[str] = []
    b = t.Bot(ex, tmp_path, Decimal(start), alerts.append)  # type: ignore[arg-type]
    b.alerts = alerts  # type: ignore[attr-defined]
    return b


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


def test_signature_matches_binance_docs_example() -> None:
    # Binance Spot API docs, SIGNED endpoint example (HMAC-SHA256)
    import hashlib
    import hmac

    secret = "NhqPtmdSJYdKjVHjA7PZj4Mge3R5YNiP1e3UZjInClVN65XAbvqqM6A7H5fATj0j"
    body = ("symbol=LTCBTC&side=BUY&type=LIMIT&timeInForce=GTC&quantity=1&price=0.1"
            "&recvWindow=5000&timestamp=1499827319559")
    sig = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    assert sig == "c8db56825ae71d6d79447849e617115f4a920fa2acdcab2b053c4b2838bd6b71"


def test_query_signs_exactly_what_it_sends(monkeypatch: pytest.MonkeyPatch) -> None:
    import hashlib
    import hmac

    monkeypatch.setattr(t.time, "time", lambda: 1499827319.559)
    q = t.Binance("x", "k", "secret").query({"symbol": "BTCUSDT", "side": "BUY"}, True)
    body, sig = q.rsplit("&signature=", 1)
    assert body == "symbol=BTCUSDT&side=BUY&timestamp=1499827319559&recvWindow=5000"
    assert sig == hmac.new(b"secret", body.encode(), hashlib.sha256).hexdigest()
    assert t.Binance("x", "k", "secret").query({"a": 1}, False) == "a=1"  # unsigned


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
    assert "entry" not in b.state()


# --- LT1-S-1, S-7: protection fails -> verified market sell -------------------


def test_rejected_oco_sells_at_market_and_verifies(tmp_path: Path) -> None:
    ex = Fake()
    ex.oco_fails = True
    b = bot(tmp_path, ex)
    assert b.step() == "closed at market"
    assert [c[0] for c in ex.calls] == ["buy", "oco", "sell"]


def test_incomplete_sell_is_reported_and_retried_next_step(tmp_path: Path) -> None:
    ex = Fake(usdt="40", btc="0.0002", price="94000")  # already past the stop
    ex.sell_partial = True  # half sells; the other half (~9.4 USDT) is still sellable
    b = bot(tmp_path, ex, start="40")
    b.save({"entry": "100000"})
    assert b.step() == "sell incomplete (EXPIRED)"
    assert any("Check Binance" in a for a in b.alerts)  # type: ignore[attr-defined]
    ex.sell_partial = False
    assert b.step() == "closed at market"  # the remaining BTC is sold next step


# --- LT1-S-2: buy reply lost --------------------------------------------------


def test_lost_buy_reply_is_settled_from_binance(tmp_path: Path) -> None:
    ex = Fake()
    ex.buy_lost = True
    b = bot(tmp_path, ex)
    assert b.step() == "protected"  # asked Binance, found the fill, protected it
    assert [c[0] for c in ex.calls] == ["buy", "oco"]
    assert Decimal(b.state()["entry"]) == Decimal("100000")


def test_pending_buy_from_a_crash_is_settled_before_anything_else(tmp_path: Path) -> None:
    ex = Fake()
    b = bot(tmp_path, ex)
    ex.market_buy(Decimal("10.00"), "lt-buy-crashed")  # executed; process then died
    ex.calls.clear()
    b.save({"pending_buy": "lt-buy-crashed"})
    assert b.step() == "protected"
    assert [c[0] for c in ex.calls] == ["oco"]  # no second buy
    assert Decimal(b.state()["entry"]) == Decimal("100000")


def test_rejected_buy_clears_pending_and_stays_flat(tmp_path: Path) -> None:
    ex = Fake()
    ex.buy_fails = True
    b = bot(tmp_path, ex)
    assert b.step() == "flat; buy did not fill"
    assert "pending_buy" not in b.state()


# --- LT1-S-3: protection must be placeable before buying ----------------------


def test_no_buy_when_the_exits_would_be_below_minimums(tmp_path: Path) -> None:
    ex = Fake(usdt="28")  # 20% = 5.60: stop leg ~5.3 < 5 x 1.05 after fee and rounding
    out = bot(tmp_path, ex, start="28").step()
    assert out.startswith("flat; a 5.60 USDT trade could not be protected")
    assert ex.calls == []


def test_problems_lists_filter_violations() -> None:
    e = t.Exits(Decimal("0.00004"), Decimal("110000"), Decimal("95000"))
    assert any("minimum order" in p for p in t.problems(e, FILTERS, Decimal("100000")))
    e = t.Exits(Decimal("0.0001"), Decimal("110000"), Decimal("95000"))
    assert t.problems(e, FILTERS, Decimal("100000")) == []
    assert any("not between" in p for p in t.problems(e, FILTERS, Decimal("111000")))


# --- LT1-S-4: only the bot's own OCO counts -----------------------------------


def test_foreign_open_order_pauses_without_action(tmp_path: Path) -> None:
    ex = Fake()
    ex.orders = [{"type": "LIMIT", "side": "BUY", "orderListId": -1, "clientOrderId": "web_123"}]
    b = bot(tmp_path, ex)
    assert b.step().startswith("paused: open orders not placed by this bot")
    assert ex.calls == []


def test_lone_take_profit_is_not_protection(tmp_path: Path) -> None:
    ex = Fake()
    ex.orders = [{"type": "LIMIT_MAKER", "side": "SELL", "orderListId": 7, "clientOrderId": "lt-tp-x"}]
    assert bot(tmp_path, ex).step().startswith("paused: incomplete protection")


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


def test_halt_below_80_percent_stays_but_still_protects(tmp_path: Path) -> None:
    ex = Fake(usdt="39.99")
    b = bot(tmp_path, ex)
    assert b.step().startswith("equity")
    ex.bal["USDT"] = Decimal("100")
    assert "halted" in b.step()
    ex.bal["BTC"] = Decimal("0.0001")
    b.save({**b.state(), "entry": "100000"})
    assert b.step() == "protected"
    assert [c[0] for c in ex.calls] == ["oco"]


# --- LT1-S-6, S-8: one process; state written before money moves --------------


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
