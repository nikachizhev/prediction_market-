"""Badges (spec E12.4): one rules function for the past and for new ones, given once, never for coins.

Filled in by T48; thresholds are the BADGE_* settings, the silent cut-off is BADGES_NOTIFY_FROM.
"""
from __future__ import annotations


def tick(now=None) -> dict:
    """Called by `resolution.tick` every minute; returns counters for the worker's log."""
    return {}
