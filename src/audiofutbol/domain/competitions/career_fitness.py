"""Load and injuries persist as calendar dates without touching tournament suspensions."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from random import Random

from audiofutbol.domain.models import MatchResult, Player, Team

WARNING_LOAD = 28


@dataclass
class Condition:
    day: int
    load: float = 0.
    recovery: int = 0


@dataclass
class CareerFitness:
    records: dict[str, dict[str, Condition]] = field(default_factory=dict)
    medical_stats: dict[str, dict[str, int]] = field(default_factory=dict)
    last_medical_activity: dict[str, dict[str, int]] = field(default_factory=dict, repr=False)

    def load(self, team: Team, player: Player, day: int, recovery_bonus: int = 0) -> float:
        condition = self.records.get(team.name, {}).get(player.name)
        daily_recovery = 9 + max(0, min(5, int(recovery_bonus)))
        return max(0., condition.load - daily_recovery * max(0, day - condition.day)) if condition else 0.

    def is_injured(self, team: Team, player: Player, day: int) -> bool:
        condition = self.records.get(team.name, {}).get(player.name)
        return condition is not None and condition.recovery > day

    def available_on(self, team: Team, player: Player) -> int | None:
        condition = self.records.get(team.name, {}).get(player.name)
        return condition.recovery if condition else None

    def prepare(self, team: Team, day: int, recovery_bonus: int = 0) -> dict[str, float]:
        for player in team.players:
            player.medically_unavailable = self.is_injured(team, player, day)
        return {p.name: self.load(team, p, day, recovery_bonus) for p in team.players}

    def move_player(self, previous: Team, next_: Team, name: str) -> None:
        source = self.records.get(previous.name, {})
        if condition := source.pop(name, None):
            self.records.setdefault(next_.name, {})[name] = condition

    def post_match(
        self, team: Team, result: MatchResult, side: int, day: int,
        medical_level: int = 0, physical_level: int = 0,
    ) -> list[str]:
        if result.abandoned:
            return []
        seen = {p.name: p for p in team.players}
        records = self.records.setdefault(team.name, {})
        physical = max(0, min(3, int(physical_level)))
        for name, minutes in result.minutes[side].items():
            if name in seen:
                old = records.get(name)
                effort = .40 if seen[name].position == "POR" else .62
                effort *= (1.0 - .04 * physical)
                records[name] = Condition(day, min(100., self.load(team, seen[name], day) + minutes * effort),
                                          old.recovery if old else 0)
        notices = []
        saved_days = 0
        injury_count = 0
        for name in result.injuries[side]:
            if name not in seen:
                continue
            condition = records.setdefault(name, Condition(day))
            rng = Random(f"injury:{team.team_id}:{name}:{day}")
            severity = rng.random()
            base_days = rng.randint(3, 8) if severity < .65 else rng.randint(10, 20) if severity < .95 else rng.randint(28, 48)
            medical = max(0, min(3, int(medical_level)))
            days = max(2, round(base_days * (1 - .10 * medical)))
            saved_days += max(0, base_days - days)
            injury_count += 1
            condition.recovery = max(condition.recovery, day + days)
            notices.append(f"Parte médico. {name}: baja estimada de {days} días.")
        stats = self.medical_stats.setdefault(team.name, {"injuries": 0, "days_saved": 0})
        stats["injuries"] = max(0, int(stats.get("injuries", 0))) + injury_count
        stats["days_saved"] = max(0, int(stats.get("days_saved", 0))) + saved_days
        self.last_medical_activity[team.name] = {"injuries": injury_count, "days_saved": saved_days}
        # Keep the save bounded to relevant, recent playing time.
        self.records[team.name] = {
            name: c for name, c in records.items() if name in seen and (c.recovery > day or day - c.day < 14)
        }
        return notices

    def to_dict(self) -> dict:
        return {
            "records": {team: {name: asdict(c) for name, c in players.items()}
                        for team, players in self.records.items()},
            "medical_stats": {team: dict(stats) for team, stats in self.medical_stats.items()},
        }

    @classmethod
    def from_dict(cls, raw: dict) -> CareerFitness:
        # Older saves serialized the fitness record map directly.
        if "records" not in raw:
            return cls({team: {name: Condition(**c) for name, c in players.items()}
                        for team, players in raw.items()})
        records = raw.get("records", {})
        return cls(
            {team: {name: Condition(**c) for name, c in players.items()}
             for team, players in records.items()},
            {team: {str(key): max(0, int(value)) for key, value in stats.items()}
             for team, stats in raw.get("medical_stats", {}).items()},
        )
