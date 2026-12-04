"""Accessible, country/club-grouped store for historical teams and legends."""
from __future__ import annotations

from collections import defaultdict

from audiofutbol.data.legacy_archive import legend_browse_groups, load_legacy_archive
from audiofutbol.data.historical_progression import (
    achievement_reward_legend_catalog,
    free_historical_legend_catalog,
    historical_achievement_status,
    historical_shop_catalog,
    historical_team_catalog,
    historical_unlock_progress,
    is_team_unlocked,
    load_historical_state,
    points_balance,
    purchase_free_historical_legend,
    purchase_historical_player,
    refresh_completed_achievement_rewards,
)
from audiofutbol.domain.formations import role_text
from audiofutbol.scenes.base import GameContext


def _team_shop(ctx: GameContext, team: dict) -> None:
    if not is_team_unlocked(ctx.paths, team["name"]):
        state = load_historical_state(ctx.paths)
        progress = next((row for row in historical_unlock_progress(ctx.paths, state)
                         if row["next_team"] == team["name"]), None)
        if progress:
            ctx.ui.reader(
                f"Desbloqueo de {team['name']}",
                [
                    f"Progreso: {progress['wins']} de {progress['target_wins']} victorias oficiales.",
                    f"Faltan {progress['remaining_wins']} victorias.",
                    progress["route_text"],
                    "También puedes desbloquear la siguiente plantilla clásica ganando un campeonato con este club o selección, según la ruta aplicable.",
                ],
            )
        else:
            ctx.ui.speak(
                f"{team['name']} todavía está bloqueado. Las plantillas de cada club o selección se desbloquean por orden cronológico, al ganar campeonatos o acumular victorias oficiales."
            )
        return

    entries = historical_shop_catalog(ctx.paths, team_name=team["name"])
    archive_rows = [row for row in load_legacy_archive(ctx.paths) if row.get("equipo") == team["name"]]
    details = {row.get("jugador", ""): row for row in archive_rows}
    if not entries:
        ctx.ui.speak(f"{team['name']} está desbloqueado, pero no tiene leyendas destacadas registradas en la tienda.")
        return

    while True:
        state = load_historical_state(ctx.paths)
        owned = set(state.get("purchased_players", {}).get(team["id"], []))
        achievement_status = {row["id"]: row for row in historical_achievement_status(ctx.paths)}
        labels = []
        for item in entries:
            row = details.get(item["player"], {})
            role = row.get("puesto_detallado") or (role_text(item["role"]) if item["role"] else "puesto no registrado")
            if item["player_id"] in owned:
                status = "Recompensa obtenida" if item["mode"] == "logro" else "Adquirido; disponible en agentes libres"
            elif item["mode"] == "logro" or item["cost"] <= 0:
                progress = achievement_status.get(item.get("achievement_id", ""), {})
                if progress:
                    status = f"Logro: {progress['progress']} de {progress['target']}"
                else:
                    status = "Requisito del logro no disponible; revisar catálogo"
            else:
                status = f"{item['cost']} puntos"
            labels.append(f"{item['player']}. {role}. {status}")
        labels.extend(["Consultar saldo de puntos", "Volver"])
        selected = ctx.ui.menu(
            f"Tienda histórica de {team['name']}. Saldo: {state['points']} puntos",
            labels,
        )
        if selected is None or selected == len(entries) + 1:
            return
        if selected == len(entries):
            ctx.ui.speak(f"Tienes {points_balance(ctx.paths)} puntos históricos.")
            continue
        item = entries[selected]
        row = details.get(item["player"], {})
        role = row.get("puesto_detallado") or (role_text(item["role"]) if item["role"] else "puesto no registrado")
        if item["mode"] == "logro" or item["cost"] <= 0:
            progress = achievement_status.get(item.get("achievement_id", ""), {})
            if item["player_id"] in owned:
                ctx.ui.speak(f"{item['player']} ya fue obtenida como recompensa y está disponible como agente libre.")
            elif progress:
                ctx.ui.reader(item["player"], [
                    f"Puesto: {role}.",
                    f"Progreso del logro: {progress['progress']} de {progress['target']}.",
                    progress["description"],
                    "La recompensa se concede automáticamente al cumplir el requisito; no cuesta puntos.",
                ])
            else:
                ctx.ui.speak(f"{item['player']}. Puesto: {role}. El requisito de este logro no está configurado. No se puede afirmar cómo se obtiene todavía.")
            continue
        if item["player_id"] in owned:
            ctx.ui.speak(f"{item['player']} ya está adquirido y disponible como agente libre para tus carreras.")
            continue
        prompt = (
            f"{item['player']}. Puesto: {role}. Coste: {item['cost']} puntos históricos. "
            f"Tu saldo es {state['points']}. ¿Confirmas la compra?"
        )
        if not ctx.ui.confirm(prompt):
            continue
        ok, message = purchase_historical_player(ctx.paths, team["name"], item["player"])
        ctx.ui.speak(message)
        if ok:
            ctx.ui.speak("La leyenda también quedará disponible como agente libre en Carrera Mundial DT.")


