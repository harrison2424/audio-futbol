"""Accessible hub for the persistent international national-team career."""
from __future__ import annotations

from audiofutbol.data.club_pool import build_club_pool
from audiofutbol.domain.competitions.international_career import (
    InternationalCareer, InternationalMatchView, WINDOW_DAYS, country_id,
)
from audiofutbol.domain.competitions.world_cup import WorldCup
from audiofutbol.domain.models import Player, Team
from audiofutbol.domain.text import normalize_text
from audiofutbol.scenes.base import GameContext
from audiofutbol.scenes.match_scene import run_tournament_match
from audiofutbol.ui.widgets import squad_lines


_POSITION_LIMITS = {"POR": 3, "DEF": 8, "MED": 7, "DEL": 5}
_CLUB_POOL_CACHE: dict[str, list[Team]] = {}


def _unique_national_pool(ctx: GameContext) -> list[Team]:
    unique: dict[str, Team] = {}
    for team in [*ctx.national_teams, *ctx.extra_national_teams]:
        key = country_id(team.name)
        if key and key not in unique:
            unique[key] = team
    return sorted(unique.values(), key=lambda team: normalize_text(team.name))


def start_international_career(ctx: GameContext) -> None:
    pool = _unique_national_pool(ctx)
    if len(pool) < 8:
        ctx.ui.speak("No hay suficientes selecciones cargadas para iniciar la carrera internacional.")
        return
    selected = ctx.ui.choose_team("Carrera internacional. Elige la selección que dirigirás", pool)
    if selected is None:
        return
    try:
        career = InternationalCareer.start(pool, selected.name)
    except (TypeError, ValueError) as exc:
        ctx.ui.speak(f"No se pudo iniciar la carrera internacional. {exc}")
        return
    if ctx.saves.exists(career.KEY) and not ctx.ui.confirm(
        "Ya existe una carrera internacional. ¿Quieres reemplazarla?"
    ):
        return
    if not ctx.saves.save(career.KEY, career):
        ctx.ui.speak("No se pudo guardar la nueva carrera internacional.")
        return
    ctx.audio.play_sfx("sorteo")
    ctx.ui.speak(
        f"Empieza tu carrera internacional con {career.managed_team.name}. "
        "El ciclo de clasificación comienza en 2026 y termina con el Mundial de 2030."
    )
    run_international_career(ctx, career)


def continue_international_career(ctx: GameContext) -> None:
    career = ctx.saves.load(InternationalCareer.KEY)
    if not isinstance(career, InternationalCareer):
        ctx.ui.speak("No se pudo cargar la carrera internacional guardada.")
        return
    run_international_career(ctx, career)


def _clubs_pool(ctx: GameContext) -> list[Team]:
    cache_key = str(ctx.paths.base_dir)
    if cache_key not in _CLUB_POOL_CACHE:
        try:
            _CLUB_POOL_CACHE[cache_key] = build_club_pool(ctx.paths)
        except (OSError, ValueError, KeyError, TypeError):
            _CLUB_POOL_CACHE[cache_key] = []
    return _CLUB_POOL_CACHE[cache_key]


