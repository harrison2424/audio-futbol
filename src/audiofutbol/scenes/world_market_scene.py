"""Spoken scout filters and the calendar-driven market desk."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace

from audiofutbol.domain.competitions.career_core import FIRST_YEAR, SEASON_DAYS, career_date
from audiofutbol.domain.competitions.career_recruitment import RecruitmentFilter, player_age, search_players
from audiofutbol.domain.competitions.career_market import monthly_wage
from audiofutbol.domain.competitions.career_squad import can_release, can_sign, club_key
from audiofutbol.data.historical_progression import purchased_historical_free_agent_players
from audiofutbol.domain.competitions.career_transfer_desk import OPEN, TransferTalk
from audiofutbol.domain.competitions.world_career import WorldCareer
from audiofutbol.domain.competitions.career_core import ManagerCareer
from audiofutbol.domain.models import POSITION_NAMES_ES
from audiofutbol.domain.formations import role_text
from audiofutbol.scenes.base import GameContext
from audiofutbol.scenes.career_management import MenuAction, money, open_menu
from audiofutbol.scenes.world_career_ui import _pick, choose_world_league
from audiofutbol.ui.text_entry import text_entry

_STATES = {
    "pending": "esperando respuesta", "counter": "contraoferta", "offered": "oferta recibida",
    "agreed": "acuerdo por confirmar", "closed": "cerrada", "expired": "vencida",
    "rejected": "rechazada", "withdrawn": "retirada",
}


def _date(elapsed: int) -> str:
    year, day = divmod(elapsed, SEASON_DAYS)
    return career_date(FIRST_YEAR + year, day)


def _money(career: ManagerCareer, amount: int) -> str:
    return money(amount, career.currency)


def _amount(ctx: GameContext, prompt: str, initial: int) -> int | None:
    value = text_entry(ctx.ui, prompt + ". Importe en euros, sin decimales", str(initial), max_length=13)
    if value is None:
        return None
    clean = re.sub(r"[ .]", "", value)
    if not re.fullmatch(r"[0-9]{1,10}", clean) or not 0 < int(clean) <= 2_000_000_000:
        ctx.ui.speak("El importe no es válido.")
        return None
    return int(clean)


def _amount_value(
    ctx: GameContext, prompt: str, initial: int, *, minimum: int = 0, maximum: int = 2_000_000_000,
) -> int | None:
    entered = text_entry(ctx.ui, prompt + ". Importe en euros, sin decimales", str(initial), max_length=13)
    if entered is None:
        return None
    clean = re.sub(r"[ .]", "", entered.strip())
    if not clean:
        return initial
    if not re.fullmatch(r"[0-9]{1,10}", clean) or not minimum <= int(clean) <= maximum:
        ctx.ui.speak(f"El importe debe estar entre {minimum:,} y {maximum:,} euros.")
        return None
    return int(clean)


def _choose_duration(ctx: GameContext, title: str, values: tuple[int, ...]) -> int | None:
    index = ctx.ui.menu(title, [f"{value} temporada(s)" for value in values] + ["Volver"])
    return values[index] if index is not None and 0 <= index < len(values) else None


def _range(ctx: GameContext, name: str, current: tuple[int, int], limits: tuple[int, int]) -> tuple[int, int] | None:
    entered = text_entry(ctx.ui, f"{name}. Escribe un valor o un rango con guion. Vacío para todos",
                         "" if current == limits else f"{current[0]}-{current[1]}", max_length=12)
    if entered is None:
        return None
    if not entered:
        return limits
    parsed = re.fullmatch(r"([0-9]{1,2})(?:\s*-\s*([0-9]{1,2}))?", entered)
    if not parsed:
        ctx.ui.speak("Escribe un valor como 75 o un rango como 75 guion 90.")
        return None
    a, b = int(parsed[1]), int(parsed[2] or parsed[1])
    if not limits[0] <= a <= b <= limits[1]:
        ctx.ui.speak(f"El rango debe estar entre {limits[0]} y {limits[1]}.")
        return None
    return a, b


def _results(ctx: GameContext, career: WorldCareer, filters: RecruitmentFilter, changed: Callable[[], None]) -> None:
    ctx.ui.speak("Buscando jugadores.")
    candidates = search_players(career, filters)
    if not candidates:
        ctx.ui.speak("No encontré jugadores con estos filtros.")
        return
    shown = candidates[:180]
    label = f"{len(candidates)} resultados"
    if len(candidates) > len(shown):
        label += f". Primeros {len(shown)}; ajusta los filtros para acotar"
    labels = []
    for seller, p, value in shown:
        age, estimated = player_age(p, career.year)
        age_label = f"{age} años" + (" de juego" if estimated else "")
        labels.append(f"{p.name}, {seller.name}, {POSITION_NAMES_ES[p.position]}, "
                      f"media {p.overall}, {age_label}. Valor orientativo {_money(career, value)}.")
    selected = _pick(ctx, label, labels)
    if selected is None:
        return
    seller, player, reference = shown[selected]
    if not career.window:
        ctx.ui.speak("Puedes consultar jugadores fuera de la ventana, pero no presentar ofertas.")
        return
    amount = _amount(ctx, f"Oferta a {seller.name} por {player.name}", min(reference, career.market.balance))
    if amount is None or not ctx.ui.confirm(f"¿Enviar una oferta de {_money(career, amount)}? El dinero no se retira aún."):
        return
    try:
        talk = career.negotiations.bid(career, seller, player, amount)
    except ValueError as exc:
        ctx.ui.speak(str(exc))
        return
    ctx.ui.speak(f"Oferta enviada. Respuesta prevista: {_date(talk.response_due)}. No se movió dinero.")
    changed()


def _filter_menu(ctx: GameContext, career: WorldCareer, changed: Callable[[], None]) -> None:
    filters = RecruitmentFilter()
    cursor = 0

    def text(field: str, title: str) -> None:
        nonlocal filters
        value = text_entry(ctx.ui, title + ". Vacío para todos", getattr(filters, field), max_length=55)
        if value is not None:
            filters = replace(filters, **{field: value})

    def league() -> None:
        nonlocal filters
        kind = ctx.ui.menu("Filtrar por liga", ["Elegir una liga", "Todas las ligas", "Volver"])
        if kind == 0 and (key := choose_world_league(ctx, career.leagues)):
            filters = replace(filters, league=key)
        elif kind == 1:
            filters = replace(filters, league=None)

    def position() -> None:
        nonlocal filters
        keys = [None, *POSITION_NAMES_ES]
        selected = ctx.ui.menu("Posición", ["Todas", *POSITION_NAMES_ES.values(), "Volver"])
        if selected is not None and selected < len(keys):
            filters = replace(filters, position=keys[selected])

    def bracket(ages: bool) -> None:
        nonlocal filters
        current = (filters.min_age, filters.max_age) if ages else (filters.min_overall, filters.max_overall)
        value = _range(ctx, "Edad" if ages else "Media", current, (15, 99) if ages else (1, 99))
        if value:
            filters = replace(filters, min_age=value[0], max_age=value[1]) if ages else replace(
                filters, min_overall=value[0], max_overall=value[1])

    def toggle() -> None:
        nonlocal filters
        filters = replace(filters, affordable=not filters.affordable)

    def reset() -> None:
        nonlocal filters
        filters = RecruitmentFilter()
        ctx.ui.speak("Filtros restablecidos.")

    while True:
        league_label = career.leagues[filters.league].title if filters.league else "todas"
        idx = open_menu(ctx, "Buscar jugadores. Los filtros se pueden combinar", [
            ("Ver resultados", lambda: _results(ctx, career, filters, changed)),
            (f"Nombre: {filters.name or 'todos'}", lambda: text("name", "Nombre del jugador")),
            (f"Liga: {league_label}", league),
            (f"Club: {filters.club or 'todos'}", lambda: text("club", "Nombre del club")),
            (f"Posición: {POSITION_NAMES_ES.get(filters.position, 'todas')}", position),
            (f"Edad: {filters.min_age} a {filters.max_age}", lambda: bracket(True)),
            (f"Media: {filters.min_overall} a {filters.max_overall}", lambda: bracket(False)),
            (f"Solo dentro del presupuesto: {'sí' if filters.affordable else 'no'}", toggle),
            ("Limpiar filtros", reset),
        ], cursor)
        if idx is None:
            return
        cursor = idx


def _description(career: WorldCareer, talk: TransferTalk) -> str:
    other = talk.seller if talk.buying else talk.buyer
    detail = f". Respuesta prevista: {_date(talk.response_due)}" if talk.state == "pending" else ""
    if talk.state in OPEN:
        detail += f". Vence: {_date(talk.expires)}"
    return (f"{'Compra' if talk.buying else 'Venta'} de {talk.player}, {other}. {_STATES[talk.state]}. "
            f"{_money(career, talk.amount)}{detail}")


def _open_talk(ctx: GameContext, career: WorldCareer, talk: TransferTalk, changed: Callable[[], None]) -> None:
    def act(action: str) -> None:
        try:
            if action == "close" and ctx.ui.confirm(f"¿Cerrar el traspaso por {_money(career, talk.amount)}?"):
                career.negotiations.close(career, talk)
                ctx.ui.speak("Traspaso cerrado. Se actualizaron ambos presupuestos y plantillas.")
            elif action == "counter":
                amount = _amount(ctx, "Enviar contraoferta", talk.amount)
                if amount is None or not ctx.ui.confirm(f"¿Enviar {_money(career, amount)} como contraoferta?"):
                    return
                career.negotiations.counter(career, talk, amount)
                ctx.ui.speak(f"Contraoferta enviada. Respuesta prevista: {_date(talk.response_due)}.")
            elif action == "withdraw" and ctx.ui.confirm("¿Retirar o rechazar esta negociación?"):
                career.negotiations.withdraw(career, talk)
                ctx.ui.speak("Negociación cerrada sin cambiar el presupuesto.")
            else:
                return
        except ValueError as exc:
            ctx.ui.speak(str(exc))
            return
        changed()

    options: list[MenuAction] = []
    if career.window and talk.state in ("counter", "offered", "agreed"):
        options.append(("Aceptar y cerrar el traspaso", lambda: act("close")))
        if talk.state != "agreed" and talk.rounds < 3:
            options.append(("Enviar contraoferta", lambda: act("counter")))
    if talk.state in OPEN:
        options.append(("Rechazar o retirar", lambda: act("withdraw")))
    options.append(("Leer el estado", lambda: ctx.ui.reader("Detalles", [
        _description(career, talk), talk.reason or "La IA todavía no ha respondido.",
    ])))
    open_menu(ctx, _description(career, talk), options)


def _desk(ctx: GameContext, career: WorldCareer, changed: Callable[[], None]) -> None:
    while True:
        talks = sorted(career.negotiations.for_club(career.managed), key=lambda t: (t.state not in OPEN, -t.id))
        if not talks:
            ctx.ui.speak("No hay negociaciones todavía. Envía una oferta o avanza el calendario.")
            return
        pick = _pick(ctx, "Negociaciones. Primero las que siguen abiertas",
                     [_description(career, t) for t in talks])
        if pick is None:
            return
        _open_talk(ctx, career, talks[pick], changed)


def transfer_wait(ctx: GameContext, career: ManagerCareer, changed: Callable[[], None]) -> None:
    previous = career.inbox[-1:]
    days = career.wait_days(7, stop_on_news=True)
    if not days:
        ctx.ui.speak("No se puede avanzar más sin resolver la próxima jornada o cerrar la temporada.")
        return
    ctx.ui.speak(f"Avanzaste {days} día{'s' if days != 1 else ''}. {career_date(career.year, career.day)}.")
    if career.inbox[-1:] != previous:
        ctx.ui.speak(career.inbox[-1].text)
    changed()


def finances(ctx: GameContext, career: ManagerCareer) -> None:
    ctx.ui.reader("Dinero del club", [
        f"Presupuesto disponible: {_money(career, career.market.balance)}.",
        *[f"{career_date(x.year, x.day)}. {x.reason}. {'Ingreso' if x.amount >= 0 else 'Gasto'}: "
          f"{_money(career, abs(x.amount))}. Saldo: {_money(career, x.balance)}."
          for x in reversed(career.market.ledger)],
    ])


def ai_finances(ctx: GameContext, career: ManagerCareer) -> None:
    """Let the user inspect AI clubs' budgets, payroll reserves and contract dates."""
    clubs = sorted(
        (team for name, team in career.clubs.items() if club_key(name) != club_key(career.managed)),
        key=lambda team: team.name.casefold(),
    )
    if not clubs:
        ctx.ui.speak("No hay otros clubes en esta carrera.")
        return
    while True:
        labels = []
        for team in clubs:
            key = club_key(team.name)
            active = [item for item in career.market.contracts_for(team.name) if item.active(career.year)]
            expiring = sum(item.end_year == career.year for item in active)
            monthly = career.market.monthly_payroll_cost(team, career.year)
            reserve = career.market.payroll_accounts.get(key, 0)
            arrears = career.market.payroll_arrears.get(key, 0)
            labels.append(
                f"{team.name}. {len(active)} contratos activos; {expiring} vencen al cerrar la temporada; "
                f"nómina mensual {_money(career, monthly)}; fondo {_money(career, reserve)}; "
                f"atrasos {_money(career, arrears)}."
            )
        selected = ctx.ui.menu("Finanzas y contratos de los clubes de IA", labels + ["Volver"])
        if selected is None or selected == len(clubs):
            return
        team = clubs[selected]
        key = club_key(team.name)
        contracts = sorted(career.market.contracts_for(team.name), key=lambda item: item.player_name.casefold())
        active = [item for item in contracts if item.active(career.year)]
        expiring = [item for item in active if item.end_year == career.year]
        lines = [
            f"Presupuesto para fichajes: {_money(career, career.market.club_funds.get(key, 0))}.",
            f"Fondo salarial: {_money(career, career.market.payroll_accounts.get(key, 0))}.",
            f"Coste mensual estimado: {_money(career, career.market.monthly_payroll_cost(team, career.year))}.",
            f"Atrasos salariales: {_money(career, career.market.payroll_arrears.get(key, 0))}.",
            f"Contratos activos: {len(active)}. Vencen al terminar la temporada: {len(expiring)}.",
            "Contratos del equipo:",
        ]
        if contracts:
            lines.extend(
                f"{item.player_name}: {item.monthly_wage:,} {career.currency} al mes, hasta {item.end_year}."
                for item in contracts
            )
        else:
            lines.append("No hay contratos de jugadores registrados.")
        recent = career.market.payroll_ledgers.get(key, [])[-8:]
        lines.append("Movimientos recientes de nómina:")
        lines.extend(
            f"{entry.year}, día {entry.day}: {entry.reason}. Movimiento {entry.amount:+,} {career.currency}; "
            f"saldo {entry.balance:,} {career.currency}."
            for entry in reversed(recent)
        )
        events = [row for row in career.ai_contract_history if club_key(str(row.get("club", ""))) == key][-10:]
        if events:
            lines.append("Últimos vencimientos y renovaciones:")
            lines.extend(f"{row['year']}: {row['message']}" for row in reversed(events))
        ctx.ui.reader(f"Finanzas de {team.name}", lines)



