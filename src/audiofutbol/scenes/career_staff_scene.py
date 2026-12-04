"""Accessible club-staff contracts, performance reviews and manager skills."""
from __future__ import annotations

from collections.abc import Callable

from audiofutbol.domain.competitions.career_manager_profile import MANAGER_SKILLS, MANAGER_SKILL_MAX
from audiofutbol.domain.competitions.career_staff import (
    STAFF_CONTRACT_TERMS, STAFF_COSTS, STAFF_LABELS, STAFF_LEVEL_MAX,
)
from audiofutbol.domain.competitions.career_squad import club_key
from audiofutbol.domain.competitions.career_core import ManagerCareer
from audiofutbol.scenes.base import GameContext


def _amount(value: int, currency: str) -> str:
    return f"{int(value):,} {currency}"


def run_career_staff(ctx: GameContext, career: ManagerCareer, save: Callable[[], None]) -> None:
    """Manage club staff employment and the manager's own skills."""
    def consult() -> None:
        lines = [f"Club: {career.club.name}.", *career.staff.summary(career.year)]
        lines.append(f"Reserva salarial disponible: {_amount(career.market.payroll_accounts.get(club_key(career.managed), 0), career.currency)}.")
        lines.append(f"Puntos de desarrollo del entrenador: {career.coach.development_points}.")
        lines.extend(
            f"Especialización {label}: nivel {career.coach.skill_level(key)} de {MANAGER_SKILL_MAX}."
            for key, label in MANAGER_SKILLS.items()
        )
        ctx.ui.reader("Cuerpo técnico y entrenador principal", lines)

    def hire(role: str) -> None:
        current = career.staff.level(role)
        if current >= STAFF_LEVEL_MAX:
            ctx.ui.speak(f"{STAFF_LABELS[role]} ya está en el nivel máximo.")
            return
        levels = list(range(current + 1, STAFF_LEVEL_MAX + 1))
        options = [
            f"Nivel {level}. Prima de contratación {_amount(STAFF_COSTS[level][0], career.currency)}. "
            f"Salario mensual {_amount(STAFF_COSTS[level][1], career.currency)}."
            for level in levels
        ]
        choice = ctx.ui.menu(
            f"Contratar o mejorar {STAFF_LABELS[role]}. Nivel actual {current}.",
            options + ["Volver"],
        )
        if choice is None or choice >= len(levels):
            return
        target = levels[choice]
        fee, wage = STAFF_COSTS[target]
        term_choice = ctx.ui.menu(
            "Duración del contrato",
            [f"{years} temporada(s)" for years in STAFF_CONTRACT_TERMS] + ["Volver"],
        )
        if term_choice is None or term_choice >= len(STAFF_CONTRACT_TERMS):
            return
        seasons = STAFF_CONTRACT_TERMS[term_choice]
        if not ctx.ui.confirm(
            f"¿Contratar {STAFF_LABELS[role]} nivel {target} por {seasons} temporada(s)? "
            f"Prima {_amount(fee, career.currency)}; salario mensual {_amount(wage, career.currency)}. La directiva reservará nueve mensualidades."
        ):
            return
        ok, message = career.staff.hire_or_upgrade(
            role, target, career.market, career.club, career.year, career.day, seasons=seasons,
        )
        ctx.ui.speak(message)
        if ok:
            if role == "youth":
                career.training.youth_coach_level = career.staff.level("youth")
            save()

    def renew_contract() -> None:
        eligible = [
            role for role in STAFF_LABELS
            if career.staff.level(role) > 0
            and career.staff.contract_for(role) is not None
            and career.staff.contract_for(role).end_year <= career.year
        ]
        if not eligible:
            ctx.ui.speak("No hay contratos que entren en su último año y puedan renovarse todavía.")
            return
        choice = ctx.ui.menu(
            "Selecciona el contrato que deseas renovar",
            [f"{STAFF_LABELS[role]}, nivel {career.staff.level(role)}, vence en {career.staff.contract_for(role).end_year}."
             for role in eligible] + ["Volver"],
        )
        if choice is None or choice >= len(eligible):
            return
        role = eligible[choice]
        years_choice = ctx.ui.menu(
            f"Renovar contrato de {STAFF_LABELS[role]}",
            [f"{years} temporada(s)" for years in STAFF_CONTRACT_TERMS] + ["Volver"],
        )
        if years_choice is None or years_choice >= len(STAFF_CONTRACT_TERMS):
            return
        years = STAFF_CONTRACT_TERMS[years_choice]
        fee = max(50_000, STAFF_COSTS[career.staff.level(role)][0] // 3)
        if not ctx.ui.confirm(
            f"¿Renovar a {STAFF_LABELS[role]} por {years} temporada(s)? Prima {_amount(fee, career.currency)}; "
            f"se mantiene su salario mensual de {_amount(STAFF_COSTS[career.staff.level(role)][1], career.currency)}."
        ):
            return
        ok, message = career.staff.renew_contract(role, career.year, years, career.market, career.club)
        ctx.ui.speak(message)
        if ok:
            save()

    def reviews() -> None:
        lines = []
        for item in reversed(career.staff.reviews[-30:]):
            metrics = ", ".join(f"{key}: {value}" for key, value in item.get("metrics", {}).items()) or "sin actividad registrada"
            lines.append(
                f"{item.get('year')}. {item.get('label')}: {item.get('score')}/100, "
                f"{item.get('rating')}. Nivel {item.get('level')}. Indicadores: {metrics}."
            )
        ctx.ui.reader("Evaluaciones del cuerpo técnico", lines or ["Todavía no hay evaluaciones de temporada."])

    def dismiss() -> None:
        roles = [role for role in STAFF_LABELS if career.staff.level(role) > 0]
        if not roles:
            ctx.ui.speak("No hay profesionales contratados que puedas despedir.")
            return
        choice = ctx.ui.menu(
            "Elige el puesto que quieres rescindir",
            [f"{STAFF_LABELS[role]}, nivel {career.staff.level(role)}" for role in roles] + ["Volver"],
        )
        if choice is None or choice >= len(roles):
            return
        role = roles[choice]
        if not ctx.ui.confirm(f"¿Rescindir el contrato de {STAFF_LABELS[role]}? La reserva salarial no utilizada permanecerá en la cuenta de nómina."):
            return
        ok, message = career.staff.dismiss(role, career.market, career.club)
        ctx.ui.speak(message)
        if ok:
            if role == "youth":
                career.training.youth_coach_level = 0
            save()

    def improve_manager() -> None:
        coach = career.coach
        keys = list(MANAGER_SKILLS)
        labels = []
        for key in keys:
            level = coach.skill_level(key)
            cost = coach.skill_cost(key)
            labels.append(
                f"{MANAGER_SKILLS[key]}. Nivel {level} de {MANAGER_SKILL_MAX}. "
                + ("Nivel máximo." if not cost else f"Coste: {cost} punto(s) de desarrollo.")
            )
        choice = ctx.ui.menu(
            f"Especializaciones del entrenador. Puntos disponibles: {coach.development_points}.",
            labels + ["Cómo funciona", "Volver"],
        )
        if choice is None or choice == len(keys) + 1:
            return
        if choice == len(keys):
            ctx.ui.reader("Especializaciones del entrenador principal", [
                "Las especializaciones pertenecen a tu entrenador, no al club, por lo que se conservan al aceptar otro empleo.",
                "Desarrollo: reduce el periodo necesario para que mejoren los atributos entrenados del primer equipo.",
                "Liderazgo: mejora gradualmente la química de vestuario después de resultados positivos.",
                "Ojeo: eleva la calidad inicial y el potencial de los juveniles encontrados por la cantera.",
                "Preparación: acelera la recuperación diaria del cansancio de los futbolistas.",
                "Empiezas con un punto de desarrollo. Cada temporada completada concede puntos adicionales; cumplir el objetivo y ganar títulos acelera el progreso.",
                "Cada nivel cuesta un punto más que el anterior de esa especialización. El máximo es cinco.",
            ])
            return
        key = keys[choice]
        level = coach.skill_level(key)
        cost = coach.skill_cost(key)
        if cost <= 0:
            ctx.ui.speak("Esa especialización ya está al máximo.")
            return
        if coach.development_points < cost:
            ctx.ui.speak(f"Necesitas {cost} puntos y tienes {coach.development_points}. Completa temporadas o gana campeonatos.")
            return
        if not ctx.ui.confirm(
            f"¿Mejorar {MANAGER_SKILLS[key]} del nivel {level} al {level + 1} por {cost} puntos?"
        ):
            return
        ok, message = coach.upgrade_skill(key)
        ctx.ui.speak(message)
        if ok:
            if key == "development":
                career.training.manager_development_bonus = coach.skill_level(key)
            save()

    actions = [("Consultar cuerpo técnico y entrenador", consult)]
    actions.extend((f"Contratar o mejorar {label.lower()}", lambda role=role: hire(role))
                   for role, label in STAFF_LABELS.items())
    actions.extend([
        ("Renovar contrato de un profesional", renew_contract),
        ("Ver evaluaciones de temporada", reviews),
        ("Rescindir contrato de un profesional", dismiss),
        ("Mejorar entrenador principal", improve_manager),
    ])
    cursor = 0
    while True:
        choice = ctx.ui.menu(
            f"Personal técnico de {career.club.name}",
            [label for label, _ in actions] + ["Volver"], initial_index=cursor,
        )
        if choice is None or choice >= len(actions):
            return
        actions[choice][1]()
        cursor = choice
