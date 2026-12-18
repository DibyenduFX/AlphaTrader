"""Unit tests for the support/resistance engine."""

from __future__ import annotations

import unittest

from trading_stack.levels import (
    Candle,
    DepthLevel,
    OptionQuote,
    OrderBook,
    Trade,
    absorption_levels,
    anchored_vwap,
    depth_imbalance,
    depth_wall_levels,
    find_levels,
    max_pain,
    nearest_level,
    option_levels,
    reference_levels,
    swing_levels,
    volume_profile,
)


def candle(ts: int, o: float, h: float, l: float, c: float, v: float = 1000) -> Candle:
    return Candle(ts=ts, open=o, high=h, low=l, close=c, volume=v)


SWING_CANDLES = [
    candle(0, 100, 102, 98, 101),
    candle(1, 101, 104, 100, 103),
    candle(2, 103, 106, 102, 105),
    candle(3, 105, 110, 104, 108),
    candle(4, 108, 120, 107, 110),
    candle(5, 110, 112, 105, 106),
    candle(6, 106, 108, 100, 101),
    candle(7, 101, 103, 95, 96),
    candle(8, 96, 98, 90, 91),
    candle(9, 91, 93, 85, 86),
    candle(10, 86, 88, 80, 82),
    candle(11, 82, 90, 81, 88),
    candle(12, 88, 95, 87, 93),
    candle(13, 93, 98, 92, 96),
    candle(14, 96, 100, 95, 99),
]


class SwingLevelTests(unittest.TestCase):
    def test_finds_peak_and_trough(self):
        levels = swing_levels(SWING_CANDLES, left=2, right=2)
        prices = [level.price for level in levels]
        self.assertTrue(any(abs(price - 120) < 0.5 for price in prices))
        self.assertTrue(any(abs(price - 80) < 0.5 for price in prices))
        kinds = {round(level.price): level.kind for level in levels}
        self.assertEqual(kinds[120], "resistance")
        self.assertEqual(kinds[80], "support")

    def test_needs_enough_candles(self):
        self.assertEqual(swing_levels(SWING_CANDLES[:4]), [])


class VolumeProfileTests(unittest.TestCase):
    def test_poc_and_value_area(self):
        candles = (
            [candle(i, 100, 101, 99, 100, 1000) for i in range(20)]
            + [
                candle(20, 90, 91, 89, 90, 50),
                candle(21, 90, 91, 89, 90, 50),
                candle(22, 110, 111, 109, 110, 50),
                candle(23, 110, 111, 109, 110, 50),
            ]
        )
        profile = volume_profile(candles, bins=22)
        self.assertIsNotNone(profile)
        assert profile is not None
        self.assertGreater(profile.poc, 99)
        self.assertLess(profile.poc, 101)
        self.assertLessEqual(profile.val, profile.poc)
        self.assertGreaterEqual(profile.vah, profile.poc)
        self.assertTrue(any(abs(price - 100) <= 1 for price in profile.hvn))

    def test_flat_market_returns_single_bin(self):
        profile = volume_profile([candle(0, 100, 100, 100, 100, 10)])
        assert profile is not None
        self.assertEqual(profile.poc, 100)
        self.assertEqual(profile.bin_size, 0.0)


class VwapTests(unittest.TestCase):
    def test_anchored_vwap(self):
        candles = [
            candle(0, 100, 100, 100, 100, 10),
            candle(1, 110, 110, 110, 110, 10),
        ]
        self.assertAlmostEqual(anchored_vwap(candles), 105.0)

    def test_anchor_skips_history(self):
        candles = [
            candle(0, 50, 50, 50, 50, 999),
            candle(1, 100, 100, 100, 100, 10),
            candle(2, 110, 110, 110, 110, 10),
        ]
        self.assertAlmostEqual(anchored_vwap(candles, anchor=1), 105.0)