def _sync_historical_free_agents(ctx: GameContext, career: WorldCareer) -> int:
    """Add acquired archive legends to this save's free-agent list exactly once."""
    acquired = purchased_historical_free_agent_players(ctx.paths, career_year=career.year)
    signed_ids = {
        player.player_id for team in career.clubs.values() for player in team.players
        if player.player_id
    }
    retired_ids = {
        player.regenerated_from for team in career.clubs.values() for player in team.players
        if player.is_regenerated and player.regenerated_from
    }
    present_ids = {player.player_id for player in career.market.free_agents if player.player_id}
    added = 0
    for player in acquired:
        if player.player_id in signed_ids or player.player_id in retired_ids or player.player_id in present_ids:
            continue
        career.market.free_agents.append(player)
        present_ids.add(player.player_id)
        added += 1
    return added


def _historical_free_agent_desk(
    ctx: GameContext, career: WorldCareer, changed: Callable[[], None],
) -> None:
    added = _sync_historical_free_agents(ctx, career)
    if added:
        changed()
    while True:
        agents = sorted(career.market.free_agents, key=lambda player: (player.name.casefold(), player.player_id))
        if not agents:
            ctx.ui.speak("Todavía no tienes leyendas adquiridas disponibles en el mercado de agentes libres. Compra leyendas en el Archivo Histórico para incorporarlas a esta lista.")
            return
        labels = []
        for player in agents:
            role = role_text(player.puesto) if player.puesto else POSITION_NAMES_ES.get(player.position, "posición no registrada")
            labels.append(f"{player.name}. {role}. Media {player.overall}. {player.nationality or 'Nacionalidad no registrada'}.")
        choice = _pick(ctx, f"Leyendas adquiridas como agentes libres. {len(agents)} disponibles", labels)
        if choice is None:
            return
        player = agents[choice]
        role = role_text(player.puesto) if player.puesto else POSITION_NAMES_ES.get(player.position, "posición no registrada")
        fee = max(1, monthly_wage(player, seasons=2, year=career.year) * 2)
        ctx.ui.reader(player.name, [
            f"Nacionalidad: {player.nationality or 'no registrada'}.",
            f"Puesto táctico: {role}.",
            f"Media de AudioFútbol: {player.overall}.",
            f"Edad de carrera: {player.age(career.year) or 'no registrada'}.",
            f"Identificador histórico: {player.player_id}.",
            f"Coste inicial orientativo del fichaje: {_money(career, fee)} (equivalente a dos mensualidades estimadas).",
            "La compra histórica ya está pagada con puntos. Este importe se descuenta del presupuesto del club al firmar.",
        ])
        if not career.window:
            ctx.ui.speak("Puedes consultar las leyendas, pero solo puedes incorporarlas durante una ventana de fichajes o entre temporadas.")
            continue
        if fee > career.market.balance:
            ctx.ui.speak(f"El fichaje cuesta {_money(career, fee)} y el presupuesto disponible es {_money(career, career.market.balance)}.")
            continue
        if not ctx.ui.confirm(f"¿Incorporar a {player.name} a {career.managed} por {_money(career, fee)}?"):
            continue
        try:
            signed = career.market.sign_free_agent(club=career.club, player=player, year=career.year, day=career.day)
            career.refresh_clubs(career.club)
        except ValueError as exc:
            ctx.ui.speak(str(exc))
            continue
        career.notify(f"Leyenda histórica incorporada a {career.managed}: {signed.name}.")
        ctx.ui.speak(f"{signed.name} ya forma parte de {career.managed}. Presupuesto restante: {_money(career, career.market.balance)}.")
        changed()


