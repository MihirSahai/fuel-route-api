"""Keep computed plans so the map page can show them without another routing call (spec 06)."""

from __future__ import annotations

from django.conf import settings
from django.core.cache import cache


def _key(plan_id: str) -> str:
    return f"plan:{plan_id}"


def save(plan_id: str, response: dict) -> None:
    cache.set(_key(plan_id), response, timeout=settings.PLAN_CACHE_SECONDS)


def load(plan_id: str) -> dict | None:
    return cache.get(_key(plan_id))
