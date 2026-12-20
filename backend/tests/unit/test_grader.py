"""Tests for the signal grading logic (R-multiple computation)."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.unit


def compute_r_multiple(
    direction: str,
    entry: float,
    stop_loss: float,
    exit_price: float,
) -> float:
    """Mirror of the grader's R-multiple formula, kept in sync with app/workers/grader.py.

    R = (profit or loss in price) / (risk in price), signed by direction.
    """
    risk = abs(entry - stop_loss)
    if risk == 0:
        return 0.0
    move = exit_price - entry if direction == "BUY" else entry - exit_price
    return round(move / risk, 2)


class TestRMultiple:
    def test_buy_winner_one_r(self) -> None:
        # Entry 100, SL 99 (risk 1), exit 101 -> +1R
        assert compute_r_multiple("BUY", 100, 99, 101) == 1.0

    def test_buy_loser_one_r(self) -> None:
        assert compute_r_multiple("BUY", 100, 99, 99) == -1.0

    def test_sell_winner_one_r(self) -> None:
        assert compute_r_multiple("SELL", 100, 101, 99) == 1.0

    def test_sell_loser_one_r(self) -> None:
        assert compute_r_multiple("SELL", 100, 101, 101) == -1.0

    def test_buy_two_r(self) -> None:
        assert compute_r_multiple("BUY", 100, 98, 104) == 2.0

    def test_breakeven(self) -> None:
        assert compute_r_multiple("BUY", 100, 99, 100) == 0.0

    def test_zero_risk_returns_zero(self) -> None:
        assert compute_r_multiple("BUY", 100, 100, 105) == 0.0

    def test_fractional_r(self) -> None:
        # Risk 2, move 1 -> 0.5R
        assert compute_r_multiple("BUY", 100, 98, 101) == 0.5

    def test_gold_typical_trade(self) -> None:
        # XAUUSD: entry 2650, SL 2645 (risk 5), TP1 2660 (10) -> +2R
        assert compute_r_multiple("BUY", 2650.0, 2645.0, 2660.0) == 2.0


class TestGradeClassification:
    """Grade from price movement relative to TP1/TP2/SL."""

    @staticmethod
    def classify(direction: str, sl: float, tp1: float, tp2: float | None, price: float) -> str:
        if direction == "BUY":
            favorable, adverse = price >= tp1, price <= sl
            hit_tp2 = tp2 is not None and price >= tp2
        else:
            favorable, adverse = price <= tp1, price >= sl
            hit_tp2 = tp2 is not None and price <= tp2
        if adverse:
            return "SL"
        if hit_tp2:
            return "TP2"
        if favorable:
            return "TP1"
        return "OPEN"

    def test_buy_sl_hit(self) -> None:
        assert self.classify("BUY", 99, 102, 104, 98.5) == "SL"

    def test_buy_tp1_hit(self) -> None:
        assert self.classify("BUY", 99, 102, 104, 102.5) == "TP1"

    def test_buy_tp2_hit(self) -> None:
        assert self.classify("BUY", 99, 102, 104, 105) == "TP2"

    def test_buy_still_open(self) -> None:
        assert self.classify("BUY", 99, 102, 104, 101) == "OPEN"

    def test_sell_sl_hit(self) -> None:
        assert self.classify("SELL", 101, 98, 96, 101.5) == "SL"

    def test_sell_tp1_hit(self) -> None:
        assert self.classify("SELL", 101, 98, 96, 97.5) == "TP1"

    def test_sell_tp2_hit(self) -> None:
        assert self.classify("SELL", 101, 98, 96, 95) == "TP2"

    def test_sell_still_open(self) -> None:
        assert self.classify("SELL", 101, 98, 96, 99) == "OPEN"

    def test_no_tp2_defined(self) -> None:
        assert self.classify("BUY", 99, 102, None, 103) == "TP1"