class ReferenceLevelTests(unittest.TestCase):
    def test_previous_day_and_round_numbers(self):
        prev_day = candle(0, 100, 110, 90, 105)
        levels = reference_levels(prev_day, last_close=105, round_step=50)
        prices = [level.price for level in levels]
        for expected in (110, 90, 105, 100):
            self.assertIn(expected, prices)


class DepthTests(unittest.TestCase):
    def setUp(self):
        self.book = OrderBook(
            ts=1,
            bids=(
                DepthLevel(99.5, 100),
                DepthLevel(99.0, 50),
                DepthLevel(98.5, 1200),
            ),
            asks=(
                DepthLevel(100.5, 80),
                DepthLevel(101.0, 900),
                DepthLevel(101.5, 60),
            ),
        )

    def test_walls(self):
        levels = depth_wall_levels(self.book, wall_multiple=5)
        found = {(level.price, level.kind) for level in levels}
        self.assertIn((98.5, "support"), found)
        self.assertIn((101.0, "resistance"), found)

    def test_imbalance(self):
        balanced = OrderBook(
            ts=1,
            bids=(DepthLevel(99, 100),),
            asks=(DepthLevel(101, 100),),
        )
        self.assertAlmostEqual(depth_imbalance(balanced), 0.0)

        bid_heavy = OrderBook(
            ts=1,
            bids=(DepthLevel(99, 300),),
            asks=(DepthLevel(101, 100),),
        )
        self.assertAlmostEqual(depth_imbalance(bid_heavy), 0.5)


class AbsorptionTests(unittest.TestCase):
    def test_selling_absorbed_is_support(self):
        trades = [Trade(ts=i, price=100, qty=10, side="sell") for i in range(1, 6)]
        levels = absorption_levels(trades, window_seconds=60)
        self.assertTrue(any(level.price == 100 and level.kind == "support" for level in levels))

    def test_buying_absorbed_is_resistance(self):
        trades = [Trade(ts=i, price=110, qty=10, side="buy") for i in range(1, 6)]
        levels = absorption_levels(trades, window_seconds=60)
        self.assertTrue(
            any(level.price == 110 and level.kind == "resistance" for level in levels)
        )


class OptionTests(unittest.TestCase):
    def setUp(self):
        self.chain = [
            OptionQuote(19000, call_oi=100, put_oi=1000),
            OptionQuote(20000, call_oi=500, put_oi=500),
            OptionQuote(21000, call_oi=1200, put_oi=100),
        ]

    def test_max_pain(self):
        self.assertEqual(max_pain(self.chain), 20000)

    def test_oi_walls(self):
        levels = option_levels(self.chain)
        found = {(level.price, level.kind) for level in levels}
        self.assertIn((19000, "support"), found)
        self.assertIn((21000, "resistance"), found)


class CompositeTests(unittest.TestCase):
    def test_multiple_sources_rank_higher(self):
        prev_day = candle(100, 100, 110, 80.5, 101)
        book = OrderBook(
            ts=1,
            bids=(
                DepthLevel(80.2, 1000),
                DepthLevel(99.0, 100),
                DepthLevel(98.5, 50),
            ),
            asks=(
                DepthLevel(101.0, 80),
                DepthLevel(102.0, 90),
                DepthLevel(103.0, 60),
            ),
        )
        chain = [
            OptionQuote(80, call_oi=100, put_oi=1000),
            OptionQuote(100, call_oi=500, put_oi=500),
            OptionQuote(120, call_oi=1000, put_oi=100),
        ]
        trades = [Trade(ts=i, price=80, qty=10, side="sell") for i in range(1, 6)]

        levels = find_levels(
            SWING_CANDLES,
            book=book,
            trades=trades,
            chain=chain,
            prev_day=prev_day,
            round_step=10,
        )
        self.assertTrue(levels)
        near_80 = nearest_level(levels, 80)
        assert near_80 is not None
        self.assertLess(abs(near_80.price - 80), 1.5)
        self.assertGreaterEqual(len(near_80.sources), 4)

    def test_empty_candles(self):
        self.assertEqual(find_levels([]), [])


if __name__ == "__main__":
    unittest.main()