def _team_groups(ctx: GameContext, kind: str) -> None:
    teams = [item for item in historical_team_catalog(ctx.paths) if item["kind"] == kind]
    if not teams:
        ctx.ui.speak("No hay equipos clásicos registrados en esta categoría.")
        return
    grouped: dict[str, list[dict]] = defaultdict(list)
    for item in teams:
        grouped[item["owner"]].append(item)
    owners = sorted(grouped, key=str.casefold)
    label = "selección" if kind == "seleccion" else "club"
    while True:
        choice = ctx.ui.menu(
            "Elige un país" if kind == "seleccion" else "Elige un club",
            [f"{owner}. {len(grouped[owner])} plantillas históricas" for owner in owners] + ["Volver"],
        )
        if choice is None or choice == len(owners):
            return
        owner = owners[choice]
        seasons = sorted(grouped[owner], key=lambda item: (item["year"], item["name"]))
        while True:
            state = load_historical_state(ctx.paths)
            unlocked = set(state.get("unlocked_teams", []))
            season_choice = ctx.ui.menu(
                f"{label.capitalize()}: {owner}",
                [f"{item['name']}. {item['player_count']} jugadores. "
                 f"{'Desbloqueado' if item['id'] in unlocked else 'Bloqueado'}"
                 for item in seasons] + ["Volver"],
            )
            if season_choice is None or season_choice == len(seasons):
                break
            _team_shop(ctx, seasons[season_choice])


