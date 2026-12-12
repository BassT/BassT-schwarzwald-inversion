"""Kleine Formathelfer für deutsche Datums- und Zahlenangaben."""

from __future__ import annotations

from datetime import date

WEEKDAYS = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")


def german_date(iso_date: str) -> str:
    year, month, day = (int(part) for part in iso_date.split("-"))
    weekday = WEEKDAYS[date(year, month, day).weekday()]
    return f"{weekday} {day:02d}.{month:02d}."


def german_number(value: float, digits: int = 1) -> str:
    return f"{value:.{digits}f}".replace(".", ",")
