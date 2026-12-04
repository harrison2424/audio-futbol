"""Persistent individual attributes used by match simulation and career training.

Newly imported or legacy players receive deterministic estimated baselines. The
baselines are gameplay estimates, not claims about real-world statistical data.
"""
from __future__ import annotations

from functools import lru_cache
from hashlib import blake2s

from audiofutbol.domain.models import Player

SKILL_LABELS = {"pass": "pase", "dribble": "regate", "finish": "definición", "defend": "defensa"}
ATTRIBUTE_LABELS = {
    "pass": "Pase", "dribble": "Regate", "finish": "Definición",
    "defend": "Defensa", "speed": "Velocidad", "strength": "Fuerza",
    "stamina": "Resistencia",
}
GOALKEEPER_ATTRIBUTE_LABELS = {
    "shot_stopping": "Atajar", "handling": "Agarre", "positioning": "Colocación",
    "aerial": "Juego aéreo", "distribution": "Saque",
}


def training_attribute_labels(player: Player) -> dict[str, str]:
    return GOALKEEPER_ATTRIBUTE_LABELS if player.position == "POR" else ATTRIBUTE_LABELS

_POSITION_ADJUSTMENT = {
    "POR": (-4, -9, -14, -4), "DEF": (0, -4, -7, 6),
    "MED": (6, 3, -1, 0), "DEL": (-1, 5, 7, -8),
}


@lru_cache(maxsize=8192)
def _ratings(name: str, position: str, overall: int) -> dict[str, int]:
    offsets = _POSITION_ADJUSTMENT.get(position, _POSITION_ADJUSTMENT["MED"])
    digest = blake2s(name.casefold().encode("utf-8"), digest_size=4).digest()
    extra_digest = blake2s((name.casefold() + ":training").encode("utf-8"), digest_size=3).digest()
    extra_offsets = {
        "speed": 4 if position == "DEL" else -2 if position == "DEF" else 1,
        "strength": 3 if position in ("DEF", "POR") else -1,
        "stamina": 1,
    }
    return {
        skill: max(1, min(99, overall + offset + digest[index] % 13 - 6))
        for index, (skill, offset) in enumerate(zip(SKILL_LABELS, offsets))
    } | {
        skill: max(1, min(99, overall + offset + extra_digest[index] % 13 - 6))
        for index, (skill, offset) in enumerate(extra_offsets.items())
    }


@lru_cache(maxsize=8192)
def _goalkeeper_ratings(name: str, overall: int) -> dict[str, int]:
    digest = blake2s((name.casefold() + ":goalkeeper").encode("utf-8"), digest_size=5).digest()
    offsets = {"shot_stopping": 3, "handling": 0, "positioning": 2, "aerial": -2, "distribution": -1}
    return {
        key: max(1, min(99, overall + offset + digest[index] % 11 - 5))
        for index, (key, offset) in enumerate(offsets.items())
    }


def ensure_player_attributes(player: Player) -> dict[str, int]:
    baseline = _ratings(player.name, player.position, int(player.overall))
    if not isinstance(player.attributes, dict):
        player.attributes = {}
    for key in ATTRIBUTE_LABELS:
        if key not in player.attributes:
            player.attributes[key] = baseline[key]
        else:
            player.attributes[key] = max(1, min(99, int(player.attributes[key])))
    if player.position == "POR":
        for key, value in _goalkeeper_ratings(player.name, int(player.overall)).items():
            player.attributes.setdefault(key, value)
            player.attributes[key] = max(1, min(99, int(player.attributes[key])))
    return player.attributes


def attribute_rating(player: Player, attribute: str) -> int:
    if attribute not in ATTRIBUTE_LABELS and attribute not in GOALKEEPER_ATTRIBUTE_LABELS:
        raise KeyError(attribute)
    if attribute in player.attributes:
        return max(1, min(99, int(player.attributes[attribute])))
    if attribute in GOALKEEPER_ATTRIBUTE_LABELS:
        return _goalkeeper_ratings(player.name, int(player.overall))[attribute]
    return _ratings(player.name, player.position, int(player.overall))[attribute]


def skill_rating(player: Player, skill: str) -> int:
    if skill not in SKILL_LABELS:
        raise KeyError(skill)
    return attribute_rating(player, skill)


def goalkeeper_rating(player: Player) -> float:
    weights = {"shot_stopping": .38, "positioning": .24, "handling": .18, "aerial": .12, "distribution": .08}
    return sum(attribute_rating(player, key) * weight for key, weight in weights.items())


def skill_edge(attacker: Player, skill: str, defender: Player) -> float:
    attack = skill_rating(attacker, skill) - attacker.overall
    defense = skill_rating(defender, "defend") - defender.overall
    return (attack - defense) * .005


def profile_text(player: Player) -> str:
    return ", ".join(f"{label} {skill_rating(player, skill)}" for skill, label in SKILL_LABELS.items())
