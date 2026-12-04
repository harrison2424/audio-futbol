"""Persistent international manager career with a multi-year national calendar."""
from __future__ import annotations

from dataclasses import dataclass, field
from random import Random
import re
from typing import Any, ClassVar

from audiofutbol.domain.competitions.career_simulation import quick_match
from audiofutbol.domain.competitions.nations_league import NationsLeague
from audiofutbol.domain.competitions.world_cup import WorldCup
from audiofutbol.domain.football_regions import COUNTRY_REGIONS
from audiofutbol.domain.models import MatchResult, Player, Team
from audiofutbol.domain.text import normalize_text

FIRST_YEAR = 2026
WINDOW_DAYS = (53, 112, 159, 212, 258)
WORLD_CUP_INTERVAL = 4
WORLD_CUP_QUOTAS = {
    "UEFA": 16, "CONMEBOL": 6, "Concacaf": 6, "CAF": 9, "AFC": 8, "OFC": 1,
}
REGION_TO_CONFEDERATION = {
    "Europa": "UEFA", "Sudamérica": "CONMEBOL",
    "Norteamérica, Centroamérica y Caribe": "Concacaf",
    "África": "CAF", "Asia": "AFC", "Oceanía": "OFC",
}
CONFEDERATION_ORDER = ("UEFA", "CONMEBOL", "Concacaf", "CAF", "AFC", "OFC")
# Exact continental-final formats and cycles ported from the Beta 1.0.60 national calendar.
CONTINENTAL_FINALS = {
    "UEFA": ("Eurocopa", 24, 4, 0),
    "CONMEBOL": ("Copa América", 16, 4, 0),
    "CAF": ("Copa Africana de Naciones", 24, 2, 1),
    "AFC": ("Copa Asiática", 24, 4, 3),
    "Concacaf": ("Copa Oro", 16, 2, 1),
    "OFC": ("Copa de Naciones de Oceanía", 8, 4, 0),
}


def country_id(name: str) -> str:
    return normalize_text(name).strip()


_REGION_BY_NORMALIZED_NAME = {normalize_text(name): region for name, region in COUNTRY_REGIONS.items()}


def confederation(name: str) -> str:
    """Map official country-region data to a stable confederation code."""
    normalized = normalize_text(name).strip()
    normalized = re.sub(r"\s+clas(?:ico|ica)(?:\s+\d{4})?$", "", normalized).strip()
    region = _REGION_BY_NORMALIZED_NAME.get(normalized, "Europa")
    return REGION_TO_CONFEDERATION.get(region, "UEFA")


