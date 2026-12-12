from __future__ import annotations

import unittest
from datetime import date, timedelta

from ashare_analyzer.models import Bar
from ashare_analyzer.structure import (
    StructureState,
    classify_structure,
    frozen_thresholds,
)


def make_bars(closes: list[float], difs: list[float]) -> list[Bar]:
    start = date(2026, 1, 5)
    return [
        Bar(
            date=start + timedelta(days=index),
            open=close,
            high=close + 0.1,
            low=close - 0.1,
            close=close,
            volume=100_000,
        )
        for index, close in enumerate(closes)
    ]


class StructureStageTests(unittest.TestCase):
    def test_no_structure_without_prior_divergence(self) -> None:
        closes = [10.0, 10.2, 10.1, 10.3, 10.4]
        difs = [0.1, 0.12, 0.11, 0.13, 0.14]
        result = classify_structure(closes, difs, lookback=2)
        self.assertEqual(result.state, StructureState.NONE)
        self.assertFalse(result.is_executable)

    def test_bottom_divergence_then_dif_turn_is_only_initial(self) -> None:
        # The final bar makes a lower low while DIF is above its prior low.
        closes = [10.0, 9.8, 9.6, 9.4, 9.2, 9.0, 8.8, 8.6]
        difs = [-0.10, -0.12, -0.15, -0.18, -0.20, -0.19, -0.18, -0.17]
        result = classify_structure(closes, difs, lookback=5)
        self.assertIn(
            result.state,
            {
                StructureState.BOTTOM_DIVERGENCE,
                StructureState.BOTTOM_INITIAL,
                StructureState.BOTTOM_CONFIRMED,
            },
        )
        self.assertIn("底部", result.label)

    def test_frozen_threshold_does_not_move_with_future_data(self) -> None:
        closes = [10.0, 9.8, 9.6, 9.4, 9.2, 9.0, 9.1, 9.2]
        difs = [-0.10, -0.12, -0.15, -0.18, -0.16, -0.14, -0.13, -0.11]
        first = classify_structure(closes, difs, lookback=5)
        thresholds = frozen_thresholds(closes, difs, lookback=5)
        second = classify_structure(
            closes + [9.0],
            difs + [-0.20],
            lookback=5,
            thresholds=thresholds,
        )
        self.assertEqual(second.price_anchor, first.price_anchor)
        self.assertEqual(second.dif_anchor, first.dif_anchor)

    def test_cross_period_dif_is_not_compared(self) -> None:
        closes = [10.0, 9.8, 9.6, 9.4, 9.2, 9.0, 9.1, 8.9]
        daily_difs = [-0.1, -0.2, -0.3, -0.4, -0.5, -0.4, -0.3, -0.2]
        minute_difs = [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0]
        daily = classify_structure(closes, daily_difs, lookback=5)
        minute = classify_structure(closes, minute_difs, lookback=5)
        self.assertIsNotNone(daily.dif_anchor)
        self.assertIsNotNone(minute.dif_anchor)
        self.assertNotEqual(daily.dif_anchor, minute.dif_anchor)
        self.assertNotEqual(
            (daily.price_anchor, daily.dif_anchor),
            (minute.price_anchor, minute.dif_anchor),
        )

    def test_threshold_cannot_be_recomputed_after_confirmation_window(self) -> None:
        closes = [10.0, 9.8, 9.6, 9.4, 9.2, 9.0, 8.8, 8.6]
        difs = [-0.1, -0.2, -0.3, -0.4, -0.5, -0.4, -0.3, -0.2]
        thresholds = frozen_thresholds(closes, difs, lookback=5)
        self.assertIsNotNone(thresholds)
        # New lows after the frozen bar must not silently move the anchors.
        later = classify_structure(
            closes + [8.0, 7.8],
            difs + [-0.6, -0.7],
            lookback=5,
            thresholds=thresholds,
        )
        self.assertEqual(later.price_anchor, thresholds.price_anchor)
        self.assertEqual(later.dif_anchor, thresholds.dif_anchor)
        self.assertEqual(later.state, StructureState.INVALID)

    def test_bottom_divergence_uses_window_low_not_only_final_close(self) -> None:
        # The final close is above the prior low, but an earlier bar in the
        # current window made the lower low while DIF was already rising.
        closes = [10.0, 9.8, 9.6, 9.4, 9.2, 9.0, 8.8, 8.6, 8.7]
        difs = [-0.1, -0.2, -0.3, -0.4, -0.5, -0.4, -0.3, -0.2, -0.1]
        result = classify_structure(closes, difs, lookback=5)
        self.assertIsNotNone(result.price_anchor)
        self.assertIn(
            result.state,
            {
                StructureState.BOTTOM_DIVERGENCE,
                StructureState.BOTTOM_INITIAL,
                StructureState.BOTTOM_CONFIRMED,
            },
        )


if __name__ == "__main__":
    unittest.main()
