"""Persistent manager reputation and employment history, independent of club points."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


MANAGER_SKILLS = {
    "development": "Desarrollo",
    "leadership": "Liderazgo",
    "scouting": "Ojeo",
    "preparation": "Preparación",
}
MANAGER_SKILL_MAX = 5


@dataclass(frozen=True)
class Appointment:
    year: int
    day: int
    club: str
    league: str
    event: str


@dataclass
class ManagerProfile:
    name: str = "Dirección técnica"
    points: int = 0
    confidence: int = 65
    wins: int = 0
    draws: int = 0
    losses: int = 0
    titles: int = 0
    tenure_matches: int = 0
    season_matches: int = 0
    unemployed_since: int | None = None
    appointments: list[Appointment] = field(default_factory=list)
    development_points: int = 1
    skills: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        raw = self.skills if isinstance(self.skills, dict) else {}
        clean: dict[str, int] = {}
        for key in MANAGER_SKILLS:
            try:
                value = int(raw.get(key, 0))
            except (TypeError, ValueError):
                value = 0
            clean[key] = max(0, min(MANAGER_SKILL_MAX, value))
        self.skills = clean
        try:
            points = int(self.development_points)
        except (TypeError, ValueError):
            points = 0
        self.development_points = max(0, points)

    def skill_level(self, skill: str) -> int:
        return max(0, min(MANAGER_SKILL_MAX, int(self.skills.get(skill, 0)))) if skill in MANAGER_SKILLS else 0

    def skill_cost(self, skill: str) -> int:
        level = self.skill_level(skill)
        return level + 1 if skill in MANAGER_SKILLS and level < MANAGER_SKILL_MAX else 0

    def upgrade_skill(self, skill: str) -> tuple[bool, str]:
        if skill not in MANAGER_SKILLS:
            return False, "Esa especialización no está disponible."
        current = self.skill_level(skill)
        if current >= MANAGER_SKILL_MAX:
            return False, f"{MANAGER_SKILLS[skill]} ya alcanzó el nivel máximo."
        cost = self.skill_cost(skill)
        if self.development_points < cost:
            return False, f"Necesitas {cost} puntos de desarrollo y tienes {self.development_points}."
        self.development_points -= cost
        self.skills[skill] = current + 1
        return True, f"Especialización de {MANAGER_SKILLS[skill]} mejorada al nivel {current + 1}."

    @property
    def reputation(self) -> str:
        for minimum, label in ((650, "élite"), (350, "reconocido"), (150, "consolidado"), (55, "en ascenso")):
            if self.points >= minimum:
                return label
        return "emergente"

    def appoint(self, year: int, day: int, club: str, league: str) -> None:
        self.confidence, self.tenure_matches, self.unemployed_since = 65, 0, None
        self.appointments.append(Appointment(year, day, club, league, "Contratación"))

    def leave(self, year: int, day: int, elapsed: int, club: str, league: str, reason: str) -> None:
        self.unemployed_since = elapsed
        self.appointments.append(Appointment(year, day, club, league, reason))

    def result(self, ga: int, gb: int, expected: float) -> bool:
        outcome = 1.0 if ga > gb else .5 if ga == gb else 0.
        self.wins += int(ga > gb)
        self.draws += int(ga == gb)
        self.losses += int(ga < gb)
        self.tenure_matches += 1
        self.season_matches += 1
        self.points += (7 + int(expected < .42) * 3) if ga > gb else (2 if ga == gb else 0)
        shift = round(13 * (outcome - expected))
        self.confidence = max(0, min(100, self.confidence + shift))
        return self.tenure_matches >= 8 and self.confidence <= 10

    def complete_season(self, meets_objective: bool, champion: bool) -> None:
        self.points += 28 * int(meets_objective) + 60 * int(champion)
        self.titles += int(champion)
        # Manager specialisations are earned through completed seasons, objectives
        # and titles; the points persist when the manager changes clubs.
        self.development_points += 1 + int(meets_objective) + 2 * int(champion)
        self.confidence = max(0, min(100, self.confidence + (9 if meets_objective else -13)))

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> ManagerProfile:
        values = dict(data)
        values["appointments"] = [Appointment(**r) for r in data.get("appointments", [])]
        # Saves created before staff/manager specialisations receive a single
        # starter point and neutral levels without changing their existing record.
        values.setdefault("development_points", 1)
        values.setdefault("skills", {})
        return cls(**values)