def round_robin(team_ids: tuple[str, ...]) -> tuple[tuple[tuple[str, str], ...], ...]:
    """Create a deterministic double round-robin fixture list."""
    if len(team_ids) < 2:
        return ()
    ring: list[str | None] = list(team_ids)
    if len(ring) % 2:
        ring.append(None)
    rounds: list[tuple[tuple[str, str], ...]] = []
    for day in range(len(ring) - 1):
        fixtures = []
        for index in range(len(ring) // 2):
            first, second = ring[index], ring[-1 - index]
            if first is None or second is None:
                continue
            home, away = (second, first) if (index + day) % 2 else (first, second)
            fixtures.append((home, away))
        rounds.append(tuple(fixtures))
        ring[1:] = [ring[-1], *ring[1:-1]]
    returns = [tuple((away, home) for home, away in day) for day in rounds]
    return tuple(rounds + returns)


def _group_participants(teams: dict[str, Team]) -> dict[str, list[str]]:
    by_region: dict[str, list[str]] = {}
    for key, team in teams.items():
        by_region.setdefault(confederation(team.name), []).append(key)
    groups: dict[str, list[str]] = {}
    for region in CONFEDERATION_ORDER:
        ids = sorted(by_region.get(region, []), key=lambda key: (-teams[key].strength(), teams[key].name.casefold()))
        if not ids:
            continue
        # Groups are capped at ten countries so a double round-robin (at most
        # eighteen matchdays for groups of nine or ten) fits the twenty
        # international windows in the four-year World Cup cycle.
        group_count = 1 if region == "CONMEBOL" else max(1, (len(ids) + 9) // 10)
        buckets: list[list[str]] = [[] for _ in range(group_count)]
        for index, key in enumerate(ids):
            cycle, position = divmod(index, group_count)
            bucket = position if cycle % 2 == 0 else group_count - position - 1
            buckets[bucket].append(key)
        for index, bucket in enumerate(buckets):
            if bucket:
                groups[f"{region}, grupo {chr(65 + index)}"] = bucket
    return groups


@dataclass
class InternationalCareer:
    """National-team career; each saved slot owns its qualifier calendar and World Cup."""

    KEY: ClassVar[str] = "carrera_selecciones"
    TITLE: ClassVar[str] = "Carrera internacional de selecciones"
    SCHEMA: ClassVar[int] = 1

    year: int
    teams: dict[str, Team]
    groups: dict[str, list[str]]
    managed: str
    cycle_start_year: int = FIRST_YEAR
    window_index: int = 0
    results: list[dict[str, Any]] = field(default_factory=list)
    ratings: dict[str, float] = field(default_factory=dict)
    world_cup: WorldCup | None = None
    world_history: list[dict[str, Any]] = field(default_factory=list)
    nations_league: NationsLeague | None = None
    nations_league_available: bool = False
    nations_league_history: list[dict[str, Any]] = field(default_factory=list)
    callups: dict[str, list[str]] = field(default_factory=dict)
    favorites: list[str] = field(default_factory=list)
    window_squads: dict[str, dict[str, Any]] = field(default_factory=dict)
    continental_cup: WorldCup | None = None
    continental_cup_title: str = ""
    continental_cup_year: int = 0
    continental_history: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def start(cls, teams: list[Team], managed: str, year: int = FIRST_YEAR) -> "InternationalCareer":
        roster: dict[str, Team] = {}
        for source in teams:
            key = country_id(source.name)
            if key and key not in roster:
                clone = Team.from_dict(source.to_dict())
                clone.team_id = key
                clone.country = clone.name
                roster[key] = clone
        chosen = country_id(managed)
        if len(roster) < 8 or chosen not in roster:
            raise ValueError("Se necesitan al menos ocho selecciones y una selección válida para dirigir.")
        return cls(
            year=int(year), teams=roster, groups=_group_participants(roster), managed=chosen,
            cycle_start_year=int(year),
            ratings={key: 1300 + (team.strength() - 65) * 20 for key, team in roster.items()},
        )

    @property
    def managed_team(self) -> Team:
        return self.teams[self.managed]

    @property
    def next_day(self) -> int | None:
        return WINDOW_DAYS[self.window_index] if self.window_index < len(WINDOW_DAYS) else None

    @property
    def round_number(self) -> int:
        return (self.year - self.cycle_start_year) * len(WINDOW_DAYS) + self.window_index

    @property
    def pending_indices(self) -> list[int]:
        return [index for index, row in enumerate(self.results)
                if row["home_goals"] is None and self.managed in (row["home"], row["away"])]

    def group_schedule(self, group: str):
        return round_robin(tuple(self.groups[group]))

    def qualifying_complete(self) -> bool:
        if self.pending_indices or self.year < self.cycle_start_year + WORLD_CUP_INTERVAL - 1:
            return False
        if self.window_index < len(WINDOW_DAYS):
            return False
        return all(self.round_number >= len(self.group_schedule(group)) for group in self.groups)

    def _record_result(self, row: dict[str, Any], goals_home: int, goals_away: int) -> None:
        if row["home_goals"] is not None:
            raise ValueError("Ese partido de selecciones ya está registrado.")
        row["home_goals"] = max(0, int(goals_home))
        row["away_goals"] = max(0, int(goals_away))
        home, away = row["home"], row["away"]
        left, right = self.ratings[home], self.ratings[away]
        expected = 1 / (1 + 10 ** ((right - left) / 600))
        actual = 1.0 if goals_home > goals_away else 0.0 if goals_home < goals_away else .5
        delta = 25 * (actual - expected)
        self.ratings[home] = left + delta
        self.ratings[away] = right - delta

    def advance_window(self) -> list[int]:
        """Create this international window and simulate every non-user fixture."""
        if self.pending_indices:
            raise ValueError("Primero juega o simula el partido pendiente de tu selección.")
        if self.next_day is None:
            raise ValueError("La temporada ya completó sus cinco ventanas internacionales.")
        day = self.next_day
        round_index = self.round_number
        created: list[int] = []
        for group, ids in self.groups.items():
            rounds = self.group_schedule(group)
            if round_index >= len(rounds):
                continue
            for home, away in rounds[round_index]:
                row = {"year": self.year, "day": day, "group": group, "home": home,
                       "away": away, "home_goals": None, "away_goals": None}
                self.results.append(row)
                index = len(self.results) - 1
                created.append(index)
                if self.managed not in (home, away):
                    rng = Random(f"international:{self.year}:{day}:{home}:{away}")
                    result = quick_match(self.teams[home], self.teams[away], rng,
                                         (0.0, 0.0), 3, neutral=True)
                    self._record_result(row, *result.goals)
        self.window_index += 1
        return created

    def register_user_result(self, index: int, user_goals: int, rival_goals: int) -> None:
        row = self.results[index]
        if self.managed == row["home"]:
            self._record_result(row, user_goals, rival_goals)
        elif self.managed == row["away"]:
            self._record_result(row, rival_goals, user_goals)
        else:
            raise ValueError("El encuentro no pertenece a la selección que diriges.")

    def standings(self, group: str) -> list[tuple[str, dict[str, int]]]:
        table = {key: {"pj": 0, "pts": 0, "gf": 0, "gc": 0, "g": 0, "e": 0, "p": 0}
                 for key in self.groups[group]}
        for row in self.results:
            if row["group"] != group or row["home_goals"] is None:
                continue
            home, away = row["home"], row["away"]
            gh, ga = int(row["home_goals"]), int(row["away_goals"])
            for key, gf, gc in ((home, gh, ga), (away, ga, gh)):
                data = table[key]
                data["pj"] += 1
                data["gf"] += gf
                data["gc"] += gc
                if gf > gc:
                    data["g"] += 1
                    data["pts"] += 3
                elif gf == gc:
                    data["e"] += 1
                    data["pts"] += 1
                else:
                    data["p"] += 1
        return sorted(table.items(), key=lambda item: (
            -item[1]["pts"], -(item[1]["gf"] - item[1]["gc"]), -item[1]["gf"],
            self.teams[item[0]].name.casefold()))

    def group_for_managed(self) -> str:
        return next((group for group, ids in self.groups.items() if self.managed in ids), "")

    def qualifying_table(self, region: str) -> list[tuple[str, int, float, int, int]]:
        candidates: list[tuple[str, int, float, int, int]] = []
        for group, ids in self.groups.items():
            if not ids or group.split(",", 1)[0] != region:
                continue
            for place, (key, row) in enumerate(self.standings(group), 1):
                ppg = row["pts"] / max(1, row["pj"])
                gd = row["gf"] - row["gc"]
                candidates.append((key, place, ppg, gd, row["gf"]))
        return sorted(candidates, key=lambda item: (item[1], -item[2], -item[3], -item[4], self.teams[item[0]].name.casefold()))

    def qualified_ids(self) -> list[str]:
        if not self.qualifying_complete():
            return []
        selected: list[str] = []
        remaining: list[str] = []
        for region in CONFEDERATION_ORDER:
            ranked = self.qualifying_table(region)
            quota = WORLD_CUP_QUOTAS[region]
            selected.extend(item[0] for item in ranked[:quota])
            remaining.extend(item[0] for item in ranked[quota:])
        for key, _, _, _, _ in sorted(
            ((key, 1, self.ratings.get(key, 0), 0, 0) for key in remaining),
            key=lambda item: (-item[2], self.teams[item[0]].name.casefold()),
        ):
            if len(selected) >= 48:
                break
            if key not in selected:
                selected.append(key)
        if len(selected) < min(48, len(self.teams)):
            leftovers = sorted((key for key in self.teams if key not in selected),
                               key=lambda key: -self.ratings.get(key, 0))
            selected.extend(leftovers[:48 - len(selected)])
        return selected[:48]

    def ranking(self) -> list[tuple[str, float]]:
        return sorted(
            self.ratings.items(),
            key=lambda item: (-item[1], self.teams[item[0]].name.casefold()),
        )

    def continental_field(self) -> list[str]:
        """Return the Beta 1.0.60 ranking-based field for this year's confederation cup."""
        region = confederation(self.managed_team.name)
        _title, size, _every, _offset = CONTINENTAL_FINALS[region]
        ranked = [key for key, _rating in self.ranking() if key in self.teams]
        pool = [key for key in ranked if confederation(self.teams[key].name) == region]
        # The Copa América field uses the ten CONMEBOL members plus six Concacaf
        # invitees, matching the source implementation from Beta 1.0.60.
        if region == "CONMEBOL":
            pool.extend(key for key in ranked if confederation(self.teams[key].name) == "Concacaf")
        return pool[:size]

    def continental_event(self) -> tuple[str, int] | None:
        region = confederation(self.managed_team.name)
        title, size, every, offset = CONTINENTAL_FINALS[region]
        if self.year % every != offset:
            return None
        if any(int(row.get("year", -1)) == self.year and row.get("competition") == title
               for row in self.continental_history):
            return None
        return title, size

    def continental_qualified(self) -> bool:
        """Whether the managed selection is in the current continental ranking field."""
        return self.continental_event() is not None and self.managed in self.continental_field()

    def create_continental_cup(self, managed_squad: Team | None = None) -> WorldCup:
        """Build the appropriate confederation finals from the Beta 60 ranking rule."""
        if self.continental_cup is not None:
            return self.continental_cup
        event = self.continental_event()
        if event is None:
            region = confederation(self.managed_team.name)
            title = CONTINENTAL_FINALS[region][0]
            raise ValueError(f"{title} no se disputa en la temporada {self.year} o ya fue disputada.")
        title, size = event
        field = self.continental_field()
        if len(field) != size:
            raise ValueError(
                f"{title} necesita {size} selecciones elegibles; el catálogo solo ofrece {len(field)}."
            )
        if self.managed not in field:
            raise ValueError(f"Tu selección no está clasificada a {title} por el ranking de la partida.")
        teams = [Team.from_dict(self.teams[key].to_dict()) for key in field]
        user = next(team for team in teams if country_id(team.name) == self.managed)
        if managed_squad is not None:
            user = Team.from_dict(managed_squad.to_dict())
            user.team_id = self.managed
            user.country = self.managed_team.name
            for index, team in enumerate(teams):
                if country_id(team.name) == self.managed:
                    teams[index] = user
                    break
        self.continental_cup = WorldCup(teams, user)
        self.continental_cup.TITLE = title
        self.continental_cup_title = title
        self.continental_cup_year = int(self.year)
        return self.continental_cup

    def finish_continental_cup(self) -> None:
        cup = self.continental_cup
        if cup is None or cup.champion is None:
            raise ValueError("El torneo continental todavía no ha terminado.")
        self.continental_history.append({
            "year": int(self.continental_cup_year or self.year),
            "competition": self.continental_cup_title or cup.TITLE,
            "champion": cup.champion.name,
            "runner_up": cup.podium[1].name if cup.podium else "",
            "third_place": cup.podium[2].name if cup.podium else "",
            "managed": self.managed_team.name,
        })
        self.continental_history = self.continental_history[-40:]
        self.continental_cup = None
        self.continental_cup_title = ""
        self.continental_cup_year = 0

    def create_world_cup(self) -> WorldCup:
        if not self.qualifying_complete():
            raise ValueError("Todavía quedan partidos de clasificación pendientes.")
        ids = self.qualified_ids()
        size = 48 if len(ids) >= 48 else 32 if len(ids) >= 32 else 16 if len(ids) >= 16 else 8
        ids = ids[:size]
        teams = [Team.from_dict(self.teams[key].to_dict()) for key in ids]
        by_name = {team.name: team for team in teams}
        user = by_name.get(self.managed_team.name)
        if user is None:
            raise ValueError("Tu selección no consiguió clasificarse para el Mundial.")
        self.year = max(self.year, self.cycle_start_year + WORLD_CUP_INTERVAL)
        self.world_cup = WorldCup(teams, user)
        return self.world_cup

    def create_nations_league(self) -> NationsLeague:
        """Create a 16-team global Nations League after the World Cup.

        The selection guarantees representation from each confederation when
        available, then fills remaining places by international rating. The
        user's national team always receives a place.
        """
        if not self.nations_league_available or self.nations_league is not None:
            raise ValueError("La Liga de Naciones no está disponible en este momento.")
        ranked_by_confederation: dict[str, list[str]] = {key: [] for key in CONFEDERATION_ORDER}
        for key in self.teams:
            ranked_by_confederation.setdefault(confederation(self.teams[key].name), []).append(key)
        selected: list[str] = []
        for region in CONFEDERATION_ORDER:
            ranked = sorted(
                ranked_by_confederation.get(region, []),
                key=lambda key: (-self.ratings.get(key, 0), self.teams[key].name.casefold()),
            )
            if ranked:
                selected.append(ranked[0])
        remaining = sorted(
            (key for key in self.teams if key not in selected),
            key=lambda key: (-self.ratings.get(key, 0), self.teams[key].name.casefold()),
        )
        selected.extend(remaining[:max(0, 16 - len(selected))])
        if self.managed not in selected:
            if len(selected) >= 16:
                selected[-1] = self.managed
            else:
                selected.append(self.managed)
        selected = selected[:16]
        teams = [Team.from_dict(self.teams[key].to_dict()) for key in selected]
        user_team = next(team for team in teams if country_id(team.name) == self.managed)
        self.nations_league = NationsLeague(teams, user_team, away_goals_rule=False)
        self.nations_league_available = False
        return self.nations_league

    def finish_nations_league(self) -> None:
        """Store the tournament winner and start the next qualifying cycle."""
        cup = self.nations_league
        if cup is None or cup.champion is None:
            raise ValueError("La Liga de Naciones todavía no ha terminado.")
        self.nations_league_history.append({
            "year": int(self.year),
            "champion": cup.champion.name,
            "runner_up": cup.runner_up.name if cup.runner_up else "",
            "managed": self.managed_team.name,
        })
        self.nations_league = None
        self.year += 1
        self.cycle_start_year = self.year
        self.window_index = 0
        self.results.clear()
        self.groups = _group_participants(self.teams)
        self.callups.clear()
        self.window_squads.clear()

    def advance_year(self) -> None:
        if self.pending_indices:
            raise ValueError("Hay partidos de selección pendientes.")
        if self.window_index < len(WINDOW_DAYS):
            raise ValueError("Debes completar las cinco ventanas del calendario antes de avanzar el año.")
        self.year += 1
        self.window_index = 0

    def finish_world_cup(self) -> None:
        if self.world_cup is None or self.world_cup.champion is None:
            raise ValueError("El Mundial todavía no ha terminado.")
        self.world_history.append({"year": self.year, "champion": self.world_cup.champion.name,
                                   "runner_up": self.world_cup.podium[1].name if self.world_cup.podium else ""})
        # The following calendar year is reserved for the global Nations
        # League. The next World Cup qualifying cycle starts after that cup.
        self.year = max(self.year + 1, self.cycle_start_year + WORLD_CUP_INTERVAL)
        self.world_cup = None
        self.nations_league_available = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.KEY, "career_schema": self.SCHEMA, "year": self.year,
            "cycle_start_year": self.cycle_start_year,
            "teams": {key: team.to_dict() for key, team in self.teams.items()},
            "groups": {key: list(value) for key, value in self.groups.items()},
            "managed": self.managed, "window_index": self.window_index,
            "results": [dict(row) for row in self.results], "ratings": dict(self.ratings),
            "world_cup": self.world_cup.to_dict() if self.world_cup else None,
            "world_history": [dict(row) for row in self.world_history],
            "nations_league": self.nations_league.to_dict() if self.nations_league else None,
            "nations_league_available": self.nations_league_available,
            "nations_league_history": [dict(row) for row in self.nations_league_history],
            "callups": {key: list(value) for key, value in self.callups.items()},
            "favorites": list(self.favorites),
            "window_squads": {key: dict(value) for key, value in self.window_squads.items()},
            "continental_cup": self.continental_cup.to_dict() if self.continental_cup else None,
            "continental_cup_title": self.continental_cup_title,
            "continental_cup_year": self.continental_cup_year,
            "continental_history": [dict(row) for row in self.continental_history],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "InternationalCareer":
        if int(data.get("career_schema", 0)) != cls.SCHEMA:
            raise ValueError("Versión de guardado internacional no compatible.")
        teams = {str(key): Team.from_dict(value) for key, value in data.get("teams", {}).items()}
        groups = {str(key): [str(item) for item in values] for key, values in data.get("groups", {}).items()}
        managed = str(data.get("managed", ""))
        if len(teams) < 8 or managed not in teams or any(not set(values) <= teams.keys() for values in groups.values()):
            raise ValueError("La partida internacional contiene selecciones o grupos inválidos.")
        window = int(data.get("window_index", 0))
        if window < 0 or window > len(WINDOW_DAYS):
            raise ValueError("La ventana internacional guardada es inválida.")
        world_raw = data.get("world_cup")
        nations_raw = data.get("nations_league")
        continental_raw = data.get("continental_cup")
        career = cls(
            year=max(FIRST_YEAR, int(data.get("year", FIRST_YEAR))), teams=teams, groups=groups,
            managed=managed, cycle_start_year=max(FIRST_YEAR, int(data.get("cycle_start_year", FIRST_YEAR))),
            window_index=window,
            results=[dict(row) for row in data.get("results", [])],
            ratings={str(key): float(value) for key, value in data.get("ratings", {}).items()},
            world_cup=WorldCup.from_dict(world_raw) if isinstance(world_raw, dict) else None,
            world_history=[dict(row) for row in data.get("world_history", [])],
            nations_league=NationsLeague.from_dict(nations_raw) if isinstance(nations_raw, dict) else None,
            nations_league_available=bool(data.get("nations_league_available", False)),
            nations_league_history=[dict(row) for row in data.get("nations_league_history", [])],
            callups={str(key): [str(x) for x in value] for key, value in data.get("callups", {}).items()},
            favorites=[str(x) for x in data.get("favorites", [])],
            window_squads={str(key): dict(value) for key, value in data.get("window_squads", {}).items()},
            continental_cup=WorldCup.from_dict(continental_raw) if isinstance(continental_raw, dict) else None,
            continental_cup_title=str(data.get("continental_cup_title", "")),
            continental_cup_year=max(0, int(data.get("continental_cup_year", 0))),
            continental_history=[dict(row) for row in data.get("continental_history", [])][-40:],
        )
        if career.continental_cup is not None:
            career.continental_cup.TITLE = career.continental_cup_title or career.continental_cup.TITLE
        return career


@dataclass
class InternationalMatchView:
    """Small adapter consumed by the shared match scene for a qualifier fixture."""
    career: InternationalCareer
    result_index: int
    user_team: Team
    rival_team: Team

    @property
    def pairs(self) -> list[tuple[Team, Team]]:
        row = self.career.results[self.result_index]
        by_id = {self.career.managed: self.user_team, row["home"]: self.user_team if row["home"] == self.career.managed else self.career.teams[row["home"]],
                 row["away"]: self.user_team if row["away"] == self.career.managed else self.career.teams[row["away"]]}
        return [(by_id[row["home"]], by_id[row["away"]])]

    def user_match_index(self) -> int:
        return 0

    def is_knockout(self) -> bool:
        return False

    def phase_name(self) -> str:
        row = self.career.results[self.result_index]
        return f"Eliminatorias {row['group']}, año {row['year']}, ventana {row['day']}"

    def register_result(self, idx: int, first_team: Team, result: MatchResult):
        row = self.career.results[self.result_index]
        # MatchEngine returns goals in user-team order; store in home/away order.
        user_goals, rival_goals = result.goals
        self.career.register_user_result(self.result_index, user_goals, rival_goals)
        if self.career.managed == row["home"]:
            return user_goals, rival_goals, None
        return rival_goals, user_goals, None