def _contract_summary(ctx: GameContext, career: WorldCareer) -> None:
    key = club_key(career.managed)
    contracts = career.market.contracts_for(career.managed)
    monthly = career.market.monthly_payroll_cost(career.club, career.year)
    reserve = career.market.payroll_accounts.get(key, 0)
    arrears = career.market.payroll_arrears.get(key, 0)
    lines = [
        f"Club: {career.managed}.",
        f"Nómina mensual estimada: {_money(career, monthly)}.",
        f"Fondo salarial reservado: {_money(career, reserve)}.",
        f"Nómina pendiente: {_money(career, arrears)}.",
        "Los salarios salen del fondo salarial asignado por la directiva, separado del presupuesto de fichajes.",
        "Los pagos se procesan cada treinta días de calendario. Las primas deportivas se acumulan hasta la siguiente nómina.",
        "Contratos vigentes:",
    ]
    for contract in contracts:
        lines.append(
            f"{contract.player_name}. Hasta {contract.end_year}. {contract.seasons} temporada(s). "
            f"Salario mensual {_money(career, contract.monthly_wage)}. "
            f"Primas: presencia {_money(career, contract.appearance_bonus)}, "
            f"gol {_money(career, contract.goal_bonus)}, portería a cero "
            f"{_money(career, contract.clean_sheet_bonus)}. "
            f"Partidos {contract.appearances}, goles {contract.goals}."
        )
    if not contracts:
        lines.append("No hay contratos registrados.")
    ctx.ui.reader("Contratos y nómina", lines)


