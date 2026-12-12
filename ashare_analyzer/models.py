"""Shared data models."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any


@dataclass(frozen=True)
class Bar:
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: float
    amount: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "date": self.date.isoformat(),
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "volume": self.volume,
            "amount": self.amount,
        }


@dataclass(frozen=True)
class DataIssue:
    severity: str
    code: str
    message: str
    row: int | None = None
    date_value: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity,
            "code": self.code,
            "message": self.message,
            "row": self.row,
            "date": self.date_value,
        }


@dataclass
class DataQualityReport:
    source: str
    layout: str
    encoding: str | None = None
    delimiter: str | None = None
    adjust: str = "unknown"
    volume_unit: str = "unknown"
    total_rows: int = 0
    valid_rows: int = 0
    first_date: date | None = None
    last_date: date | None = None
    duplicate_dates: list[str] = field(default_factory=list)
    missing_weekdays: list[str] = field(default_factory=list)
    missing_trading_days: list[str] = field(default_factory=list)
    calendar_closed_days: list[str] = field(default_factory=list)
    calendar_verified: bool = False
    suspended_rows: list[str] = field(default_factory=list)
    suspension_candidates: list[str] = field(default_factory=list)
    issues: list[DataIssue] = field(default_factory=list)

    @property
    def errors(self) -> list[DataIssue]:
        return [issue for issue in self.issues if issue.severity == "error"]

    @property
    def warnings(self) -> list[DataIssue]:
        return [issue for issue in self.issues if issue.severity == "warning"]

    @property
    def is_usable(self) -> bool:
        return self.valid_rows > 0 and not self.errors

    def add(
        self,
        severity: str,
        code: str,
        message: str,
        row: int | None = None,
        date_value: str | None = None,
    ) -> None:
        self.issues.append(
            DataIssue(
                severity=severity,
                code=code,
                message=message,
                row=row,
                date_value=date_value,
            )
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "layout": self.layout,
            "encoding": self.encoding,
            "delimiter": self.delimiter,
            "adjust": self.adjust,
            "volume_unit": self.volume_unit,
            "total_rows": self.total_rows,
            "valid_rows": self.valid_rows,
            "first_date": self.first_date.isoformat() if self.first_date else None,
            "last_date": self.last_date.isoformat() if self.last_date else None,
            "duplicate_dates": self.duplicate_dates,
            "missing_weekdays": self.missing_weekdays,
            "missing_trading_days": self.missing_trading_days,
            "calendar_closed_days": self.calendar_closed_days,
            "calendar_verified": self.calendar_verified,
            "suspended_rows": self.suspended_rows,
            "suspension_candidates": self.suspension_candidates,
            "is_usable": self.is_usable,
            "issues": [issue.as_dict() for issue in self.issues],
        }
