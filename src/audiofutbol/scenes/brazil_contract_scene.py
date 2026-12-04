"""Accessible player-contract, payroll and loan management for BrazilianCareer."""
from __future__ import annotations

import re
from collections.abc import Callable

from audiofutbol.domain.competitions.brazil_career import BrazilianCareer
from audiofutbol.domain.competitions.career_contracts import player_identity
from audiofutbol.domain.competitions.career_market import monthly_wage
from audiofutbol.domain.competitions.career_squad import can_release, can_sign, club_key
from audiofutbol.domain.models import POSITION_NAMES_ES, Player
from audiofutbol.scenes.base import GameContext
from audiofutbol.scenes.career_management import money, open_menu
from audiofutbol.ui.text_entry import text_entry


def _amount(ctx: GameContext, prompt: str, initial: int, currency: str, *, maximum: int = 2_000_000_000) -> int | None:
    raw = text_entry(ctx.ui, f"{prompt}. Importe en {currency}, sin decimales", str(initial), max_length=13)
    if raw is None:
        return None
    clean = re.sub(r"[ .]", "", raw.strip())
    if not re.fullmatch(r"[0-9]{1,10}", clean) or int(clean) > maximum:
        ctx.ui.speak(f"El importe debe ser un número entre cero y {maximum:,}.")
        return None
    return int(clean)


def _duration(ctx: GameContext, prompt: str, values: tuple[int, ...]) -> int | None:
    index = ctx.ui.menu(prompt, [f"{value} temporada(s)" for value in values] + ["Volver"])
    return values[index] if index is not None and 0 <= index < len(values) else None


def _consult(ctx: GameContext, career: BrazilianCareer) -> None:
    key = club_key(career.managed)
    contracts = career.market.contracts_for(career.managed)
    lines = [
        f"Club: {career.managed}.",
        f"Presupuesto para fichajes: {money(career.market.balance, career.currency)}.",
        f"Nómina mensual: {money(career.market.monthly_payroll_cost(career.club, career.year), career.currency)}.",
        f"Fondo salarial: {money(career.market.payroll_accounts.get(key, 0), career.currency)}.",
        f"Atrasos salariales: {money(career.market.payroll_arrears.get(key, 0), career.currency)}.",
        "Los salarios se pagan cada treinta días desde el fondo separado del presupuesto de fichajes.",
        "Contratos de jugadores:",
    ]
    for contract in contracts:
        lines.append(
            f"{contract.player_name}. Hasta {contract.end_year}. Salario mensual "
            f"{money(contract.monthly_wage, career.currency)}. Primas: presencia "
            f"{money(contract.appearance_bonus, career.currency)}, gol "
            f"{money(contract.goal_bonus, career.currency)}, portería a cero "
            f"{money(contract.clean_sheet_bonus, career.currency)}. "
            f"Partidos {contract.appearances}, goles {contract.goals}."
        )
    if not contracts:
        lines.append("Todavía no hay contratos registrados.")
    loans = [loan for loan in career.market.loans
             if club_key(loan.parent_club) == key or club_key(loan.temporary_club) == key]
    lines.append(f"Cesiones vigentes: {len(loans)}.")
    ctx.ui.reader("Contratos, salarios y cesiones de Brasil", lines)


