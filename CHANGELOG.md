# Changelog

## 0.2.0 - 2026-12-14

### Added

- Full MACD divergence engine based on golden/death-cross segmentation.
- Closing-price CH1/CH2/CH3 and CL1/CL2/CL3 comparisons.
- DIF peak/trough normalisation, four-condition top/bottom divergence,
  alternate-peak divergence, structure formation/invalidation and lock degree.
- Session-aware 30-minute aggregation for 60/90/120-minute bars with fixed
  A-share cut points and no cross-lunch naive grouping.
- `read_intraday_csv()` with timestamp validation and duplicate detection.
- CLI options `--minute-csv`, `--60m-csv`, `--90m-csv` and `--120m-csv`.
- Nine-section report now renders actual 60/90/120-minute rows, divergence
  anchors, DIF-vs-prior-peak, bar continuity and lock degree.
- Market index constraint is attached to the stock position chain; an index
  below both long lines forces the final stock position to 0%.
- Regression tests for divergence conditions, session aggregation, market
  integration and minute-report CLI flow.

### Changed

- Package version bumped to `0.2.0`.
- README, methodology, data contract and report template updated for the new
  structure engine and minute-data contract.
- Corrected the index four-zone mapping so `long_up_short_down` uses the
  documented 60% cap instead of being mislabeled as `short_down_long_up`.

### Preserved

- `structure.py` simplified state machine remains available for backward
  compatibility.
- Core analysis still uses only the Python standard library.
