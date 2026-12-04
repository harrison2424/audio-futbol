"""Accessible leadership and dressing-room tools for BrazilianCareer."""
from __future__ import annotations

from collections.abc import Callable

from audiofutbol.domain.competitions.brazil_career import BrazilianCareer
from audiofutbol.domain.competitions.career_enhancements import (
    CareerMarketAdapter, DressingRoomPersonnel,
)
from audiofutbol.scenes.base import GameContext

MEETING_COST = 150_000


def run_brazil_dressing_room(
    ctx: GameContext, career: BrazilianCareer, changed: Callable[[], None],
) -> None:
    management = career.management
    personnel = DressingRoomPersonnel(management.dressing_room_morale)

    def consult() -> None:
        management.sync_dressing_room(career.club, personnel)
        lines = [
            f"Capitán: {management.captain or 'Sin designar'}.",
            f"Segundo capitán: {management.vice_captain or 'Sin designar'}.",
            f"Convivencias realizadas: {management.team_meetings_count}.",
        ]
        for player in career.club.players:
            lines.append(f"{player.name}: moral {personnel.morale_for(player.name)} de 100.")
        groups = management.relationship_groups(career.club)
        lines.append("Grupos de afinidad:")
        lines.extend("Grupo: " + ", ".join(group) for group in groups)
        if not groups:
            lines.append("Todavía no se formaron grupos de afinidad.")
        lines.append("Conflictos detectados:")
        lines.extend(
            f"{item.get('player') or 'Relación'}: {item.get('reason', 'Sin detalle')}"
            for item in management.dressing_room_conflicts
        )
        if not management.dressing_room_conflicts:
            lines.append("No hay conflictos detectados.")
        ctx.ui.reader("Vestuario y relaciones de la plantilla", lines)

    def leadership() -> None:
        players = sorted(career.club.players, key=lambda player: player.name.casefold())
        if len(players) < 2:
            ctx.ui.speak("Necesitas al menos dos jugadores para designar el liderazgo.")
            return
        first = ctx.ui.menu("Elige al capitán", [p.name for p in players] + ["Volver"])
        if first is None or first >= len(players):
            return
        captain = players[first]
        vice_candidates = [player for player in players if player.name != captain.name]
        second = ctx.ui.menu("Elige al segundo capitán", [p.name for p in vice_candidates] + ["Volver"])
        if second is None or second >= len(vice_candidates):
            return
        vice = vice_candidates[second]
        if not management.set_leadership(career.club, captain.name, vice.name):
            ctx.ui.speak("No se pudieron guardar los roles de liderazgo.")
            return
        ctx.ui.speak(f"{captain.name} será el capitán y {vice.name} el segundo capitán.")
        changed()

    def meeting() -> None:
        if len(career.club.players) < 2:
            ctx.ui.speak("No hay suficientes jugadores para organizar una convivencia.")
            return
        adapter = CareerMarketAdapter(career.market, career.year, management.scouted_free_agents)
        ok, message = management.hold_team_meeting(
            career.club, personnel, adapter, career.elapsed, cost=MEETING_COST,
        )
        ctx.ui.speak(message)
        if ok:
            changed()

    actions = [
        ("Consultar moral, afinidad y conflictos", consult),
        ("Designar capitán y segundo capitán", leadership),
        (f"Organizar convivencia de plantilla ({MEETING_COST:,} reales)", meeting),
    ]
    cursor = 0
    while True:
        choice = ctx.ui.menu(
            f"Vestuario y liderazgo de {career.managed}",
            [label for label, _ in actions] + ["Volver"], initial_index=cursor,
        )
        if choice is None or choice >= len(actions):
            return
        actions[choice][1]()
        cursor = choice
