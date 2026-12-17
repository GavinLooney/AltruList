"""Tiny date helpers shared by review/knowledge code."""

from __future__ import annotations

from datetime import date


def months_between(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + (b.month - a.month)