def _national_squad(ctx: GameContext, career: InternationalCareer, day: int) -> Team:
    cache_key = f"{career.year}:{day}:{career.managed}"
    saved = career.window_squads.get(cache_key)
    if saved:
        return Team.from_dict(saved)

    source = career.managed_team
    eligible: dict[str, Player] = {normalize_text(player.name): player for player in source.players}
    wanted_nation = normalize_text(source.name)
    for club in _clubs_pool(ctx):
        for player in club.players:
            verification = normalize_text(player.club_verification)
            if (player.is_legend or "histor" in verification
                    or normalize_text(player.nationality) != wanted_nation):
                continue
            key = normalize_text(player.name)
            current = eligible.get(key)
            if current is None or player.overall > current.overall:
                eligible[key] = player

    favorites = {normalize_text(name) for name in career.favorites}
    selected: list[Player] = []
    for position, quota in _POSITION_LIMITS.items():
        candidates = sorted(
            (player for player in eligible.values() if player.position == position),
            key=lambda player: (
                normalize_text(player.name) in favorites,
                player.overall,
                normalize_text(player.name),
            ), reverse=True,
        )
        selected.extend(candidates[:quota])
    if len(selected) < 11:
        selected = sorted(eligible.values(), key=lambda player: (-player.overall, player.name.casefold()))[:23]

    squad = Team.from_dict(source.to_dict())
    squad.players = [Player.from_dict(player.to_dict()) for player in selected[:35]]
    for number, player in enumerate(squad.players, 1):
        player.number = number
        player.goals = player.assists = 0
        player.nationality = source.name
        player.yellow_cards = player.suspended_matches = 0
    squad.lineup_names = None
    career.callups[career.managed] = [player.name for player in squad.players]
    career.window_squads[cache_key] = squad.to_dict()
    return squad


def _pending_view(ctx: GameContext, career: InternationalCareer) -> InternationalMatchView | None:
    if not career.pending_indices:
        return None
    index = career.pending_indices[0]
    row = career.results[index]
    squad = _national_squad(ctx, career, int(row["day"]))
    rival_id = row["away"] if row["home"] == career.managed else row["home"]
    rival = career.teams[rival_id]
    return InternationalMatchView(career, index, squad, rival)


def _group_lines(career: InternationalCareer, group: str) -> list[str]:
    lines = [f"Clasificación {group}. Temporada {career.year}."]
    for index, (key, row) in enumerate(career.standings(group), 1):
        team = career.teams[key]
        marker = ". Tu selección" if key == career.managed else ""
        lines.append(
            f"{index}. {team.name}: {row['pts']} puntos, {row['pj']} partidos, "
            f"{row['g']} ganados, {row['e']} empatados, {row['p']} perdidos, "
            f"goles {row['gf']} a {row['gc']}, diferencia {row['gf'] - row['gc']:+d}{marker}."
        )
    return lines


def _all_results(career: InternationalCareer) -> list[str]:
    rows = [row for row in career.results if row["home_goals"] is not None]
    if not rows:
        return ["Todavía no se han disputado partidos de clasificación."]
    return [
        f"{row['year']}, día {row['day']}, {career.teams[row['home']].name} "
        f"{row['home_goals']} a {row['away_goals']} {career.teams[row['away']].name}."
        for row in rows[-100:]
    ]