def _renew(ctx: GameContext, career: BrazilianCareer, changed: Callable[[], None]) -> None:
    if not career.window:
        ctx.ui.speak("Solo puedes renovar durante una ventana de fichajes o entre temporadas.")
        return
    players = sorted(career.club.players, key=lambda p: p.name.casefold())
    if not players:
        ctx.ui.speak("No hay jugadores para renovar.")
        return
    selected = ctx.ui.menu("Elige al jugador cuyo contrato quieres renovar", [p.name for p in players] + ["Volver"])
    if selected is None or selected >= len(players):
        return
    player = players[selected]
    contract = career.market.contract_for(career.managed, player)
    if contract is None:
        contract = career.market.ensure_contract(career.club, player, career.year)
    duration = _duration(ctx, f"Duración del nuevo contrato de {player.name}", (2, 3, 4, 5))
    if duration is None:
        return
    salary = _amount(ctx, "Nuevo salario mensual", contract.monthly_wage, career.currency, maximum=200_000_000)
    if salary is None or salary <= 0:
        return
    signing = _amount(ctx, "Prima de renovación", 0, career.currency)
    if signing is None:
        return
    appearance = _amount(ctx, "Prima por disputar un partido", contract.appearance_bonus, career.currency, maximum=100_000_000)
    if appearance is None:
        return
    goal = _amount(ctx, "Prima por cada gol", contract.goal_bonus, career.currency, maximum=100_000_000)
    if goal is None:
        return
    clean = _amount(ctx, "Prima por portería a cero", contract.clean_sheet_bonus, career.currency, maximum=100_000_000)
    if clean is None:
        return
    if not ctx.ui.confirm(
        f"¿Renovar a {player.name} por {duration} temporadas, con salario mensual "
        f"de {money(salary, career.currency)} y prima de firma de {money(signing, career.currency)}?"
    ):
        return
    try:
        updated = career.market.renew_contract(
            club=career.club, player=player, year=career.year, seasons=duration,
            monthly_salary=salary, signing_bonus=signing, appearance_bonus=appearance,
            goal_bonus=goal, clean_sheet_bonus=clean,
        )
        career.market.ensure_payroll_reserve(career.club, career.year)
    except ValueError as exc:
        ctx.ui.speak(str(exc))
        return
    career.notify(f"Contrato renovado: {player.name} hasta {updated.end_year}.")
    ctx.ui.speak(f"Contrato renovado hasta {updated.end_year}.")
    changed()


def _loan_in(ctx: GameContext, career: BrazilianCareer, changed: Callable[[], None]) -> None:
    if not career.window:
        ctx.ui.speak("Las cesiones solo se pueden negociar durante una ventana de fichajes o entre temporadas.")
        return
    sellers = sorted((team for team in career.clubs.values() if team is not career.club), key=lambda t: t.name.casefold())
    selected = ctx.ui.menu("Elige el club propietario", [team.name for team in sellers] + ["Volver"])
    if selected is None or selected >= len(sellers):
        return
    seller = sellers[selected]
    players = sorted((p for p in seller.players if can_release(seller, p) and can_sign(career.club, p.name)),
                     key=lambda p: p.name.casefold())
    if not players:
        ctx.ui.speak("Ese club no tiene jugadores disponibles para cederte.")
        return
    player_index = ctx.ui.menu(f"Jugadores disponibles de {seller.name}", [
        f"{p.name}, {POSITION_NAMES_ES.get(p.position, p.position)}, media {p.overall}." for p in players
    ] + ["Volver"])
    if player_index is None or player_index >= len(players):
        return
    player = players[player_index]
    seasons = _duration(ctx, f"Duración de la cesión de {player.name}", (1, 2))
    if seasons is None:
        return
    share = _amount(ctx, "Porcentaje del salario que pagará tu club", 50, "por ciento", maximum=100)
    fee = _amount(ctx, "Prima de cesión que pagarás", 0, career.currency)
    option = _amount(ctx, "Opción de compra. Escribe 0 si no habrá opción", 0, career.currency)
    if share is None or fee is None or option is None:
        return
    if not ctx.ui.confirm(
        f"¿Traer cedido a {player.name} desde {seller.name} por {seasons} temporada(s)? "
        f"Tu club pagará {share}% del salario y una prima de {money(fee, career.currency)}."
    ):
        return
    try:
        loan = career.loan_player_in(
            seller, player, seasons=seasons, wage_share_percent=share, loan_fee=fee,
            option_to_buy_price=option or None,
        )
    except ValueError as exc:
        ctx.ui.speak(str(exc))
        return
    suffix = f". Opción de compra: {money(loan.option_to_buy_price, career.currency)}" if loan.option_to_buy_price else ". Sin opción de compra"
    ctx.ui.speak(f"Cesión formalizada para {player.name}{suffix}.")
    changed()


