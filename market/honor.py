"""«Доска почёта» (spec E12.3): the top-3 of last calendar week by profit on the general feed, frozen on Monday.

Filled in by T47: the snapshot through `rating.window_profits`, `HonorWeek` for an empty week, messages to the three.
"""
from __future__ import annotations


def tick(now=None) -> dict:
    """Called by `resolution.tick` every minute; returns counters for the worker's log."""
    return {}