def _renew_contract(ctx: GameContext, career: WorldCareer, changed: Callable[[], None]) -> None:
    if not career.window:
        ctx.ui.speak("Solo puedes renovar contratos durante una ventana de fichajes o entre temporadas.")
        return
    players = sorted(career.club.players, key=lambda player: player.name.casefold())
    if not players:
        ctx.ui.speak("No hay jugadores para renovar.")
        return
    index = _pick(ctx, "Elige al jugador cuyo contrato quieres renovar", [player.name for player in players])
    if index is None:
        return
    player = players[index]
    contract = career.market.contract_for(career.managed, player)
    if contract is None:
        contract = career.market.ensure_contract(career.club, player, career.year)
    duration = _choose_duration(ctx, f"Duración del nuevo contrato de {player.name}", (2, 3, 4, 5))
    if duration is None:
        return
    salary = _amount_value(ctx, "Nuevo salario mensual", contract.monthly_wage, minimum=1)
    if salary is None:
        return
    signing = _amount_value(ctx, "Prima de renovación. Usa 0 si no hay prima", 0)
    if signing is None:
        return
    appearance = _amount_value(ctx, "Prima por disputar un partido", contract.appearance_bonus)
    if appearance is None:
        return
    goal = _amount_value(ctx, "Prima por cada gol", contract.goal_bonus)
    if goal is None:
        return
    clean = _amount_value(ctx, "Prima del portero por portería a cero", contract.clean_sheet_bonus)
    if clean is None:
        return
    if not ctx.ui.confirm(
        f"¿Renovar a {player.name} por {duration} temporadas y {_money(career, salary)} mensuales? "
        f"Prima de renovación: {_money(career, signing)}."
    ):
        return
    try:
        result = career.market.renew_contract(
            club=career.club, player=player, year=career.year, seasons=duration,
            monthly_salary=salary, signing_bonus=signing, appearance_bonus=appearance,
            goal_bonus=goal, clean_sheet_bonus=clean,
        )
    except ValueError as exc:
        ctx.ui.speak(str(exc))
        return
    career.notify(f"Contrato renovado: {player.name} hasta {result.end_year}.")
    ctx.ui.speak(f"Contrato de {player.name} renovado hasta {result.end_year}.")
    changed()