def _loan_out(ctx: GameContext, career: BrazilianCareer, changed: Callable[[], None]) -> None:
    if not career.window:
        ctx.ui.speak("Las cesiones solo se pueden negociar durante una ventana de fichajes o entre temporadas.")
        return
    players = sorted((p for p in career.club.players if can_release(career.club, p)), key=lambda p: p.name.casefold())
    if not players:
        ctx.ui.speak("No puedes ceder jugadores sin debilitar tu plantilla.")
        return
    pidx = ctx.ui.menu("Elige al jugador que saldrá cedido", [p.name for p in players] + ["Volver"])
    if pidx is None or pidx >= len(players):
        return
    player = players[pidx]
    borrowers = sorted((team for team in career.clubs.values()
                        if team is not career.club and can_sign(team, player.name)), key=lambda t: t.name.casefold())
    if not borrowers:
        ctx.ui.speak("No hay clubes con espacio para recibir al jugador.")
        return
    bidx = ctx.ui.menu("Elige el club que recibirá al jugador", [t.name for t in borrowers] + ["Volver"])
    if bidx is None or bidx >= len(borrowers):
        return
    borrower = borrowers[bidx]
    seasons = _duration(ctx, f"Duración de la cesión de {player.name}", (1, 2))
    if seasons is None:
        return
    share = _amount(ctx, "Porcentaje del salario que pagará el club receptor", 50, "por ciento", maximum=100)
    fee = _amount(ctx, "Prima de cesión que recibirás", 0, career.currency)
    option = _amount(ctx, "Precio de opción de compra. 0 para no incluirla", 0, career.currency)
    if share is None or fee is None or option is None:
        return
    if not ctx.ui.confirm(
        f"¿Ceder a {player.name} a {borrower.name} por {seasons} temporada(s)? "
        f"El club receptor pagará {share}% del salario y recibirás {money(fee, career.currency)}."
    ):
        return
    try:
        loan = career.loan_player_out(
            player, borrower, seasons=seasons, wage_share_percent=share,
            loan_fee=fee, option_to_buy_price=option or None,
        )
    except ValueError as exc:
        ctx.ui.speak(str(exc))
        return
    suffix = f". Opción de compra: {money(loan.option_to_buy_price, career.currency)}" if loan.option_to_buy_price else ". Sin opción de compra"
    ctx.ui.speak(f"Cesión formalizada: {player.name} a {borrower.name}{suffix}.")
    changed()


def _loan_desk(ctx: GameContext, career: BrazilianCareer, changed: Callable[[], None]) -> None:
    key = club_key(career.managed)
    loans = sorted((loan for loan in career.market.loans
                    if club_key(loan.parent_club) == key or club_key(loan.temporary_club) == key),
                   key=lambda item: (item.end_year, item.player_name.casefold()))
    if not loans:
        ctx.ui.speak("Tu club no tiene cesiones registradas.")
        return
    labels = []
    for loan in loans:
        direction = "recibido" if club_key(loan.temporary_club) == key else "cedido"
        option = f". Opción {money(loan.option_to_buy_price, career.currency)}" if loan.option_to_buy_price else ". Sin opción de compra"
        labels.append(
            f"{loan.player_name}. {direction}. Club propietario {loan.parent_club}; destino {loan.temporary_club}. "
            f"Hasta {loan.end_year}. {loan.wage_share_percent}% del salario a cargo del receptor{option}."
        )
    while loans:
        selected = ctx.ui.menu("Cesiones de tu club", labels + ["Volver"])
        if selected is None or selected >= len(loans):
            return
        loan = loans[selected]
        incoming = club_key(loan.temporary_club) == key
        due = loan.end_year <= career.year
        actions = []
        if incoming and due and career.window:
            if loan.option_to_buy_price:
                actions.append("Ejercer opción de compra")
            actions.extend(["Devolver al club propietario", "Consultar cesión"])
        else:
            actions.append("Consultar cesión")
        choice = ctx.ui.menu(labels[selected], actions + ["Volver"])
        if choice is None or choice >= len(actions):
            continue
        if actions[choice] == "Ejercer opción de compra":
            player = next((p for p in career.club.players
                           if player_identity(p.player_id, p.name) == player_identity(loan.player_id, loan.player_name)), None)
            if player is None:
                ctx.ui.speak("No se encontró al jugador cedido.")
                continue
            seasons = _duration(ctx, f"Contrato permanente para {player.name}", (2, 3, 4, 5))
            if seasons is None:
                continue
            salary = _amount(ctx, "Salario mensual del contrato permanente",
                             monthly_wage(player, seasons=seasons, year=career.year), career.currency, maximum=200_000_000)
            if salary is None or salary <= 0:
                continue
            if not ctx.ui.confirm(
                f"¿Pagar {money(loan.option_to_buy_price, career.currency)} a {loan.parent_club} "
                f"y firmar a {player.name} por {seasons} temporadas?"
            ):
                continue
            try:
                career.exercise_loan_option(loan, seasons=seasons, monthly_salary=salary)
            except ValueError as exc:
                ctx.ui.speak(str(exc))
                continue
            ctx.ui.speak(f"{player.name} ya pertenece a {career.managed}.")
            changed()
            return
        if actions[choice] == "Devolver al club propietario":
            if not ctx.ui.confirm(f"¿Devolver a {loan.player_name} a {loan.parent_club}?"):
                continue
            try:
                player = career.return_expired_loan(loan)
            except ValueError as exc:
                ctx.ui.speak(str(exc))
                continue
            ctx.ui.speak(f"{player.name} regresó a {loan.parent_club}.")
            changed()
            return
        ctx.ui.reader("Detalle de la cesión", [labels[selected],
            "Cuando venza una cesión recibida con opción de compra, podrás comprar al jugador o devolverlo explícitamente."])
        return


