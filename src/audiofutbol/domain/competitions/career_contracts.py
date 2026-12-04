"""Player contracts and temporary transfers for the world manager career."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from audiofutbol.domain.text import normalize_text


def player_identity(player_id: str, name: str) -> str:
    return player_id.strip() or normalize_text(name).strip()


@dataclass
class PlayerContract:
    club: str
    player_name: str
    player_id: str
    start_year: int
    end_year: int
    monthly_wage: int
    signing_bonus: int = 0
    appearance_bonus: int = 0
    goal_bonus: int = 0
    clean_sheet_bonus: int = 0
    appearances: int = 0
    goals: int = 0
    bonus_due: int = 0

    @property
    def seasons(self) -> int:
        return max(1, self.end_year - self.start_year + 1)

    def active(self, year: int) -> bool:
        return self.start_year <= year <= self.end_year

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlayerContract:
        return cls(
            club=str(data["club"]), player_name=str(data["player_name"]),
            player_id=str(data.get("player_id", "")), start_year=int(data["start_year"]),
            end_year=int(data["end_year"]), monthly_wage=max(0, int(data.get("monthly_wage", 0))),
            signing_bonus=max(0, int(data.get("signing_bonus", 0))),
            appearance_bonus=max(0, int(data.get("appearance_bonus", 0))),
            goal_bonus=max(0, int(data.get("goal_bonus", 0))),
            clean_sheet_bonus=max(0, int(data.get("clean_sheet_bonus", 0))),
            appearances=max(0, int(data.get("appearances", 0))),
            goals=max(0, int(data.get("goals", 0))),
            bonus_due=max(0, int(data.get("bonus_due", 0))),
        )


@dataclass
class LoanAgreement:
    loan_id: int
    player_name: str
    player_id: str
    parent_club: str
    temporary_club: str
    start_year: int
    end_year: int
    wage_share_percent: int
    loan_fee: int = 0
    option_to_buy_price: int | None = None

    @property
    def seasons(self) -> int:
        return max(1, self.end_year - self.start_year + 1)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LoanAgreement:
        option = data.get("option_to_buy_price")
        return cls(
            loan_id=max(1, int(data["loan_id"])), player_name=str(data["player_name"]),
            player_id=str(data.get("player_id", "")), parent_club=str(data["parent_club"]),
            temporary_club=str(data["temporary_club"]), start_year=int(data["start_year"]),
            end_year=int(data["end_year"]),
            wage_share_percent=max(0, min(100, int(data.get("wage_share_percent", 50)))),
            loan_fee=max(0, int(data.get("loan_fee", 0))),
            option_to_buy_price=max(1, int(option)) if option not in (None, "", 0) else None,
        )