def _loan_in(ctx: GameContext, career: WorldCareer, changed: Callable[[], None]) -> None:
    candidates = []
    for team in career.clubs.values():
        if team is career.club:
            continue
        if any(can_release(team, player) and can_sign(career.club, player.name) for player in team.players):
            candidates.append(team)
    candidates.sort(key=lambda team: team.name.casefold())
    if not candidates:
        ctx.ui.speak("No hay clubes con jugadores disponibles para cederte.")
        return
    club_index = _pick(ctx, "Elige el club propietario", [team.name for team in candidates])
    if club_index is None:
        return
    seller = candidates[club_index]
    available = sorted((player for player in seller.players if can_release(seller, player)
                        and can_sign(career.club, player.name)), key=lambda player: player.name.casefold())
    player_index = _pick(ctx, f"Jugadores disponibles de {seller.name}", [
        f"{player.name}. {POSITION_NAMES_ES.get(player.position, player.position)}. Media {player.overall}."
        for player in available
    ])
    if player_index is None:
        return
    player = available[player_index]
    duration = _choose_duration(ctx, f"Duración de la cesión de {player.name}", (1, 2))
    if duration is None:
        return
    share = _amount_value(ctx, "Porcentaje del salario que pagará tu club, de 0 a 100", 50, maximum=100)
    if share is None:
        return
    fee = _amount_value(ctx, "Prima de cesión que pagarás. Usa 0 si no hay prima", 0)
    if fee is None:
        return
    option = _amount_value(ctx, "Opción de compra al final de la cesión. Usa 0 para no incluirla", 0)
    if option is None:
        return
    if not ctx.ui.confirm(
        f"¿Traer cedido a {player.name} desde {seller.name} por {duration} temporada(s)? "
        f"Tu club asumirá el {share} por ciento del salario. Prima {_money(career, fee)}."
    ):
        return
    try:
        loan = career.loan_player_in(
            seller, player, seasons=duration, wage_share_percent=share,
            loan_fee=fee, option_to_buy_price=option or None,
        )
    except ValueError as exc:
        ctx.ui.speak(str(exc))
        return
    suffix = f". Opción de compra: {_money(career, loan.option_to_buy_price)}" if loan.option_to_buy_price else ". Sin opción de compra"
    ctx.ui.speak(f"Cesión acordada para {player.name}{suffix}.")
    changed()


