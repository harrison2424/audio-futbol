"""Accessible shared board, commercial, scouting and negotiation interface.

The interface is shared by WorldCareer and BrazilianCareer. It does not replace
or mutate either career's league calendar; all transfers still go through the
career-owned CareerMarket and every management change is persisted in the save.
"""
from __future__ import annotations

from audiofutbol.data.club_pool import build_club_pool
from audiofutbol.domain.competitions.brazil_career import BrazilianCareer
from audiofutbol.domain.competitions.career_enhancements import CareerMarketAdapter, DressingRoomPersonnel
from audiofutbol.domain.competitions.career_management import SCOUT_FOCUSES
from audiofutbol.domain.competitions.career_market import monthly_wage, transfer_value
from audiofutbol.domain.competitions.world_career import WorldCareer
from audiofutbol.domain.football_regions import COUNTRY_REGIONS
from audiofutbol.domain.text import normalize_text


def _scouting_pool(ctx, career):
    """Use current official global rosters for external scouting, not only Brazil's 40 clubs."""
    pool = {}
    try:
        for team in build_club_pool(ctx.paths):
            key = normalize_text(team.team_id or team.name)
            pool[key] = team
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    for team in career.clubs.values():
        key = normalize_text(team.team_id or team.name)
        pool[key] = team
    return list(pool.values())