def _play_world_cup(ctx: GameContext, career: InternationalCareer) -> None:
    if career.world_cup is None:
        try:
            career.create_world_cup()
        except ValueError as exc:
            ctx.ui.speak(str(exc))
            return
        ctx.ui.speak(f"Comienza el Mundial {career.year}. Tu selección está clasificada.")
        ctx.saves.save(career.KEY, career)

    cup = career.world_cup
    assert cup is not None
    while True:
        if cup.champion is not None:
            champ, runner, third = cup.podium or (cup.champion, cup.champion, cup.champion)
            ctx.ui.speak(
                f"Mundial terminado. Campeón: {champ.name}. "
                f"Subcampeón: {runner.name}. Tercer lugar: {third.name}."
            )
            ctx.ui.reader("Resumen final del Mundial", [
                f"Campeón: {champ.name}", f"Subcampeón: {runner.name}", f"Tercer lugar: {third.name}",
                *cup.top_scorers(10),
            ])
            career.finish_world_cup()
            ctx.saves.save(career.KEY, career)
            return

        phase = cup.phase_name()
        match_index = cup.user_match_index()
        actions: list[str] = []
        labels: list[str] = []
        if match_index is not None:
            home, away = cup.pairs[match_index]
            rival = away if home is cup.user_team else home
            labels.extend([f"Jugar contra {rival.name}", "Simular mi partido"])
            actions.extend(["play", "simulate"])
        else:
            labels.append(f"Simular {phase}")
            actions.append("phase")
        labels.extend(["Ver tabla de mi grupo", "Ver resultados", "Ver goleadores", "Guardar y volver"])
        actions.extend(["table", "results", "scorers", "save"])
        choice = ctx.ui.menu(f"Mundial {career.year}. {phase}. {career.managed_team.name}.", labels)
        if choice is None or actions[choice] == "save":
            ctx.saves.save(career.KEY, career)
            return
        action = actions[choice]
        if action in ("play", "simulate"):
            run_tournament_match(ctx, cup, simulate=action == "simulate")
            cup.simulate_remaining(ctx.match_settings())
            notice = cup.close_phase()
            if notice:
                ctx.ui.speak(notice)
        elif action == "phase":
            cup.simulate_remaining(ctx.match_settings())
            notice = cup.close_phase()
            if notice:
                ctx.ui.speak(notice)
        elif action == "table":
            group = cup.group_of(cup.user_team)
            if group:
                ctx.ui.reader("Tabla de tu grupo", cup.table_lines(group))
        elif action == "results":
            phases = list(dict.fromkeys(row[0] for row in cup.history))
            ctx.ui.reader("Resultados del Mundial", cup.results_lines(phases[-1]) if phases else ["Sin resultados."])
        elif action == "scorers":
            ctx.ui.reader("Goleadores del Mundial", cup.top_scorers(20) or ["Todavía no hay goleadores."])
        ctx.saves.save(career.KEY, career)


def _play_continental_cup(ctx: GameContext, career: InternationalCareer) -> None:
    """Play the confederation finals using the shared WorldCup tournament engine."""
    if career.continental_cup is None:
        event = career.continental_event()
        if event is None:
            ctx.ui.speak("No hay una copa continental programada para esta temporada.")
            return
        title, size = event
        field = career.continental_field()
        if len(field) != size or career.managed not in field:
            ctx.ui.speak(
                f"Tu selección no está clasificada a {title} por el ranking internacional."
            )
            return
        if not ctx.ui.confirm(f"¿Disputar {title} con {career.managed_team.name}?"):
            return
        managed_squad = _national_squad(ctx, career, career.next_day or WINDOW_DAYS[-1])
        try:
            cup = career.create_continental_cup(managed_squad)
        except ValueError as exc:
            ctx.ui.speak(str(exc))
            return
        ctx.ui.speak(
            f"Comienza {title} {career.year}. Participan {len(cup.teams)} selecciones. "
            f"Tu selección, {career.managed_team.name}, está en el torneo."
        )
        ctx.saves.save(career.KEY, career)

    cup = career.continental_cup
    assert cup is not None
    title = career.continental_cup_title or cup.TITLE
    cup.TITLE = title
    while True:
        if cup.champion is not None:
            champion, runner, third = cup.podium or (cup.champion, cup.champion, cup.champion)
            ctx.ui.speak(
                f"Terminó {title}. Campeón: {champion.name}. "
                f"Subcampeón: {runner.name}. Tercer lugar: {third.name}."
            )
            ctx.ui.reader(
                f"Resumen de {title}",
                [f"Campeón: {champion.name}", f"Subcampeón: {runner.name}",
                 f"Tercer lugar: {third.name}", *cup.top_scorers(10), *cup.top_assists(10)],
            )
            career.finish_continental_cup()
            ctx.saves.save(career.KEY, career)
            return

        phase = cup.phase_name()
        match_index = cup.user_match_index()
        labels: list[str] = []
        actions: list[str] = []
        if match_index is not None:
            home, away = cup.pairs[match_index]
            rival = away if home is cup.user_team else home
            labels.extend([f"Jugar contra {rival.name}", f"Simular mi partido contra {rival.name}"])
            actions.extend(["play", "simulate"])
        else:
            labels.append(f"Simular {phase}")
            actions.append("phase")
        labels.extend(["Ver tabla del grupo", "Ver resultados", "Ver goleadores", "Ver mejores asistentes", "Guardar y volver"])
        actions.extend(["table", "results", "scorers", "assists", "save"])
        choice = ctx.ui.menu(
            f"{title} {career.continental_cup_year}. {phase}. Selección: {career.managed_team.name}.",
            labels,
        )
        if choice is None or actions[choice] == "save":
            ctx.saves.save(career.KEY, career)
            return
        action = actions[choice]
        if action in ("play", "simulate"):
            run_tournament_match(ctx, cup, simulate=action == "simulate")
            cup.simulate_remaining(ctx.match_settings())
            notice = cup.close_phase()
            if notice:
                ctx.ui.speak(notice)
        elif action == "phase":
            cup.simulate_remaining(ctx.match_settings())
            notice = cup.close_phase()
            if notice:
                ctx.ui.speak(notice)
        elif action == "table":
            group = cup.group_of(cup.user_team)
            if group:
                ctx.ui.reader(f"Tabla del grupo de {career.managed_team.name}", cup.table_lines(group))
        elif action == "results":
            phases = list(dict.fromkeys(row[0] for row in cup.history))
            ctx.ui.reader(f"Resultados de {title}", cup.results_lines(phases[-1]) if phases else ["Sin resultados."])
        elif action == "scorers":
            ctx.ui.reader(f"Goleadores de {title}", cup.top_scorers(20) or ["Todavía no hay goleadores."])
        elif action == "assists":
            ctx.ui.reader(f"Asistencias de {title}", cup.top_assists(20) or ["Todavía no hay asistencias."])
        ctx.saves.save(career.KEY, career)


