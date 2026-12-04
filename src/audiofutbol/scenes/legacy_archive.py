"""Accessible browser and historical unlock/shop hub."""

from __future__ import annotations

from audiofutbol.data.legacy_archive import legacy_archive_categories, legacy_team_lines, legend_browse_groups
from audiofutbol.data.historical_progression import (
    historical_achievement_status, points_balance, refresh_completed_achievement_rewards,
)
from audiofutbol.scenes.base import GameContext
from audiofutbol.scenes.historical_store import run_historical_store


def _browse_archive(ctx: GameContext) -> None:
    categories = legacy_archive_categories(ctx.paths)
    available = [item for item in categories if item["players"]]
    if not available:
        ctx.ui.speak("El archivo histórico todavía no tiene registros disponibles.")
        return

    while True:
        labels = [
            f"{item['label']}. {len(item['players'])} futbolistas. {len(item['teams'])} grupos."
            for item in available
        ] + ["Volver"]
        selected_category = ctx.ui.menu("Archivo histórico de leyendas", labels)
        if selected_category is None or selected_category == len(available):
            return
        category = available[selected_category]
        if category["key"] in ("libre", "logro"):
            by_choice = ctx.ui.menu(
                f"{category['label']}. ¿Cómo quieres organizar las leyendas?",
                ["Por países", "Por clubes de trayectoria", "Volver"],
            )
            if by_choice is None or by_choice == 2:
                continue
            groups = legend_browse_groups(category["players"], "pais" if by_choice == 0 else "club")
            while True:
                group_choice = ctx.ui.menu(
                    category["label"],
                    [f"{group['name']}. {len(group['players'])} futbolistas" for group in groups] + ["Volver"],
                )
                if group_choice is None or group_choice == len(groups):
                    break
                group = groups[group_choice]
                has_achievement_rows = any(row.get("modo_obtencion", "").casefold() == "logro"
                                           for row in group["players"])
                status = ({item["id"]: item for item in historical_achievement_status(ctx.paths)}
                          if has_achievement_rows else {})
                ctx.ui.reader(group["name"] + ". Archivo histórico", legacy_team_lines(group["players"], status))
            continue

        teams = category["teams"]
        while True:
            team_choice = ctx.ui.menu(
                category["label"],
                [
                    f"{team}. {sum(1 for row in category['players'] if row.get('equipo') == team)} futbolistas"
                    for team in teams
                ] + ["Volver"],
            )
            if team_choice is None or team_choice == len(teams):
                break
            team_name = teams[team_choice]
            rows = [row for row in category["players"] if row.get("equipo") == team_name]
            has_achievement_rows = any(row.get("modo_obtencion", "").casefold() == "logro" for row in rows)
            status = ({item["id"]: item for item in historical_achievement_status(ctx.paths)}
                      if has_achievement_rows else {})
            ctx.ui.reader(f"{team_name}. Archivo histórico", legacy_team_lines(rows, status))


def run_legacy_archive(ctx: GameContext) -> None:
    newly = refresh_completed_achievement_rewards(ctx.paths)
    if newly:
        ctx.ui.speak("Recompensas de logros pendientes obtenidas automáticamente: " + ", ".join(newly) + ".")
    while True:
        choice = ctx.ui.menu(
            f"Archivo histórico y tienda de leyendas. Saldo: {points_balance(ctx.paths)} puntos.",
            [
                "Consultar archivo histórico",
                "Tienda y desbloqueos de clubes y selecciones clásicas",
                "Volver",
            ],
        )
        if choice is None or choice == 2:
            return
        if choice == 0:
            _browse_archive(ctx)
        else:
            run_historical_store(ctx)
