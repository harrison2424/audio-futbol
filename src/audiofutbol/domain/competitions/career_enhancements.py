"""Compatibility layer for the expanded club-management systems.

The official world-career model remains the owner of clubs, calendar, transfer desk
and save format. This adapter only exposes the financial operations expected by the
optional management subsystem; it never edits league or club catalogues.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from audiofutbol.domain.competitions.career_market import CareerMarket


@dataclass
class CareerMarketAdapter:
    market: CareerMarket
    year: int
    free_agents: list[Any]

    @property
    def balance(self) -> int:
        return self.market.balance

    @property
    def debt(self) -> int:
        return 0

    @property
    def bankrupt(self) -> bool:
        return False

    def post(self, amount: int, category: str, description: str, day: int) -> None:
        self.market.post(self.year, int(day), f"{category}: {description}", int(amount))


class DressingRoomPersonnel:
    """Small persisted morale adapter; contract satisfaction remains in the official model."""
    def __init__(self, morale: dict[str, int]):
        self.morale = morale
        self.contracts: dict[str, Any] = {}

    def morale_for(self, name: str) -> int:
        return max(0, min(100, int(self.morale.get(name, 65))))