def _loan_out(ctx: GameContext, career: WorldCareer, changed: Callable[[], None]) -> None:
    players = sorted((player for player in career.club.players if can_release(career.club, player)),
                     key=lambda player: player.name.casefold())
    if not players:
        ctx.ui.speak("No puedes ceder jugadores sin debilitar la plantilla.")
        return
    player_index = _pick(ctx, "Elige al jugador que saldrá cedido", [
        f"{player.name}. {POSITION_NAMES_ES.get(player.position, player.position)}. Media {player.overall}."
        for player in players
    ])
    if player_index is None:
        return
    player = players[player_index]
    clubs = sorted((team for team in career.clubs.values() if team is not career.club
                    and can_sign(team, player.name)), key=lambda team: team.name.casefold())
    if not clubs:
        ctx.ui.speak("No hay clubes con espacio para recibir a este jugador.")
        return
    club_index = _pick(ctx, "Elige el club que recibirá al jugador", [team.name for team in clubs])
    if club_index is None:
        return
    borrower = clubs[club_index]
    duration = _choose_duration(ctx, f"Duración de la cesión de {player.name}", (1, 2))
    if duration is None:
        return
    share = _amount_value(ctx, "Porcentaje del salario que pagará el club que lo recibe, de 0 a 100", 50, maximum=100)
    if share is None:
        return
    fee = _amount_value(ctx, "Prima que recibirás por la cesión. Usa 0 si no hay prima", 0)
    if fee is None:
        return
    option = _amount_value(ctx, "Precio de opción de compra del club receptor. Usa 0 para no incluirla", 0)
    if option is None:
        return
    if not ctx.ui.confirm(
        f"¿Ceder a {player.name} a {borrower.name} por {duration} temporada(s)? "
        f"El club receptor pagará el {share} por ciento de su salario. Recibirás {_money(career, fee)}."
    ):
        return
    try:
        loan = career.loan_player_out(
            player, borrower, seasons=duration, wage_share_percent=share,
            loan_fee=fee, option_to_buy_price=option or None,
        )
    except ValueError as exc:
        ctx.ui.speak(str(exc))
        return
    suffix = f". Opción de compra por {_money(career, loan.option_to_buy_price)}" if loan.option_to_buy_price else ". Sin opción de compra"
    ctx.ui.speak(f"Cesión formalizada: {player.name} a {borrower.name}{suffix}.")
    changed()


