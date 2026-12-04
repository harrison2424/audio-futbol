"""Persisted individual training and gradual attribute development for WorldCareer."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from audiofutbol.domain.match.player_skills import ensure_player_attributes, training_attribute_labels
from audiofutbol.domain.models import Player, Team


def player_training_key(player: Player) -> str:
    return player.player_id or player.name


@dataclass
class CareerTraining:
    """One persistent training focus per managed first-team player."""

    assignments: dict[str, dict[str, Any]] = field(default_factory=dict)
    potential: dict[str, int] = field(default_factory=dict)
    overall_progress: dict[str, int] = field(default_factory=dict)
    youth_coach_level: int = 0
    manager_development_bonus: int = 0
    news: list[str] = field(default_factory=list)

    @staticmethod
    def training_period(coach_level: int, manager_bonus: int = 0) -> int:
        level = max(0, min(3, int(coach_level)))
        bonus = max(0, min(5, int(manager_bonus)))
        return max(15, 30 - 3 * level - bonus)

    def training_potential_for(self, player: Player, year: int) -> int:
        key = player_training_key(player)
        saved = self.potential.get(key)
        if saved is not None:
            return max(int(player.overall), min(99, int(saved)))
        age = player.age(year)
        if age <= 0:
            age = 25
        bonus = (17 if age <= 19 else 14 if age <= 21 else 10 if age <= 24 else
                 6 if age <= 27 else 3 if age <= 30 else 1 if age <= 33 else 0)
        ceiling = min(99, max(int(player.overall), int(player.overall) + bonus))
        self.potential[key] = ceiling
        return ceiling

    def assign(self, player: Player, focus: str, elapsed_day: int, year: int) -> tuple[bool, str]:
        labels = training_attribute_labels(player)
        if focus not in labels:
            return False, "Ese entrenamiento no está disponible para la posición del futbolista."
        potential = self.training_potential_for(player, year)
        if int(player.overall) >= potential:
            return False, f"{player.name} ya alcanzó su potencial estimado de media {potential}."
        ensure_player_attributes(player)
        if int(player.attributes.get(focus, 0)) >= 99:
            return False, f"{player.name} ya tiene {labels[focus].lower()} en el máximo de 99."
        key = player_training_key(player)
        existing = self.assignments.get(key, {})
        if existing.get("focus") == focus and existing.get("active", True):
            return False, f"{player.name} ya está entrenando {labels[focus].lower()}."
        self.assignments[key] = {
            "player_name": player.name, "focus": focus,
            "last_day": max(0, int(elapsed_day)), "day_progress": 0, "active": True,
        }
        self.overall_progress.setdefault(key, 0)
        self.news.append(f"Entrenamiento individual: {player.name} trabajará {labels[focus].lower()}.")
        period = self.training_period(self.youth_coach_level, self.manager_development_bonus)
        return True, (f"Entrenamiento asignado a {player.name}: {labels[focus].lower()}. "
                      f"Puede mejorar un punto cada {period} días, si mantiene margen de potencial.")

    def stop(self, player: Player) -> bool:
        assignment = self.assignments.get(player_training_key(player))
        if not assignment or not assignment.get("active", False):
            return False
        assignment["active"] = False
        self.news.append(f"Se detuvo el entrenamiento individual de {player.name}.")
        return True

    def advance(self, team: Team, elapsed_day: int, year: int) -> list[str]:
        improved: list[str] = []
        roster = {player_training_key(p): p for p in team.players}
        period = self.training_period(self.youth_coach_level, self.manager_development_bonus)
        for key, assignment in list(self.assignments.items()):
            if not assignment.get("active", False):
                continue
            player = roster.get(key)
            if player is None:
                # A player outside the active squad cannot train at this club.
                assignment["active"] = False
                continue
            potential = self.training_potential_for(player, year)
            if int(player.overall) >= potential:
                assignment["active"] = False
                continue
            focus = str(assignment.get("focus", ""))
            labels = training_attribute_labels(player)
            if focus not in labels:
                assignment["active"] = False
                continue
            ensure_player_attributes(player)
            last_day = max(0, int(assignment.get("last_day", elapsed_day)))
            days = max(0, int(elapsed_day) - last_day)
            assignment["last_day"] = max(last_day, int(elapsed_day))
            accumulated = max(0, int(assignment.get("day_progress", 0))) + days
            gains = accumulated // period
            assignment["day_progress"] = accumulated % period
            if gains <= 0:
                continue
            gain = min(gains, 99 - int(player.attributes.get(focus, 0)))
            if gain > 0:
                player.attributes[focus] = int(player.attributes.get(focus, 0)) + gain
                progress = int(self.overall_progress.get(key, 0)) + gain
                overall_gain, progress = divmod(progress, 4)
                self.overall_progress[key] = progress
                if overall_gain:
                    player.overall = min(potential, int(player.overall) + overall_gain)
                improved.append(player.name)
                self.news.append(f"{player.name} mejoró {labels[focus].lower()} en {gain} punto(s).")
            if int(player.attributes.get(focus, 0)) >= 99 or int(player.overall) >= potential:
                assignment["active"] = False
                self.news.append(f"{player.name} alcanzó el límite de su entrenamiento actual.")
        self.news = self.news[-100:]
        return improved

    def to_dict(self) -> dict[str, Any]:
        return {
            "assignments": {k: dict(v) for k, v in self.assignments.items()},
            "potential": dict(self.potential), "overall_progress": dict(self.overall_progress),
            "youth_coach_level": self.youth_coach_level,
            "manager_development_bonus": self.manager_development_bonus,
            "news": list(self.news[-100:]),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> CareerTraining:
        data = data or {}
        return cls(
            assignments={str(k): dict(v) for k, v in data.get("assignments", {}).items()},
            potential={str(k): int(v) for k, v in data.get("potential", {}).items()},
            overall_progress={str(k): int(v) for k, v in data.get("overall_progress", {}).items()},
            youth_coach_level=int(data.get("youth_coach_level", 0)),
            manager_development_bonus=int(data.get("manager_development_bonus", 0)),
            news=[str(v) for v in data.get("news", [])][-100:],
        )
