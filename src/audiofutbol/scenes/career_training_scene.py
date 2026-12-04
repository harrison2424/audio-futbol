"""Accessible player-by-player training menu shared by manager-career modes."""
from __future__ import annotations

from collections.abc import Callable

from audiofutbol.domain.competitions.career_training import CareerTraining, player_training_key
from audiofutbol.domain.competitions.career_core import ManagerCareer
from audiofutbol.domain.match.player_skills import (
    ensure_player_attributes, training_attribute_labels,
)
from audiofutbol.domain.models import POSITION_NAMES_ES, Player
from audiofutbol.scenes.base import GameContext


def _player_line(player: Player, training: CareerTraining, year: int) -> str:
    key = player_training_key(player)
    assignment = training.assignments.get(key, {})
    status = f"Entrena {training_attribute_labels(player).get(assignment.get('focus', ''), 'atributo').lower()}" \
        if assignment.get("active") else "Sin entrenamiento activo"
    age = player.age(year)
    age_text = f", {age} años" if age else ""
    return f"{player.name}, {player.puesto or POSITION_NAMES_ES[player.position]}, media {player.overall}{age_text}. {status}."


def _player_details(player: Player, training: CareerTraining, year: int) -> list[str]:
    attrs = ensure_player_attributes(player)
    labels = training_attribute_labels(player)
    potential = training.training_potential_for(player, year)
    age = player.age(year)
    rows = [
        f"{player.name}. {player.puesto or POSITION_NAMES_ES[player.position]}.",
        f"Media actual {player.overall}. Potencial estimado {potential}.",
    ]
    if age:
        rows.append(f"Edad de carrera: {age} años.")
    rows.extend(f"{label}: {attrs.get(key, 0)} de 99." for key, label in labels.items())
    assignment = training.assignments.get(player_training_key(player), {})
    if assignment.get("active"):
        rows.append(f"Entrenamiento activo: {labels.get(assignment.get('focus', ''), 'atributo desconocido')}.")
    else:
        rows.append("No tiene un entrenamiento activo.")
    rows.append("Los atributos se conservan en la partida y afectan pases, regates, remates, duelos y resistencia.")
    rows.append("Los perfiles iniciales sin estadísticas de origen usan valores estimados; el entrenamiento posterior sí queda guardado.")
    return rows


def run_individual_training(ctx: GameContext, career: ManagerCareer, changed: Callable[[], None]) -> None:
    if not hasattr(career, "training") or not isinstance(career.training, CareerTraining):
        ctx.ui.speak("Este modo de carrera no dispone del sistema de entrenamiento individual.")
        return
    training = career.training
    while True:
        choice = ctx.ui.menu(
            "Entrenamiento individual. Los progresos se aplican gradualmente con el paso de los días.",
            ["Consultar atributos y evolución", "Asignar o cambiar entrenamiento", "Detener entrenamiento", "Consultar entrenamientos activos", "Volver"],
        )
        if choice is None or choice == 4:
            return
        players = sorted(career.club.players, key=lambda p: (p.position == "POR", -p.overall, p.name.casefold()))
        if choice == 0:
            selected = ctx.ui.menu("Elige un jugador para consultar sus atributos", [_player_line(p, training, career.year) for p in players] + ["Volver"])
            if selected is not None and selected < len(players):
                player = players[selected]
                ctx.ui.reader(f"Atributos de {player.name}", _player_details(player, training, career.year))
        elif choice == 1:
            selected = ctx.ui.menu("Elige un jugador para entrenar", [_player_line(p, training, career.year) for p in players] + ["Volver"])
            if selected is None or selected >= len(players):
                continue
            player = players[selected]
            labels = training_attribute_labels(player)
            focus_options = [f"{label}: {ensure_player_attributes(player).get(key, 0)} de 99" for key, label in labels.items()]
            focus = ctx.ui.menu(f"Entrenamiento para {player.name}", focus_options + ["Volver"])
            if focus is None or focus >= len(labels):
                continue
            key = list(labels)[focus]
            success, message = training.assign(player, key, career.elapsed, career.year)
            ctx.ui.speak(message)
            if success:
                changed()
        elif choice == 2:
            active = [(p, training.assignments.get(player_training_key(p), {})) for p in players]
            active = [(p, a) for p, a in active if a.get("active")]
            if not active:
                ctx.ui.speak("No hay entrenamientos activos que detener.")
                continue
            selected = ctx.ui.menu("Elige el entrenamiento que deseas detener", [
                f"{p.name}: {training_attribute_labels(p).get(a.get('focus', ''), 'atributo')}" for p, a in active
            ] + ["Volver"])
            if selected is None or selected >= len(active):
                continue
            player = active[selected][0]
            if training.stop(player):
                ctx.ui.speak(f"Se detuvo el entrenamiento de {player.name}.")
                changed()
        elif choice == 3:
            active_rows = []
            for player in players:
                assignment = training.assignments.get(player_training_key(player), {})
                if assignment.get("active"):
                    label = training_attribute_labels(player).get(assignment.get("focus", ""), "atributo")
                    active_rows.append(f"{player.name}: {label}. Media {player.overall}.")
            ctx.ui.reader("Entrenamientos activos", active_rows or ["No hay jugadores entrenando actualmente."])