def _play_nations_league(ctx: GameContext, career: InternationalCareer) -> None:
    """Run the global Nations League through the existing accessible match hub."""
    if career.nations_league is None:
        try:
            cup = career.create_nations_league()
        except ValueError as exc:
            ctx.ui.speak(str(exc))
            return
        ctx.ui.speak(
            f"Comienza la Liga Mundial de Naciones {career.year}. "
            f"Participan {len(cup.teams)} selecciones y dirige a {cup.user_team.name}."
        )
        ctx.saves.save(career.KEY, career)
    else:
        cup = career.nations_league
    assert cup is not None
    while True:
        if cup.champion is not None:
            champion = cup.champion.name
            runner_up = cup.runner_up.name if cup.runner_up else "sin registro"
            ctx.ui.speak(
                f"Terminó la Liga Mundial de Naciones. Campeón: {champion}. "
                f"Subcampeón: {runner_up}."
            )
            ctx.ui.reader(
                "Resumen de la Liga de Naciones",
                [f"Campeón: {champion}", f"Subcampeón: {runner_up}", *cup.top_scorers(10)],
            )
            career.finish_nations_league()
            ctx.saves.save(career.KEY, career)
            return

        phase = cup.phase_name()
        index = cup.user_match_index()
        labels: list[str] = []
        actions: list[str] = []
        if index is not None:
            home, away = cup.pairs[index]
            rival = away if home is cup.user_team else home
            labels.extend([f"Jugar contra {rival.name}", f"Simular mi partido contra {rival.name}"])
            actions.extend(["play", "simulate"])
        else:
            labels.append(f"Simular {phase}")
            actions.append("phase")
        labels.extend(["Ver clasificación", "Ver resultados", "Ver goleadores", "Guardar y volver"])
        actions.extend(["table", "results", "scorers", "save"])
        choice = ctx.ui.menu(
            f"Liga Mundial de Naciones. {career.year}. {phase}. Tu selección: {cup.user_team.name}.",
            labels,
        )
        if choice is None or actions[choice] == "save":
            ctx.saves.save(career.KEY, career)
            return
        action = actions[choice]
        if action in ("play", "simulate"):
            run_tournament_match(ctx, cup, simulate=action == "simulate")
            cup.simulate_remaining(ctx.match_settings())
            notice = cup.close_step()
            if notice:
                ctx.ui.speak(notice)
        elif action == "phase":
            cup.simulate_remaining(ctx.match_settings())
            notice = cup.close_step()
            if notice:
                ctx.ui.speak(notice)
        elif action == "table":
            ctx.ui.reader("Clasificación de la Liga de Naciones", cup.table_lines())
        elif action == "results":
            phases = list(dict.fromkeys(row[0] for row in cup.history))
            lines = cup.results_lines(phases[-1]) if phases else ["Sin resultados."]
            ctx.ui.reader("Resultados de la Liga de Naciones", lines)
        elif action == "scorers":
            ctx.ui.reader(
                "Goleadores de la Liga de Naciones",
                cup.top_scorers(20) or ["Todavía no hay goleadores."],
            )
        ctx.saves.save(career.KEY, career)