def _catalog_group_browse(ctx: GameContext, *, achievements: bool, by: str) -> None:
    catalog = achievement_reward_legend_catalog(ctx.paths) if achievements else free_historical_legend_catalog(ctx.paths)
    if not catalog:
        ctx.ui.speak("No hay leyendas registradas en esta sección.")
        return
    browse_rows = [
        {"jugador": item["player"], "nacionalidad": item.get("nationality", ""),
         "trayectoria": item.get("career", ""), "_catalog_id": item["player_id"]}
        for item in catalog
    ]
    groups = legend_browse_groups(browse_rows, by)
    status = {item["id"]: item for item in historical_achievement_status(ctx.paths)} if achievements else {}
    state = load_historical_state(ctx.paths)
    claimed = set(state.get("claimed_achievements", []))
    owned = set(state.get("purchased_free_legends", []))
    group_label = "países" if by == "pais" else "clubes"
    while True:
        choice = ctx.ui.menu(
            f"Leyendas {'por logro' if achievements else 'libres'} agrupadas por {group_label}",
            [f"{group['name']}. {len(group['players'])} leyendas" for group in groups] + ["Volver"],
        )
        if choice is None or choice == len(groups):
            return
        group = groups[choice]
        items = [next(item for item in catalog if item["player_id"] == row["_catalog_id"])
                 for row in group["players"]]
        while True:
            labels = []
            for item in items:
                if achievements:
                    progress = status.get(item["achievement_id"], {})
                    result = "Desbloqueada" if item["achievement_id"] in claimed or item["player_id"] in owned else (
                        f"Reto: {progress['progress']}/{progress['target']}" if progress else "Requisito pendiente de configurar"
                    )
                else:
                    result = "Adquirida" if item["player_id"] in owned else f"{item['cost']} puntos"
                detail = role_text(item["role"]) if item.get("role") else item["position"]
                labels.append(f"{item['player']}. {detail}. {result}")
            player_choice = ctx.ui.menu(f"{group['name']}. {len(items)} leyendas", labels + ["Volver"])
            if player_choice is None or player_choice == len(items):
                break
            item = items[player_choice]
            role = role_text(item["role"]) if item.get("role") else "puesto no detallado"
            if achievements:
                progress = status.get(item["achievement_id"], {})
                is_owned = item["achievement_id"] in claimed or item["player_id"] in owned
                ctx.ui.reader(item["player"], [
                    f"Nacionalidad: {item.get('nationality') or 'no registrada'}.",
                    f"Puesto: {role}.",
                    f"Media de AudioFútbol: {item['overall']}.",
                    f"Trayectoria registrada: {item.get('career') or 'sin datos registrados'}.",
                    f"Estado: {'desbloqueada y disponible como agente libre' if is_owned else 'pendiente'}.",
                    (f"Progreso del logro: {progress['progress']} de {progress['target']}."
                     if progress else "Progreso del logro: requisito todavía no configurado."),
                    progress.get("description") or item.get("explanation") or "No existe una condición confirmada para esta recompensa.",
                    "La recompensa se concede automáticamente al cumplir la condición; no cuesta puntos.",
                ])
                continue
            ctx.ui.reader(item["player"], [
                f"Nacionalidad: {item.get('nationality') or 'no registrada'}.",
                f"Puesto: {role}.",
                f"Posición general: {item['position']}.",
                f"Media inicial de AudioFútbol: {item['overall']}; es una valoración del juego, no una calificación oficial.",
                f"Fecha de nacimiento: {item.get('birth_date') or 'no registrada'}.",
                f"Trayectoria registrada: {item.get('career') or 'sin datos registrados'}.",
                f"Coste: {item['cost']} puntos históricos. No requiere desbloquear una plantilla.",
            ])
            if item["player_id"] in owned:
                ctx.ui.speak("Esta leyenda ya está adquirida y disponible como agente libre.")
                continue
            current = load_historical_state(ctx.paths)
            if current["points"] < item["cost"]:
                ctx.ui.speak(f"No tienes suficientes puntos. Necesitas {item['cost']} y tienes {current['points']}.")
                continue
            if not ctx.ui.confirm(f"¿Comprar a {item['player']} por {item['cost']} puntos históricos?"):
                continue
            ok, message = purchase_free_historical_legend(ctx.paths, item["player_id"])
            ctx.ui.speak(message)


def _progress(ctx: GameContext) -> None:
    progress = historical_unlock_progress(ctx.paths)
    lines = [
        f"{row['owner']}: {row['wins']} de {row['target_wins']} victorias; faltan {row['remaining_wins']}. "
        f"Próximo equipo: {row['next_team']}. {row['route_text']}"
        for row in progress
    ] or ["Ya no quedan desbloqueos cronológicos pendientes para los equipos registrados."]
    ctx.ui.reader("Progreso de plantillas históricas", lines)


def run_historical_store(ctx: GameContext) -> None:
    newly = refresh_completed_achievement_rewards(ctx.paths)
    if newly:
        ctx.ui.speak("Recompensas de logros obtenidas automáticamente: " + ", ".join(newly) + ".")
    choices = [
        "Selecciones clásicas. Elegir país y época",
        "Clubes clásicos. Elegir club y época",
        "Leyendas libres. Buscar por país",
        "Leyendas libres. Buscar por club de trayectoria",
        "Recompensas por logros. Buscar por país",
        "Recompensas por logros. Buscar por club de trayectoria",
        "Ver progreso de desbloqueos",
        "Volver",
    ]
    while True:
        state = load_historical_state(ctx.paths)
        choice = ctx.ui.menu(f"Tienda y desbloqueos históricos. Saldo: {state['points']} puntos", choices)
        if choice is None or choice == len(choices) - 1:
            return
        if choice == 0:
            _team_groups(ctx, "seleccion")
        elif choice == 1:
            _team_groups(ctx, "club")
        elif choice == 2:
            _catalog_group_browse(ctx, achievements=False, by="pais")
        elif choice == 3:
            _catalog_group_browse(ctx, achievements=False, by="club")
        elif choice == 4:
            _catalog_group_browse(ctx, achievements=True, by="pais")
        elif choice == 5:
            _catalog_group_browse(ctx, achievements=True, by="club")
        elif choice == 6:
            _progress(ctx)