def _free_agents(ctx: GameContext, career: BrazilianCareer, changed: Callable[[], None]) -> None:
    while career.market.released_free_agents:
        agents = sorted(career.market.released_free_agents, key=lambda p: p.name.casefold())
        selected = ctx.ui.menu("Agentes libres por vencimiento de contrato", [
            f"{p.name}, {POSITION_NAMES_ES.get(p.position, p.position)}, media {p.overall}." for p in agents
        ] + ["Volver"])
        if selected is None or selected >= len(agents):
            return
        player = agents[selected]
        seasons = _duration(ctx, f"Contrato para {player.name}", (2, 3, 4, 5))
        if seasons is None:
            continue
        salary = _amount(ctx, "Salario mensual", monthly_wage(player, seasons=seasons, year=career.year), career.currency, maximum=200_000_000)
        signing = _amount(ctx, "Prima de firma", 0, career.currency)
        if salary is None or salary <= 0 or signing is None:
            continue
        if not career.window:
            ctx.ui.speak("Solo puedes contratar agentes libres en una ventana de fichajes o entre temporadas.")
            return
        if not ctx.ui.confirm(f"¿Firmar a {player.name} por {seasons} temporadas?"):
            continue
        try:
            signed = career.market.sign_released_free_agent(
                club=career.club, player=player, year=career.year, day=career.day,
                seasons=seasons, monthly_salary=salary, signing_bonus=signing,
            )
            career.refresh_clubs(career.club)
        except ValueError as exc:
            ctx.ui.speak(str(exc))
            continue
        career.notify(f"Agente libre contratado: {signed.name}.")
        ctx.ui.speak(f"{signed.name} se incorporó al club.")
        changed()
        return
    ctx.ui.speak("No hay agentes libres por vencimiento de contrato.")


def run_brazil_contracts(ctx: GameContext, career: BrazilianCareer, changed: Callable[[], None]) -> None:
    """Brazil-specific bridge to the common contract and payroll engine."""
    cursor = 0
    while True:
        active = [item for item in career.market.contracts_for(career.managed) if item.active(career.year)]
        loans = sum(club_key(item.parent_club) == club_key(career.managed)
                    or club_key(item.temporary_club) == club_key(career.managed) for item in career.market.loans)
        actions = [
            ("Consultar contratos y nómina", lambda: _consult(ctx, career)),
            ("Renovar contrato de un jugador", lambda: _renew(ctx, career, changed)),
            ("Traer un jugador cedido", lambda: _loan_in(ctx, career, changed)),
            ("Ceder un jugador a otro club", lambda: _loan_out(ctx, career, changed)),
            (f"Consultar cesiones y opciones de compra ({loans})", lambda: _loan_desk(ctx, career, changed)),
            (f"Agentes libres por vencimiento ({len(career.market.released_free_agents)})", lambda: _free_agents(ctx, career, changed)),
        ]
        index = open_menu(
            ctx, f"Contratos de {career.managed}. {len(active)} contratos activos. "
                 f"Nómina mensual {money(career.market.monthly_payroll_cost(career.club, career.year), career.currency)}.",
            actions, cursor,
        )
        if index is None:
            return
        cursor = index