def _toggle_favorite(ctx: GameContext, career: InternationalCareer) -> None:
    squad = _national_squad(ctx, career, career.next_day or WINDOW_DAYS[-1])
    players = sorted(squad.players, key=lambda player: (player.position, -player.overall, player.name.casefold()))
    if not players:
        ctx.ui.speak("La plantilla de tu selección está vacía.")
        return
    selected = ctx.ui.menu("Jugador favorito. Elige a quién destacar", [player.name for player in players])
    if selected is None:
        return
    name = players[selected].name
    key = normalize_text(name)
    existing = {normalize_text(item): item for item in career.favorites}
    if key in existing:
        career.favorites = [item for item in career.favorites if normalize_text(item) != key]
        ctx.ui.speak(f"{name} dejó de ser favorito.")
    else:
        career.favorites.append(name)
        ctx.ui.speak(f"{name} será tenido en cuenta para futuras convocatorias.")


def run_international_career(ctx: GameContext, career: InternationalCareer) -> None:
    while True:
        if career.continental_cup is not None:
            _play_continental_cup(ctx, career)
            if career.continental_cup is None:
                continue
            return
        if career.nations_league is not None:
            _play_nations_league(ctx, career)
            if career.nations_league is None:
                continue
            return
        pending = _pending_view(ctx, career)
        if career.world_cup is not None:
            _play_world_cup(ctx, career)
            if career.world_cup is None:
                continue
            return
        if career.window_index < len(WINDOW_DAYS):
            calendar = f"Próxima ventana: día {WINDOW_DAYS[career.window_index]}"
        else:
            calendar = "Las cinco ventanas de este año ya se disputaron. Puedes avanzar al siguiente año."
        status = (
            f"Carrera internacional. {career.year}. Diriges a {career.managed_team.name}. "
            f"{calendar}."
        )
        labels = []
        actions = []
        if pending is not None:
            row = career.results[pending.result_index]
            rival = pending.rival_team.name
            labels.extend([f"Jugar eliminatoria contra {rival}", f"Simular eliminatoria contra {rival}"])
            actions.extend(["play", "simulate"])
        else:
            if career.window_index < len(WINDOW_DAYS):
                labels.append(f"Avanzar a la próxima ventana, día {career.next_day}")
                actions.append("advance")
        labels.extend(["Ver tabla de mi grupo", "Ver calendario y resultados", "Ver ranking de selecciones",
                       "Consultar convocatoria", "Elegir jugadores favoritos"])
        actions.extend(["table", "results", "ranking", "squad", "favorites"])
        if career.continental_qualified():
            event = career.continental_event()
            if event is not None:
                labels.append(f"Disputar {event[0]}")
                actions.append("continental")
        if career.continental_history:
            labels.append("Ver campeones de torneos continentales")
            actions.append("continental_history")
        if career.qualifying_complete():
            labels.append("Iniciar el Mundial")
            actions.append("world")
        if career.nations_league_available:
            labels.append("Iniciar la Liga Mundial de Naciones")
            actions.append("nations")
        if career.nations_league_history:
            labels.append("Ver campeones de la Liga de Naciones")
            actions.append("nations_history")
        if career.world_history:
            labels.append("Ver campeones del Mundial")
            actions.append("world_history")
        if career.window_index >= len(WINDOW_DAYS):
            labels.append("Avanzar al siguiente año")
            actions.append("year")
        labels.append("Guardar y volver al menú")
        actions.append("save")
        choice = ctx.ui.menu(status, labels)
        if choice is None or actions[choice] == "save":
            ctx.saves.save(career.KEY, career)
            return
        action = actions[choice]
        if action == "advance":
            try:
                indexes = career.advance_window()
                pending = _pending_view(ctx, career)
                played = sum(career.results[index]["home_goals"] is not None for index in indexes)
                if indexes:
                    ctx.ui.speak(f"Ventana internacional procesada. Se simularon {played} partidos.")
                else:
                    ctx.ui.speak("Esta ventana no tiene partido de clasificación para tu grupo. Puedes consultar los resultados o avanzar a la próxima fecha.")
                if pending:
                    ctx.ui.speak(f"Tu selección debe jugar contra {pending.rival_team.name}.")
            except ValueError as exc:
                ctx.ui.speak(str(exc))
        elif action in ("play", "simulate"):
            view = _pending_view(ctx, career)
            if view is not None:
                run_tournament_match(ctx, view, simulate=action == "simulate")
                ctx.ui.speak("El resultado quedó registrado en las eliminatorias.")
        elif action == "table":
            group = career.group_for_managed()
            ctx.ui.reader(f"Clasificación de {group}", _group_lines(career, group))
        elif action == "results":
            ctx.ui.reader("Calendario y resultados internacionales", _all_results(career))
        elif action == "ranking":
            lines = [f"{index}. {career.teams[key].name}, valoración {rating:.1f}."
                     for index, (key, rating) in enumerate(sorted(career.ratings.items(), key=lambda item: (-item[1], career.teams[item[0]].name.casefold()))[:50], 1)]
            ctx.ui.reader("Ranking de selecciones", lines)
        elif action == "squad":
            team = _national_squad(ctx, career, career.next_day or 258)
            ctx.ui.reader(f"Convocatoria de {team.name}", squad_lines(team))
        elif action == "favorites":
            _toggle_favorite(ctx, career)
        elif action == "continental":
            _play_continental_cup(ctx, career)
        elif action == "continental_history":
            ctx.ui.reader("Historial de torneos continentales", [
                f"{row['year']}: {row['competition']}, campeón {row['champion']}, "
                f"subcampeón {row.get('runner_up') or 'sin registro'}, "
                f"tercer lugar {row.get('third_place') or 'sin registro'}."
                for row in career.continental_history
            ])
        elif action == "world":
            _play_world_cup(ctx, career)
        elif action == "nations":
            try:
                career.create_nations_league()
                _play_nations_league(ctx, career)
            except ValueError as exc:
                ctx.ui.speak(str(exc))
        elif action == "nations_history":
            ctx.ui.reader("Historial de la Liga de Naciones", [
                f"{row['year']}: campeón {row['champion']}, "
                f"subcampeón {row.get('runner_up') or 'sin registro'}."
                for row in career.nations_league_history
            ])
        elif action == "world_history":
            ctx.ui.reader("Historial de Mundiales", [
                f"{row['year']}: campeón {row['champion']}, "
                f"subcampeón {row.get('runner_up') or 'sin registro'}."
                for row in career.world_history
            ])
        elif action == "year":
            try:
                career.advance_year()
                ctx.ui.speak(f"Comienza el año internacional {career.year}.")
            except ValueError as exc:
                ctx.ui.speak(str(exc))
        ctx.saves.save(career.KEY, career)