def _negotiate_brazilian_player(ctx, career: BrazilianCareer, report, seller, player, save) -> None:
    management = career.management
    asking = max(150_000, int(report.value_estimate or transfer_value(player, career.year)))
    try:
        talk = management.begin_negotiation(
            player, seller, asking,
            monthly_wage(player, seasons=3, year=career.year), contract_seasons=3,
        )
    except (ValueError, TypeError) as exc:
        ctx.ui.speak(f"No se pudo abrir la negociación: {exc}")
        return

    offers = [max(1, asking * 80 // 100), max(1, asking * 90 // 100), asking]
    choice = ctx.ui.menu(
        f"{seller.name} pide {asking:,} por {player.name}. Elige tu primera oferta",
        [f"Oferta prudente: {value:,}" for value in offers] + ["Cancelar"],
    )
    if choice is None or choice >= len(offers):
        talk.status = "retirada"
        save()
        return
    fee = offers[choice]
    if fee > career.market.balance:
        ctx.ui.speak("El presupuesto de fichajes no alcanza para esa oferta.")
        return
    accepted, counter = management.counter_negotiation(
        talk.negotiation_id, fee=fee, upfront=fee, installments=0,
        agent_fee=0, sell_on_percent=0,
    )
    if not accepted:
        if counter <= 0:
            ctx.ui.speak("El club rechazó la oferta.")
            save()
            return
        ctx.ui.speak(f"{seller.name} responde con una contraoferta de {counter:,}.")
        if not ctx.ui.confirm("¿Aceptar la contraoferta del club y pasar a negociar con el jugador?"):
            talk.status = "retirada"
            save()
            return
        if counter > career.market.balance:
            ctx.ui.speak("No dispones de fondos suficientes para aceptar la contraoferta.")
            talk.status = "retirada"
            save()
            return
        accepted, _ = management.counter_negotiation(
            talk.negotiation_id, fee=counter, upfront=counter, installments=0,
            agent_fee=0, sell_on_percent=0,
        )
        if not accepted:
            ctx.ui.speak("La negociación con el club terminó sin acuerdo.")
            save()
            return
        fee = counter

    wage = monthly_wage(player, seasons=3, year=career.year)
    terms = ctx.ui.menu(
        f"El club acepta. Negocia el contrato de {player.name}.",
        ["Titular, 3 temporadas", "Rotación, 3 temporadas", "Promesa, 4 temporadas", "Cancelar"],
    )
    if terms is None or terms == 3:
        talk.player_contract_status = "sin_acuerdo"
        talk.status = "retirada"
        save()
        return
    role, seasons = (("titular", 3), ("rotacion", 3), ("promesa", 4))[terms]
    success, counter_salary, note = management.negotiate_player_contract(
        talk.negotiation_id, wage, seasons, role, player.overall, career.club.level,
    )
    if not success and counter_salary > 0:
        ctx.ui.speak(note + f" El representante solicita {counter_salary:,} al mes.")
        if not ctx.ui.confirm("¿Aceptar el salario solicitado?"):
            talk.status = "retirada"
            save()
            return
        success, _salary, note = management.negotiate_player_contract(
            talk.negotiation_id, counter_salary, seasons, role, player.overall, career.club.level,
        )
    if not success:
        ctx.ui.speak(note or "El jugador rechazó las condiciones.")
        save()
        return

    try:
        # Brazil's domestic career keeps the 40 official clubs as its competition
        # field. An internationally scouted seller is external to that field, so
        # create only its market-account entry; do not add it to the Brazilian draws.
        from audiofutbol.domain.competitions.career_squad import club_key
        if seller.name not in career.clubs:
            career.market.club_funds.setdefault(club_key(seller.name), 0)
        signed = career.market.transfer(
            user=career.club, seller=seller, buyer=career.club, player=player,
            fee=fee, year=career.year, day=career.day,
        )
        career.market.renew_contract(
            club=career.club, player=signed, year=career.year, seasons=seasons,
            monthly_salary=max(1, talk.player_offered_salary),
        )
        talk.status = "fichado"
        career.refresh_clubs(seller, career.club)
        career.notify(f"Fichaje confirmado: {signed.name} llegó desde {seller.name} por {fee:,}.")
        ctx.ui.speak(f"Fichaje confirmado. {signed.name} se incorpora a {career.club.name}.")
        save()
    except (ValueError, KeyError, TypeError) as exc:
        talk.status = "fallida"
        ctx.ui.speak(f"No se pudo formalizar el fichaje: {exc}")
        save()


def run_career_enhancements(ctx, career: WorldCareer | BrazilianCareer, save) -> None:
    system = career.management
    personnel = DressingRoomPersonnel(system.dressing_room_morale)
    adapter = CareerMarketAdapter(career.market, career.year, system.scouted_free_agents)

    def board() -> None:
        system.ensure_objectives(career.club, career.year)
        rows = system.board_objective_progress(career.club, career.year, adapter)
        lines = [
            f"{row.get('label', row.get('kind', 'Objetivo'))}: {row.get('current', 0)} / {row.get('target', 1)}. "
            f"{'Cumplido' if row.get('done') else 'Pendiente'}"
            for row in rows
        ]
        lines.insert(0, f"Confianza de la directiva: {system.board_trust} de 100.")
        lines.append("Estado: destitución pendiente." if system.dismissal_pending else "Estado: puesto estable.")
        ctx.ui.reader("Directiva y objetivos", lines or ["No hay objetivos registrados."])

    def scouting() -> None:
        countries = sorted(set(COUNTRY_REGIONS) | {
            str(team.country).strip() for team in career.clubs.values() if team.country
        })
        if not countries:
            ctx.ui.speak("No hay países disponibles para el ojeo.")
            return
        country_index = ctx.ui.menu("Elige el país de búsqueda", countries + ["Volver"])
        if country_index is None or country_index >= len(countries):
            return
        focus_index = ctx.ui.menu("Elige el enfoque", list(SCOUT_FOCUSES) + ["Volver"])
        if focus_index is None or focus_index >= len(SCOUT_FOCUSES):
            return
        duration_index = ctx.ui.menu("Duración de la misión", ["30 días", "60 días", "90 días", "Volver"])
        if duration_index is None or duration_index == 3:
            return
        duration = (30, 60, 90)[duration_index]
        budget = min(career.market.balance, max(100_000, career.market.balance // 100))
        if not ctx.ui.confirm(
            f"Asignar {budget:,} al departamento de ojeadores durante {duration} días en {countries[country_index]}?"
        ):
            return
        ok = system.assign_scout(
            adapter, countries[country_index], SCOUT_FOCUSES[focus_index], duration,
            budget, career.elapsed,
            department_bonus=(system.departments.get("Ojeadores", 0) // 100_000)
            + career.staff.level("scouting") * 5,
        )
        ctx.ui.speak("Misión de ojeo iniciada." if ok else "No se pudo iniciar la misión. Revisa el presupuesto.")
        save()

    def reports() -> None:
        if isinstance(career, BrazilianCareer):
            pool = _scouting_pool(ctx, career)
            created = system.complete_scouting(pool, career.club, career.year, career.elapsed, adapter)
            if created:
                career.staff.record_metric("scouting", "reports", len(created))
                career.staff.record_metric("scouting", "missions", len(created) > 0)
                save()
        lines = [
            f"{r.player_name}, {r.position}, media estimada {r.overall_estimate}, edad estimada {r.age_estimate}, "
            f"club {r.club_name}, confianza de identidad {r.confidence} por ciento."
            for r in system.scouting_reports[-50:]
        ]
        ctx.ui.reader("Informes de ojeo", lines or ["Todavía no hay informes. Las misiones completadas aparecerán aquí."])

    def follow_report() -> None:
        report_rows = system.scouting_reports[-50:]
        if not report_rows:
            ctx.ui.speak("Todavía no hay informes para seguir.")
            return
        labels = [
            f"{r.player_name}, {r.club_name}, media estimada {r.overall_estimate}. "
            f"{'En seguimiento' if system.is_scouted_player_followed(r.player_id) else 'No seguido'}"
            for r in report_rows
        ] + ["Volver"]
        choice = ctx.ui.menu("Elige un informe para añadir o quitar del seguimiento", labels)
        if choice is None or choice >= len(report_rows):
            return
        report = report_rows[choice]
        if system.is_scouted_player_followed(report.player_id):
            changed = system.unfollow_scouted_player(report.player_id)
            ctx.ui.speak("Jugador retirado del seguimiento." if changed else "No se pudo actualizar el seguimiento.")
        else:
            changed = system.follow_scouted_player(report.player_id)
            ctx.ui.speak("Jugador añadido al seguimiento." if changed else "No se pudo añadir. Comprueba que el informe siga disponible.")
        if changed:
            save()

    def negotiate_followed() -> None:
        reports_followed = system.followed_scouting_reports()
        if not reports_followed:
            ctx.ui.speak("No tienes futbolistas en seguimiento.")
            return
        labels = [f"{r.player_name}, {r.club_name}, valor estimado {r.value_estimate:,}." for r in reports_followed] + ["Volver"]
        choice = ctx.ui.menu("Elige un futbolista seguido para iniciar una negociación", labels)
        if choice is None or choice >= len(reports_followed):
            return
        report = reports_followed[choice]
        seller = next((team for team in career.clubs.values()
                       if team.team_id == report.club_id or team.name == report.club_name), None)
        if seller is None and isinstance(career, BrazilianCareer):
            seller = next((team for team in _scouting_pool(ctx, career)
                           if team.team_id == report.club_id or team.name == report.club_name), None)
        player = next((p for p in seller.players if (report.player_id and p.player_id == report.player_id)
                       or normalize_text(p.name) == normalize_text(report.player_name)), None) if seller else None
        if seller is None or player is None:
            ctx.ui.speak("El informe no corresponde a un jugador disponible en los clubes de la carrera.")
            return
        if isinstance(career, WorldCareer):
            try:
                talk = career.negotiations.bid(career, seller, player, max(1, report.value_estimate))
            except (ValueError, KeyError) as exc:
                ctx.ui.speak(f"No se pudo iniciar la negociación. {exc}")
                return
            ctx.ui.speak(f"Oferta enviada por {player.name}. La respuesta quedará pendiente en la oficina y el calendario.")
            save()
        else:
            _negotiate_brazilian_player(ctx, career, report, seller, player, save)

    def sponsors() -> None:
        offers = system.generate_sponsor_offers(career.club, career.elapsed)
        if not offers:
            ctx.ui.speak("No hay ofertas comerciales disponibles.")
            return
        labels = [f"{o.partner}, {o.category}, valor anual {o.annual_value:,}, vence día {o.expires_day}."
                  for o in offers] + ["Volver"]
        choice = ctx.ui.menu("Ofertas comerciales. Selecciona una para negociar", labels)
        if choice is None or choice >= len(offers):
            return
        offer = offers[choice]
        action = ctx.ui.menu(
            f"Oferta de {offer.partner}: {offer.annual_value:,} al año.",
            ["Aceptar", "Presentar contraoferta", "Dejar pasar"],
        )
        if action == 0:
            if system.accept_sponsor_offer(offer.offer_id, career.elapsed):
                ctx.ui.speak("Acuerdo comercial aceptado.")
                save()
            else:
                ctx.ui.speak("La oferta ya no está disponible o ya tienes un acuerdo de esa categoría.")
        elif action == 1:
            ceiling = system.sponsor_counteroffer_ceiling(offer.offer_id)
            proposed = int(offer.annual_value * 1.05)
            proposed = min(proposed, ceiling)
            changed, message = system.counter_sponsor_offer(offer.offer_id, proposed, career.elapsed)
            ctx.ui.speak(message)
            if changed:
                save()
                if offer.status == "disponible" and ctx.ui.confirm("¿Firmar el acuerdo con el importe negociado? "):
                    if system.accept_sponsor_offer(offer.offer_id, career.elapsed):
                        ctx.ui.speak("Acuerdo comercial firmado.")
                        save()

    def renew_sponsors() -> None:
        deals = [deal for deal in system.commercial_deals if deal.active and deal.seasons_left <= 1]
        if not deals:
            ctx.ui.speak("No hay contratos comerciales próximos a vencer.")
            return
        choice = ctx.ui.menu("Elige un patrocinio para renovar", [
            f"{deal.partner}, {deal.annual_value:,} al año, {deal.seasons_left} temporada(s) restante(s)."
            for deal in deals
        ] + ["Volver"])
        if choice is None or choice >= len(deals):
            return
        deal = deals[choice]
        proposed = int(deal.annual_value * (1.05 if system.board_trust >= 60 else .95))
        seasons = 2
        ok, message = system.renew_commercial_deal(deal.deal_id, proposed, seasons, career.elapsed)
        ctx.ui.speak(message)
        if ok:
            save()

    def player_sponsors() -> None:
        offers = system.generate_player_sponsor_offers(career.club, career.elapsed)
        if not offers:
            ctx.ui.speak("No hay nuevas ofertas individuales disponibles.")
            return
        choice = ctx.ui.menu("Patrocinios individuales de los futbolistas", [
            f"{o.player_name}: {o.partner}, {o.gross_annual_value:,} al año, duración {o.seasons} temporada(s)."
            for o in offers
        ] + ["Volver"])
        if choice is None or choice >= len(offers):
            return
        ok, message = system.accept_player_sponsor_offer(offers[choice].offer_id, career.elapsed)
        ctx.ui.speak(message)
        if ok:
            save()

    def meeting() -> None:
        ok, message = system.hold_team_meeting(career.club, personnel, adapter, career.elapsed)
        ctx.ui.speak(message)
        if ok:
            save()

    def groups() -> None:
        values = system.relationship_groups(career.club)
        ctx.ui.reader("Grupos de convivencia", [", ".join(group) for group in values] or
                      ["Todavía no se han formado grupos estables en el vestuario."])

    def merchandising() -> None:
        if ctx.ui.confirm("¿Invertir para mejorar el merchandising del club?"):
            if system.improve_merchandising(adapter, career.elapsed):
                ctx.ui.speak("Nivel de merchandising mejorado.")
                save()
            else:
                ctx.ui.speak("No hay presupuesto suficiente o ya alcanzaste el nivel máximo.")

    def broadcast() -> None:
        if ctx.ui.confirm("¿Invertir en mejorar los derechos audiovisuales?"):
            if system.improve_broadcast_tier(adapter, career.elapsed):
                ctx.ui.speak("Nivel audiovisual mejorado.")
                save()
            else:
                ctx.ui.speak("No hay presupuesto suficiente o ya alcanzaste el nivel máximo.")

    actions = [
        ("Directiva y objetivos", board),
        ("Enviar ojeadores externos", scouting),
        ("Consultar informes de ojeo", reports),
        ("Seguir o dejar de seguir futbolistas", follow_report),
        ("Negociar futbolistas en seguimiento", negotiate_followed),
        ("Negociar patrocinadores", sponsors),
        ("Renovar patrocinios", renew_sponsors),
        ("Patrocinios individuales de jugadores", player_sponsors),
        ("Organizar convivencia del vestuario", meeting),
        ("Consultar grupos del vestuario", groups),
        ("Mejorar merchandising", merchandising),
        ("Mejorar producción audiovisual", broadcast),
    ]
    cursor = 0
    while True:
        choice = ctx.ui.menu("Gestión ampliada del club", [label for label, _ in actions] + ["Volver"], initial_index=cursor)
        if choice is None or choice >= len(actions):
            return
        actions[choice][1]()
        cursor = choice
