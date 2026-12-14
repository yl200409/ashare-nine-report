from __future__ import annotations

import unittest

from ashare_analyzer.position import (
    MARKET_ZONES,
    PositionInputs,
    calculate_position,
    market_cap_from_channel,
)


class PositionStageTests(unittest.TestCase):
    def test_market_zero_overrides_every_stock_signal(self) -> None:
        result = calculate_position(
            PositionInputs(
                market_zone="below_all",
                market_cap_pct=0,
                trend_base_pct=80,
                structure_cap_pct=30,
                fundamental_adjustment_pct=30,
                single_stock_cap_pct=30,
            )
        )
        self.assertEqual(result.execution_pct, 0)
        self.assertEqual(result.binding_constraint, "market")

    def test_single_stock_cap_is_never_exceeded(self) -> None:
        result = calculate_position(
            PositionInputs(
                market_zone="above_all",
                market_cap_pct=100,
                trend_base_pct=80,
                structure_cap_pct=80,
                fundamental_adjustment_pct=80,
                single_stock_cap_pct=30,
            )
        )
        self.assertEqual(result.execution_pct, 30)
        self.assertEqual(result.binding_constraint, "single_stock")

    def test_market_zones_are_named_and_bounded(self) -> None:
        self.assertEqual(set(MARKET_ZONES), {
            "above_all", "long_up_short_down", "short_up_long_down",
            "short_down_long_up", "below_all", "mixed", "insufficient_data",
        })
        self.assertEqual(MARKET_ZONES["below_all"], 0)
        self.assertEqual(MARKET_ZONES["above_all"], 80)
        self.assertEqual(MARKET_ZONES["long_up_short_down"], 60)

    def test_invalid_percentage_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            calculate_position(
                PositionInputs(
                    market_zone="above_all",
                    market_cap_pct=101,
                    trend_base_pct=30,
                    structure_cap_pct=30,
                    fundamental_adjustment_pct=30,
                    single_stock_cap_pct=30,
                )
            )

    def test_index_below_all_four_lines_forces_zero(self) -> None:
        cap = market_cap_from_channel(
            close=3500,
            short_high=3600,
            short_low=3550,
            long_high=3700,
            long_low=3650,
        )
        self.assertEqual(cap.zone, "below_all")
        self.assertEqual(cap.cap_pct, 0)

    def test_index_above_all_four_lines_uses_trend_cap(self) -> None:
        cap = market_cap_from_channel(
            close=3900,
            short_high=3700,
            short_low=3650,
            long_high=3800,
            long_low=3750,
        )
        self.assertEqual(cap.zone, "above_all")
        self.assertEqual(cap.cap_pct, 80)

    def test_index_long_up_short_down_uses_sixty_percent_cap(self) -> None:
        cap = market_cap_from_channel(
            close=3900,
            short_high=4000,
            short_low=3800,
            long_high=3700,
            long_low=3600,
        )
        self.assertEqual(cap.zone, "long_up_short_down")
        self.assertEqual(cap.cap_pct, 60)

    def test_index_short_down_long_up_uses_twenty_percent_cap(self) -> None:
        cap = market_cap_from_channel(
            close=3500,
            short_high=3700,
            short_low=3600,
            long_high=3800,
            long_low=3400,
        )
        self.assertEqual(cap.zone, "short_down_long_up")
        self.assertEqual(cap.cap_pct, 20)