def _loan_desk(ctx: GameContext, career: WorldCareer, changed: Callable[[], None]) -> None:
    while True:
        loans = [loan for loan in career.market.loans
                 if loan.parent_club == career.managed or loan.temporary_club == career.managed]
        loans.sort(key=lambda loan: (loan.end_year, loan.player_name.casefold()))
        if not loans:
            ctx.ui.speak("Tu club no tiene cesiones vigentes.")
            return
        labels = []
        for loan in loans:
            direction = "recibido" if loan.temporary_club == career.managed else "cedido"
            option = f". Opción {_money(career, loan.option_to_buy_price)}" if loan.option_to_buy_price else ". Sin opción de compra"
            labels.append(
                f"{loan.player_name}. {direction} de {loan.parent_club} a {loan.temporary_club}. "
                f"Hasta {loan.end_year}. {loan.wage_share_percent} por ciento del salario a cargo del club receptor{option}."
            )
        selected = _pick(ctx, "Cesiones de tu club", labels)
        if selected is None:
            return
        loan = loans[selected]
        option_due = loan.end_year <= career.year
        if loan.temporary_club == career.managed and career.window and option_due:
            actions = []
            if loan.option_to_buy_price:
                actions.append("Ejercer opción de compra")
            actions.extend(["Devolver al club propietario", "Consultar cesión", "Volver"])
            choice = ctx.ui.menu(loan.player_name, actions)
            if choice == 0 and loan.option_to_buy_price:
                player = next((item for item in career.club.players
                               if item.player_id == loan.player_id or item.name == loan.player_name), None)
                if player is None:
                    ctx.ui.speak("No se encontró el jugador cedido en tu plantilla.")
                    continue
                duration = _choose_duration(ctx, f"Duración del contrato de {player.name}", (2, 3, 4, 5))
                if duration is None:
                    continue
                salary = _amount_value(ctx, "Salario mensual del nuevo contrato", monthly_wage(player, seasons=duration, year=career.year), minimum=1)
                if salary is None:
                    continue
                if not ctx.ui.confirm(
                    f"¿Pagar {_money(career, loan.option_to_buy_price)} a {loan.parent_club} por {loan.player_name} "
                    f"y firmarlo por {duration} temporadas con salario mensual de {_money(career, salary)}?"
                ):
                    continue
                try:
                    signed = career.exercise_loan_option(loan, seasons=duration, monthly_salary=salary)
                except ValueError as exc:
                    ctx.ui.speak(str(exc))
                    continue
                ctx.ui.speak(f"{signed.name} ya es jugador de {career.managed}.")
                changed()
            else:
                action_index = choice - (1 if loan.option_to_buy_price else 0)
                if action_index == 0:
                    if not ctx.ui.confirm(f"¿Devolver a {loan.player_name} a {loan.parent_club}?"):
                        continue
                    try:
                        returned = career.return_expired_loan(loan)
                    except ValueError as exc:
                        ctx.ui.speak(str(exc))
                        continue
                    ctx.ui.speak(f"{returned.name} regresó a {loan.parent_club}.")
                    changed()
                elif action_index == 1:
                    ctx.ui.reader("Detalle de la cesión", [labels[selected],
                        "La cesión llegó a su fecha de finalización. Puedes devolver al jugador o ejercer la opción de compra durante la ventana."])
        else:
            ctx.ui.reader("Detalle de la cesión", [labels[selected]])


