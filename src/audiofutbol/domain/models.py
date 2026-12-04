"""Core football domain entities: players, teams, and match results."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from audiofutbol.domain.formations import DEFAULT_SCHEME, SCHEMES, scheme_counts

FORMATION: tuple[tuple[str, int], ...] = (
    ("POR", 1),
    ("DEF", 4),
    ("MED", 3),
    ("DEL", 3),
)

POSITION_NAMES_ES: dict[str, str] = {
    "POR": "portero",
    "DEF": "defensa",
    "MED": "mediocampista",
    "DEL": "delantero",
}

POSITION_ORDER: dict[str, int] = {"POR": 0, "DEF": 1, "MED": 2, "DEL": 3}


@dataclass
class Player:
    """A football player with rating, position, and tournament discipline/goals."""

    name: str
    position: str
    overall: int
    number: int = 0
    yellow_cards: int = 0
    suspended_matches: int = 0
    goals: int = 0
    assists: int = 0
    puesto: str = ""
    birth_year: int | None = None
    # Optional identity/provenance fields used by the expanded career systems.
    player_id: str = ""
    nationality: str = ""
    birth_date: str = ""
    birth_date_source: str = "pending"
    club_id: str = ""
    club_verification: str = "pending"
    club_source_url: str = ""
    retirement_age: int = 40
    is_legend: bool = False
    is_regenerated: bool = False
    regenerated_from: str = ""
    simulation_age: int = 0
    simulation_year: int = 0
    # Optional player-history and career-progression fields retained by the save model.
    clean_sheets: int = 0
    club_player_name: str = ""
    birth_date_source_url: str = ""
    career_age: int = 0
    career_age_year: int = 0
    attributes: dict[str, int] = field(default_factory=dict)
    medically_unavailable: bool = field(default=False, repr=False, compare=False)

    def age(self, year: int) -> int:
        if 16 <= self.career_age <= 45 and 1900 <= self.career_age_year <= 2200:
            return max(16, min(45, self.career_age + int(year) - self.career_age_year))
        if self.simulation_age > 0 and self.simulation_year > 0:
            return max(0, self.simulation_age + int(year) - self.simulation_year)
        if self.birth_year is not None:
            return max(0, int(year) - self.birth_year)
        if self.birth_date and len(self.birth_date) >= 4:
            try:
                return max(0, int(year) - int(self.birth_date[:4]))
            except ValueError:
                return 0
        return 0

    def date_of_birth(self) -> str:
        return self.birth_date or (str(self.birth_year) if self.birth_year is not None else "")

    @property
    def available(self) -> bool:
        return self.suspended_matches <= 0 and not self.medically_unavailable

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "position": self.position,
            "overall": self.overall,
            "number": self.number,
            "yellow_cards": self.yellow_cards,
            "suspended_matches": self.suspended_matches,
            "goals": self.goals,
            "assists": self.assists,
            "clean_sheets": self.clean_sheets,
            "puesto": self.puesto,
            **({"birth_year": self.birth_year} if self.birth_year is not None else {}),
            **({"player_id": self.player_id} if self.player_id else {}),
            **({"nationality": self.nationality} if self.nationality else {}),
            **({"birth_date": self.birth_date} if self.birth_date else {}),
            **({"birth_date_source": self.birth_date_source} if self.birth_date_source != "pending" else {}),
            **({"club_id": self.club_id} if self.club_id else {}),
            **({"club_verification": self.club_verification} if self.club_verification != "pending" else {}),
            **({"club_source_url": self.club_source_url} if self.club_source_url else {}),
            **({"retirement_age": self.retirement_age} if self.retirement_age != 40 else {}),
            **({"is_legend": True} if self.is_legend else {}),
            **({"is_regenerated": True} if self.is_regenerated else {}),
            **({"regenerated_from": self.regenerated_from} if self.regenerated_from else {}),
            **({"simulation_age": self.simulation_age} if self.simulation_age else {}),
            **({"simulation_year": self.simulation_year} if self.simulation_year else {}),
            **({"club_player_name": self.club_player_name} if self.club_player_name else {}),
            **({"birth_date_source_url": self.birth_date_source_url} if self.birth_date_source_url else {}),
            **({"career_age": self.career_age} if self.career_age else {}),
            **({"career_age_year": self.career_age_year} if self.career_age_year else {}),
            **({"attributes": {str(k): max(1, min(99, int(v))) for k, v in self.attributes.items()}}
               if self.attributes else {}),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Player:
        return cls(
            name=str(data["name"]),
            position=str(data["position"]),
            overall=int(data["overall"]),
            number=int(data.get("number", 0)),
            yellow_cards=int(data.get("yellow_cards", 0)),
            suspended_matches=int(data.get("suspended_matches", 0)),
            goals=int(data.get("goals", 0)),
            assists=int(data.get("assists", 0)),
            clean_sheets=int(data.get("clean_sheets", 0)),
            puesto=str(data.get("puesto", "") or ""),
            birth_year=int(data["birth_year"]) if data.get("birth_year") is not None else None,
            player_id=str(data.get("player_id", "")), nationality=str(data.get("nationality", "")),
            birth_date=str(data.get("birth_date", "")), birth_date_source=str(data.get("birth_date_source", "pending")),
            club_id=str(data.get("club_id", "")), club_verification=str(data.get("club_verification", "pending")),
            club_source_url=str(data.get("club_source_url", "")), retirement_age=int(data.get("retirement_age", 40)),
            is_legend=bool(data.get("is_legend", False)), is_regenerated=bool(data.get("is_regenerated", False)),
            regenerated_from=str(data.get("regenerated_from", "")),
            simulation_age=int(data.get("simulation_age", 0)), simulation_year=int(data.get("simulation_year", 0)),
            club_player_name=str(data.get("club_player_name", "") or ""),
            birth_date_source_url=str(data.get("birth_date_source_url", "") or ""),
            career_age=int(data.get("career_age", 0) or 0),
            career_age_year=int(data.get("career_age_year", 0) or 0),
            attributes={str(k): max(1, min(99, int(v))) for k, v in (data.get("attributes", {}) or {}).items()}
            if isinstance(data.get("attributes", {}), dict) else {},
        )


@dataclass
class Team:
    """A national team or club with a squad and optional venue metadata."""

    name: str
    players: list[Player]
    team_id: str = ""
    country: str = ""
    stadium: str | None = None
    city: str = ""
    group: str | None = None
    level: int = 72
    is_real_squad: bool = False
    scheme: str | None = None
    lineup_names: list[str] | None = None
    positions: dict[str, str] = field(default_factory=dict)
    takers: dict[str, str] = field(default_factory=dict)
    mentality: int = 0

    def lineup(
        self, scheme: str | None = None, ignore_suspensions: bool = False
    ) -> list[Player]:
        """Build the XI for `scheme`, preserving preferred `lineup_names` when valid."""
        use = (
            scheme
            if scheme in SCHEMES
            else (self.scheme if self.scheme in SCHEMES else DEFAULT_SCHEME)
        )
        counts = scheme_counts(use)
        available = [
            p for p in self.players if ignore_suspensions or p.available
        ]
        by_name = {p.name: p for p in available}
        xi: list[Player] = []
        used: set[int] = set()
        for name in self.lineup_names or []:
            p = by_name.get(name)
            if p is not None and id(p) not in used:
                xi.append(p)
                used.add(id(p))
        for pos in ("POR", "DEF", "MED", "DEL"):
            group = [p for p in xi if p.position == pos]
            if len(group) > counts[pos]:
                for p in sorted(group, key=lambda q: q.overall)[: len(group) - counts[pos]]:
                    xi.remove(p)
                    used.discard(id(p))
            elif len(group) < counts[pos]:
                extra = sorted(
                    (p for p in available if p.position == pos and id(p) not in used),
                    key=lambda q: -q.overall,
                )[: counts[pos] - len(group)]
                xi.extend(extra)
                used.update(id(p) for p in extra)
        missing = 11 - len(xi)
        if missing > 0:
            rest = sorted(
                (p for p in available if id(p) not in used),
                key=lambda q: (q.position == "POR", -q.overall),
            )[:missing]
            xi.extend(rest)
        if not any(p.position == "POR" for p in xi):
            xi = [Player("Portero suplente", "POR", 60)] + xi[:10]
        xi.sort(key=lambda p: POSITION_ORDER[p.position])
        return xi

    def starting_xi(self, ignore_suspensions: bool = False) -> list[Player]:
        """Pick the strongest available 11 players respecting 1-4-3-3 formation."""
        available = [
            p for p in self.players if ignore_suspensions or p.available
        ]
        xi: list[Player] = []
        used: set[int] = set()
        for pos, count in FORMATION:
            candidates = sorted(
                (p for p in available if p.position == pos and id(p) not in used),
                key=lambda p: -p.overall,
            )[:count]
            for player in candidates:
                used.add(id(player))
            xi.extend(candidates)

        missing = 11 - len(xi)
        if missing > 0:
            extras = sorted(
                (p for p in available if id(p) not in used),
                key=lambda p: (p.position == "POR", -p.overall),
            )[:missing]
            xi.extend(extras)

        if not any(p.position == "POR" for p in xi):
            xi = [Player("Portero suplente", "POR", 60)] + xi[:10]
        return xi

    def strength(self) -> float:
        """Average overall rating of the full-strength starting XI."""
        xi = self.starting_xi(ignore_suspensions=True)
        return sum(p.overall for p in xi) / float(len(xi))

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "players": [p.to_dict() for p in self.players],
            "team_id": self.team_id,
            "country": self.country,
            "stadium": self.stadium,
            "city": self.city,
            "group": self.group,
            "level": self.level,
            "is_real_squad": self.is_real_squad,
            "scheme": self.scheme,
            "lineup_names": self.lineup_names,
            "positions": dict(self.positions),
            "takers": dict(self.takers),
            "mentality": self.mentality,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Team:
        return cls(
            name=str(data["name"]),
            players=[Player.from_dict(p) for p in data["players"]],
            team_id=str(data.get("team_id", "")),
            country=str(data.get("country", "")),
            stadium=data.get("stadium"),
            city=str(data.get("city", "")),
            group=data.get("group"),
            level=int(data.get("level", 72)),
            is_real_squad=bool(data.get("is_real_squad", False)),
            scheme=data.get("scheme"),
            lineup_names=(
                [str(n) for n in data["lineup_names"]]
                if data.get("lineup_names")
                else None
            ),
            positions={str(k): str(v) for k, v in (data.get("positions") or {}).items()},
            takers={str(k): str(v) for k, v in (data.get("takers") or {}).items()},
            mentality=int(data.get("mentality", 0)),
        )


@dataclass
class MatchResult:
    """Outcome summary produced by a completed or abandoned match."""

    goals: tuple[int, int]
    penalties: tuple[int, int] | None = None
    abandoned: bool = False
    fair_play: tuple[int, int] = (0, 0)
    scorers: list[tuple[Team, Player, int]] = field(default_factory=list)
    assists: list[tuple[Team, Player, int]] = field(default_factory=list)
    highlights: list[tuple[int, str]] = field(default_factory=list)
    red_cards: tuple[int, int] = (0, 0)
    yellow_cards: tuple[int, int] = (0, 0)
    statistics: dict[str, tuple[int, int]] = field(default_factory=dict)
    minutes: tuple[dict[str, int], dict[str, int]] = field(default_factory=lambda: ({}, {}))
    injuries: tuple[tuple[str, ...], tuple[str, ...]] = ((), ())
    ratings: tuple[dict[str, float], dict[str, float]] = field(default_factory=lambda: ({}, {}))


def format_result_text(
    team_a: Team,
    team_b: Team,
    goals_a: int,
    goals_b: int,
    penalties: tuple[int, int] | None = None,
) -> str:
    """Format a human-readable Spanish match result string."""
    text = f"{team_a.name} {goals_a}, {team_b.name} {goals_b}"
    if penalties:
        text += f", penales {penalties[0]} a {penalties[1]}"
    return text
