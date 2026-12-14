from __future__ import annotations

import unittest
from datetime import date, timedelta

from ashare_analyzer.divergence import (
    DivergenceStatus,
    analyze_divergence,
    normalize_dif,
)


def dates(count: int) -> list[date]:
    start = date(2026, 1, 5)
    return [start + timedelta(days=index) for index in range(count)]


class DivergenceStageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.closes = [
            10.0, 10.1, 10.2, 10.4, 10.6, 10.5, 10.3, 10.2, 10.7, 11.0, 10.95
        ]
        self.difs = [-1.0, -0.5, 0.2, 0.5, 0.8, 0.4, -0.1, -0.2, 0.1, 0.3, 0.4]
        self.deas = [0.0, 0.0, 0.0, 0.1, 0.2, 0.3, 0.2, 0.1, 0.1, 0.2, 0.3]
        self.hists = [-2.0, -1.0, 0.4, 0.8, 1.2, 0.2, -0.6, -0.6, 0.1, 0.2, 0.2]

    def scan(self, closes=None, difs=None, deas=None, hists=None):
        closes = self.closes if closes is None else closes
        difs = self.difs if difs is None else difs
        deas = self.deas if deas is None else deas
        hists = self.hists if hists is None else hists
        return analyze_divergence(closes, difs, deas, hists, dates(len(closes)))

    def test_top_four_conditions_are_active(self) -> None:
        result = self.scan()
        self.assertEqual(result.top.status, DivergenceStatus.ACTIVE)
        self.assertTrue(all(result.top.conditions))
        self.assertEqual(result.top.current.highest_close, 11.0)
        self.assertEqual(result.top.previous.highest_close, 10.7)
        self.assertEqual(result.top.current.dif_peak_normalized, 4)
        self.assertEqual(result.top.previous.dif_peak_normalized, 8)
        self.assertGreater(result.top.lock_degree or 0, 0.30)

    def test_missing_red_bar_continuity_is_pending_not_none(self) -> None:
        hists = list(self.hists)
        hists[9] = -0.1
        result = self.scan(hists=hists)
        self.assertEqual(result.top.status, DivergenceStatus.PENDING)
        self.assertFalse(result.top.bars_continuous)
        self.assertIn("红柱未连续", result.top.reason)

    def test_dif_turning_down_is_pending_until_structure_forms(self) -> None:
        difs = list(self.difs)
        difs[-1] = 0.2
        result = self.scan(difs=difs)
        self.assertEqual(result.top.status, DivergenceStatus.PENDING)
        self.assertFalse(result.top.dif_still_trending)

        closes = list(self.closes) + [10.5]
        difs = list(difs) + [0.1]
        deas = list(self.deas) + [0.25]
        hists = list(self.hists) + [-0.3]
        formed = self.scan(closes=closes, difs=difs, deas=deas, hists=hists)
        self.assertTrue(formed.top.structure_formed)
        self.assertIn("结构形成", formed.top.reason)

    def test_dif_new_peak_invalidates_top_divergence(self) -> None:
        closes = list(self.closes) + [11.5]
        difs = list(self.difs) + [1.2]
        deas = list(self.deas) + [0.4]
        hists = list(self.hists) + [1.6]
        result = self.scan(closes=closes, difs=difs, deas=deas, hists=hists)
        self.assertEqual(result.top.status, DivergenceStatus.NONE)
        self.assertTrue(result.top.structure_invalidated)
        self.assertIn("DIF 同步创新高", result.top.label)

    def test_bottom_four_conditions_are_symmetric(self) -> None:
        closes = [10.0, 9.8, 9.5, 9.3, 9.0, 9.4, 9.6, 9.2, 8.9, 8.7, 8.6]
        difs = [1.0, 0.5, -0.2, -0.5, -0.8, 0.2, 0.5, 0.1, -0.3, -0.5, -0.6]
        deas = [0.0, 0.2, 0.1, 0.0, -0.2, 0.0, 0.2, 0.2, -0.1, -0.2, -0.3]
        hists = [2.0, 1.0, -0.6, -1.0, -1.2, 0.4, 0.6, -0.6, -0.8, -0.6, -0.6]
        result = self.scan(closes=closes, difs=difs, deas=deas, hists=hists)
        self.assertEqual(result.bottom.status, DivergenceStatus.ACTIVE)
        self.assertTrue(all(result.bottom.conditions))
        self.assertEqual(result.bottom.current.lowest_close, 8.6)
        self.assertEqual(result.bottom.previous.lowest_close, 9.0)

    def test_bottom_structure_forms_and_invalidates(self) -> None:
        closes = [10.0, 9.8, 9.5, 9.3, 9.0, 9.4, 9.6, 9.2, 8.9, 8.7, 8.6]
        difs = [1.0, 0.5, -0.2, -0.5, -0.8, 0.2, 0.5, 0.1, -0.3, -0.5, -0.6]
        deas = [0.0, 0.2, 0.1, 0.0, -0.2, 0.0, 0.2, 0.2, -0.1, -0.2, -0.3]
        hists = [2.0, 1.0, -0.6, -1.0, -1.2, 0.4, 0.6, -0.6, -0.8, -0.6, -0.6]

        formed = self.scan(
            closes=closes + [9.0],
            difs=difs + [-0.4],
            deas=deas + [-0.35],
            hists=hists + [-0.1],
        )
        self.assertTrue(formed.bottom.structure_formed)
        self.assertIn("结构形成", formed.bottom.reason)

        invalid = self.scan(
            closes=closes + [8.4],
            difs=difs + [-0.9],
            deas=deas + [-0.5],
            hists=hists + [-0.8],
        )
        self.assertTrue(invalid.bottom.structure_invalidated)
        self.assertIn("DIF 同步创新低", invalid.bottom.label)

    def test_dif_normalization_matches_documented_examples(self) -> None:
        self.assertEqual(normalize_dif(44.27), 44)
        self.assertEqual(normalize_dif(30.58), 30)
        self.assertEqual(normalize_dif(-44.27), -44)
        self.assertEqual(normalize_dif(0.0), 0)

    def test_alternate_peak_divergence_can_activate_without_adjacent_peak(self) -> None:
        closes = [
            10.0, 10.2, 10.3, 10.4, 10.5, 10.4, 10.3, 10.2, 10.1, 10.2,
            10.1, 10.0, 9.9, 9.8, 10.4, 10.7, 10.9, 11.0,
        ]
        difs = [
            -1.0, -0.5, 0.2, 0.5, 0.8, 0.4, 0.0, -0.2, 0.1, 0.2,
            0.0, -0.1, -0.2, -0.3, 0.1, 0.2, 0.3, 0.4,
        ]
        deas = [
            0.0, 0.0, 0.0, 0.1, 0.2, 0.3, 0.2, 0.0, 0.0, 0.1,
            0.0, -0.1, -0.2, -0.3, 0.0, 0.15, 0.25, 0.35,
        ]
        hists = [
            -2.0, -1.0, 0.4, 0.8, 1.2, 0.2, -0.4, -0.4, 0.2, 0.2,
            0.0, 0.0, 0.0, 0.0, 0.2, 0.1, 0.1, 0.2,
        ]
        result = self.scan(
            closes=closes,
            difs=difs,
            deas=deas,
            hists=hists,
        )
        self.assertEqual(result.top.status, DivergenceStatus.ACTIVE)
        self.assertFalse(result.top.dif_diverged)
        self.assertTrue(result.top.alternate_peak)
        self.assertEqual(result.top.previous2.highest_close, 10.5)

    def test_prefix_does_not_use_future_bars(self) -> None:
        prefix = self.scan(
            closes=self.closes[:10],
            difs=self.difs[:10],
            deas=self.deas[:10],
            hists=self.hists[:10],
        )
        full = self.scan()
        self.assertEqual(
            prefix.top.current.highest_close,
            full.top.current.highest_close,
        )
        self.assertEqual(
            prefix.top.previous.highest_close,
            full.top.previous.highest_close,
        )


if __name__ == "__main__":
    unittest.main()