def _released_free_agents(ctx: GameContext, career: WorldCareer, changed: Callable[[], None]) -> None:
    while True:
        agents = sorted(career.market.released_free_agents, key=lambda player: player.name.casefold())
        if not agents:
            ctx.ui.speak("No hay jugadores cuyo contrato haya terminado y estén disponibles como agentes libres.")
            return
        selected = _pick(ctx, "Agentes libres por finalización de contrato", [
            f"{player.name}. {POSITION_NAMES_ES.get(player.position, player.position)}. Media {player.overall}."
            for player in agents
        ])
        if selected is None:
            return
        player = agents[selected]
        duration = _choose_duration(ctx, f"Contrato para {player.name}", (2, 3, 4, 5))
        if duration is None:
            return
        salary = _amount_value(ctx, "Salario mensual ofrecido", monthly_wage(player, seasons=duration, year=career.year), minimum=1)
        if salary is None:
            return
        signing = _amount_value(ctx, "Prima de firma. Usa 0 si no hay prima", 0)
        if signing is None:
            return
        if not career.window:
            ctx.ui.speak("Solo puedes firmar agentes libres durante una ventana de fichajes o entre temporadas.")
            return
        if not ctx.ui.confirm(f"¿Ofrecer {duration} temporadas y {_money(career, salary)} mensuales a {player.name}?"):
            continue
        try:
            signed = career.market.sign_released_free_agent(
                club=career.club, player=player, year=career.year, day=career.day,
                seasons=duration, monthly_salary=salary, signing_bonus=signing,
            )
            career.refresh_clubs(career.club)
        except ValueError as exc:
            ctx.ui.speak(str(exc))
            continue
        career.notify(f"Agente libre contratado: {signed.name}.")
        ctx.ui.speak(f"{signed.name} firmó por {duration} temporadas.")
        changed()


def _contract_desk(ctx: GameContext, career: WorldCareer, changed: Callable[[], None]) -> None:
    cursor = 0
    while True:
        idx = open_menu(ctx, f"Contratos y cesiones de {career.managed}", [
            ("Consultar contratos, nómina y primas", lambda: _contract_summary(ctx, career)),
            ("Renovar contrato. Duración de dos a cinco temporadas", lambda: _renew_contract(ctx, career, changed)),
            (f"Traer jugador cedido: {sum(loan.temporary_club == career.managed for loan in career.market.loans)}", lambda: _loan_in(ctx, career, changed)),
            (f"Ceder jugador a otro club: {sum(loan.parent_club == career.managed for loan in career.market.loans)}", lambda: _loan_out(ctx, career, changed)),
            ("Consultar cesiones y ejercer opciones de compra", lambda: _loan_desk(ctx, career, changed)),
            (f"Agentes libres por fin de contrato: {len(career.market.released_free_agents)}", lambda: _released_free_agents(ctx, career, changed)),
        ], cursor)
        if idx is None:
            return
        cursor = idx

def run_world_market(ctx: GameContext, career: WorldCareer, changed: Callable[[], None]) -> None:
    cursor = 0
    added = _sync_historical_free_agents(ctx, career)
    if added:
        changed()
    while True:
        active = sum(t.state in OPEN for t in career.negotiations.for_club(career.managed))
        window = f"Ventana {career.window}" if career.window else "Mercado cerrado"
        idx = open_menu(ctx, f"Fichajes. {window}. Disponible: {_money(career, career.market.balance)}", [
            ("Buscar jugadores y filtrar", lambda: _filter_menu(ctx, career, changed)),
            (f"Leyendas históricas adquiridas: {len(career.market.free_agents)} disponibles", lambda: _historical_free_agent_desk(ctx, career, changed)),
            ("Contratos, salarios, primas y cesiones", lambda: _contract_desk(ctx, career, changed)),
            (f"Negociaciones: {active} abiertas", lambda: _desk(ctx, career, changed)),
            ("Avanzar días hasta novedades", lambda: transfer_wait(ctx, career, changed)),
            ("Dinero y movimientos", lambda: finances(ctx, career)),
        ], cursor)
        if idx is None:
            return
        cursor = idx
