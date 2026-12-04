"""Persistent manager career assembled from the current competition engines."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, ClassVar

from audiofutbol.domain.competitions.brasileirao import BrasileiraoA, BrasileiraoB
from audiofutbol.domain.competitions.career_academy import CareerAcademy
from audiofutbol.domain.competitions.career_brazil_rules import (
    CAREER_DRAWS, CONTINENTAL_TYPES, LEAGUES, NATIONAL_CUP, League,
    continental_qualifiers, fixture_day, next_divisions, start_continental, start_domestic,
)
from audiofutbol.domain.competitions.career_market import CareerMarket, monthly_wage
from audiofutbol.domain.competitions.career_fitness import WARNING_LOAD, CareerFitness
from audiofutbol.domain.competitions.career_training import CareerTraining, player_training_key
from audiofutbol.domain.competitions.career_staff import CareerStaff
from audiofutbol.domain.competitions.career_manager_profile import ManagerProfile
from audiofutbol.domain.competitions.career_match_log import MatchLog, build_match_log
from audiofutbol.domain.competitions.career_management import (
    CareerManagement, initialize_career_ages, retire_veterans,
)
from audiofutbol.domain.competitions.career_enhancements import (
    CareerMarketAdapter, DressingRoomPersonnel,
)
from audiofutbol.domain.competitions.career_world_league import simulate_fixture
from audiofutbol.domain.competitions.career_squad import club_key, season_copy
from audiofutbol.domain.competitions.career_contracts import player_identity
from audiofutbol.domain.competitions.club_tournaments import ClubTournament
from audiofutbol.domain.models import MatchResult, Player, Team

from audiofutbol.domain.competitions.career_core import (
    FIRST_YEAR, SEASON_DAYS, CareerMessage, ManagerCareer, SeasonRecord,
)

ContinentalField = tuple[dict[str, Any], list[Team]]


@dataclass(frozen=True)
class BrazilianJobOffer:
    division: str
    club: str
    required_points: int


@dataclass
class BrazilianCareer(ManagerCareer):
    """Aggregate: clubs own recruitment; draws own competition-local match data."""

    KEY: ClassVar[str] = "carrera_dt_brasil"
    TITLE: ClassVar[str] = "Carrera de DT en Brasil"
    SCHEMA: ClassVar[int] = 1
    retirement_history: list[dict[str, Any]] = field(default_factory=list)
    staff: CareerStaff = field(default_factory=CareerStaff)
    coach: ManagerProfile = field(default_factory=ManagerProfile)
    training: CareerTraining = field(default_factory=CareerTraining)
    fitness: CareerFitness = field(default_factory=CareerFitness)
    match_logs: list[MatchLog] = field(default_factory=list)
    ai_contract_history: list[dict[str, Any]] = field(default_factory=list)
    management: CareerManagement = field(default_factory=CareerManagement)
    management_by_club: dict[str, dict[str, Any]] = field(default_factory=dict)
    training_by_club: dict[str, dict[str, Any]] = field(default_factory=dict)
    staff_by_club: dict[str, dict[str, Any]] = field(default_factory=dict)
    club_ledgers: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    @property
    def employed(self) -> bool:
        return self.coach.unemployed_since is None

    def _appoint(self) -> None:
        table = self.league.standings()
        names = [team.name for team in table]
        place = names.index(self.managed) + 1 if self.managed in names else len(names)
        self.management.ensure_objectives(self.club, self.year)
        self.coach.appoint(self.year, self.day, self.managed, self.league.TITLE)
        self.notify(
            f"{self.managed} te contrató. La directiva espera terminar entre los "
            f"{self.objective} primeros."
        )

    def job_offers(self) -> list[BrazilianJobOffer]:
        """List Brazilian clubs willing to hire an unemployed manager."""
        if self.employed or self.coach.unemployed_since is None:
            return []
        if self.elapsed - self.coach.unemployed_since < 14:
            return []
        offers: list[BrazilianJobOffer] = []
        for key in (BrasileiraoA.KEY, BrasileiraoB.KEY):
            draw = self.draws[key]
            ranks = {team.name: index + 1 for index, team in enumerate(draw.standings())}
            for team in draw.teams:
                if team.name == self.managed:
                    continue
                pressure = ranks.get(team.name, len(draw.teams)) > len(draw.teams) * .65
                if not self.finished and not pressure:
                    continue
                required = max(0, int((team.strength() - 70) * 24) - 45 * int(pressure))
                if self.coach.points >= required:
                    offers.append(BrazilianJobOffer(key, team.name, required))
        return sorted(offers, key=lambda item: (-item.required_points, item.club.casefold()))

    def _switch_club_account(self, name: str, year: int) -> None:
        """Switch the manager to another Brazilian club without sharing club accounts."""
        old_key, new_key = club_key(self.managed), club_key(name)
        if name not in self.clubs:
            raise ValueError("El club elegido no pertenece a las dos divisiones brasileñas.")
        if old_key == new_key:
            return
        self.management_by_club[old_key] = self.management.to_dict()
        self.training_by_club[old_key] = self.training.to_dict()
        self.staff_by_club[old_key] = self.staff.to_dict()
        self.club_ledgers[old_key] = [asdict(item) for item in self.market.ledger]

        self.market.club_funds[old_key] = self.market.balance
        self.market.balance = max(0, int(self.market.club_funds.pop(new_key, 0)))
        from audiofutbol.domain.competitions.career_market import LedgerEntry
        self.market.ledger = [LedgerEntry(**row) for row in self.club_ledgers.pop(new_key, [])]

        self.managed = name
        self.management = CareerManagement.from_dict(self.management_by_club.pop(new_key, {}))
        self.training = CareerTraining.from_dict(self.training_by_club.pop(new_key, {}))
        self.staff = CareerStaff.from_dict(self.staff_by_club.pop(new_key, {}))
        self.staff.ensure_contracts(year)
        self.training.youth_coach_level = self.staff.level("youth")
        self.training.manager_development_bonus = self.coach.skill_level("development")
        self.market.staff_monthly_wages[new_key] = self.staff.monthly_wage()
        self.division = next(
            key for key in (BrasileiraoA.KEY, BrasileiraoB.KEY)
            if any(team.name == name for team in self.draws[key].teams)
        )
        for draw in self.draws.values():
            replacement = next((team for team in draw.teams if team.name == name), None)
            if replacement is not None:
                draw.user_team = replacement
                draw.user_eliminated = bool(
                    draw.champion is None and draw.step_idx > 0
                    and not any(replacement is team for pair in draw.pairs for team in pair)
                )
        self.market.initialize_contracts(self.club, year)
        self.management.ensure_objectives(self.club, year)
        self.coach.appoint(year, 0, self.managed, self.league.TITLE)
        self.notify(f"{self.managed} te contrató para la temporada {year}.")

    @classmethod
    def start(
        cls, first: list[Team], second: list[Team], managed: str,
    ) -> BrazilianCareer:
        initialize_career_ages([*first, *second], FIRST_YEAR)
        clubs = {club.name: season_copy(club) for club in [*first, *second]}
        if managed not in clubs:
            raise ValueError("El club elegido no participa en la carrera.")
        division = BrasileiraoA.KEY if any(t.name == managed for t in first) else BrasileiraoB.KEY
        draws = start_domestic(first, second, managed)
        career = cls(managed, division, clubs, draws, CareerMarket.start(clubs[managed], list(clubs.values())))
        career.staff.ensure_contracts(career.year)
        career.management.sync_dressing_room(
            career.club, DressingRoomPersonnel(career.management.dressing_room_morale),
        )
        career.market.staff_monthly_wages[club_key(managed)] = career.staff.monthly_wage()
        # Bring Brazil to the same contract and payroll baseline as WorldCareer.
        # Every club receives player contracts and an isolated nine-month reserve.
        for team in career.clubs.values():
            career.market.initialize_contracts(team, career.year)
        career.training.youth_coach_level = career.staff.level("youth")
        career.training.manager_development_bonus = career.coach.skill_level("development")
        career.management.ensure_objectives(career.club, career.year)
        career.notify(f"Empieza tu carrera con {managed}. La ventana de fichajes inicial está abierta.")
        career.notify(f"La directiva espera terminar entre los {career.objective} primeros de la liga.")
        return career

    @property
    def league(self) -> League:
        league = self.draws[self.division]
        assert isinstance(league, (BrasileiraoA, BrasileiraoB))
        return league

    @property
    def objective(self) -> int:
        return 6 if self.division == BrasileiraoB.KEY else (6 if self.club.level >= 78 else 12)

    def round_day(self, tournament: ClubTournament, step: int | None = None) -> int:
        return fixture_day(tournament, step)

    def _advance_day(self, day: int) -> None:
        """Advance daily training and payroll for every Brazilian career club."""
        if not self.day <= day < SEASON_DAYS:
            raise ValueError("La fecha está fuera de la temporada.")
        for value in range(self.day + 1, day + 1):
            self.training.youth_coach_level = self.staff.level("youth")
            self.training.manager_development_bonus = self.coach.skill_level("development")
            super()._advance_day(value)
            adapter = CareerMarketAdapter(self.market, self.year, self.management.scouted_free_agents)
            self.management.advance_day(self.elapsed, adapter)
            # Do not consume completed external missions with only the 40 Brazilian
            # rosters. The accessible reports screen supplies the full official club
            # pool (including other countries) before marking the mission processed.
            improved = self.training.advance(self.club, self.elapsed, self.year)
            if improved:
                names = ", ".join(dict.fromkeys(improved))
                self.staff.record_metric("youth", "training_improvements", len(set(improved)))
                self.staff.record_metric("youth", "growth_points", len(set(improved)))
                # Each Brazilian tournament has its own squad snapshot. Push
                # developed attributes into every still-active competition.
                self.refresh_clubs(self.club)
                self.notify(f"Entrenamiento individual: mejoró {names}. Consulta Entrenamiento.")
            # Salaries are paid from a separate reserve for every club, never
            # silently from the transfer budget.
            for team in self.clubs.values():
                paid, due, arrears = self.market.pay_monthly_payroll(team, self.year, value)
                if due and club_key(team.name) == club_key(self.managed):
                    if arrears:
                        self.notify(
                            f"Nómina de {self.managed}: se pagaron {paid:,} de {due:,} reales. "
                            f"Quedan {arrears:,} reales pendientes en el fondo salarial."
                        )
                    else:
                        self.notify(f"Nómina de {self.managed} pagada: {paid:,} reales.")

    def wait_days(self, days: int, *, stop_on_news: bool = False) -> int:
        """Advance the Brazilian career calendar without skipping a fixture."""
        before = self.day
        agenda = self.agenda()
        limit = min(agenda[0].day if agenda else SEASON_DAYS - 1, self.day + max(0, int(days)))
        while self.day < limit:
            previous = self.inbox[-1:]
            self._advance_day(self.day + 1)
            if stop_on_news and self.inbox[-1:] != previous:
                break
        return self.day - before

    def _simulate_round(self, tournament: ClubTournament, settings) -> None:
        """Simulate every fixture and register managed-club performance exactly once."""
        for index, (team_a, team_b) in enumerate(tournament.pairs):
            if index in tournament.completed:
                continue
            # quick_match expects the exact team instance held by this draw;
            # passing self.club (the canonical roster) bypasses controlled tactics
            # and several player-specific match adjustments.
            controlled = next(
                (team for team in (team_a, team_b) if club_key(team.name) == club_key(self.managed)),
                None,
            )
            fatigue = self.health_for_fixture(team_a, team_b) if controlled is not None else None
            result = simulate_fixture(
                tournament, index, self.year, controlled, fatigue=fatigue,
            )
            if controlled is not None:
                self.record_match(tournament, (team_a, team_b), result, simulated=True)

    def health_for_fixture(self, home: Team, away: Team) -> tuple[dict[str, float], dict[str, float]]:
        bonus = self.coach.skill_level("preparation") + self.staff.level("fitness")
        home_bonus = bonus if home.name == self.managed else 0
        away_bonus = bonus if away.name == self.managed else 0
        return (self.fitness.prepare(home, self.elapsed, home_bonus),
                self.fitness.prepare(away, self.elapsed, away_bonus))

    def lineup_alerts(self, fixture) -> list[str]:
        day = self.elapsed + fixture.day - self.day
        alerts: list[str] = []
        suspended = {p.name for p in fixture.tournament.user_team.players if p.suspended_matches > 0}
        for player in self.club.lineup(ignore_suspensions=True):
            if self.fitness.is_injured(self.club, player, day):
                alerts.append(f"{player.name} está lesionado y no estará disponible.")
            elif player.name in suspended:
                alerts.append(f"{player.name} está sancionado en esta competición.")
            else:
                load = self.fitness.load(
                    self.club, player, day,
                    recovery_bonus=self.coach.skill_level("preparation") + self.staff.level("fitness"),
                )
                if load >= WARNING_LOAD:
                    alerts.append(f"{player.name}: cansancio {round(load)} de 100. Considera darle descanso.")
        return alerts

    def _manager_result(self, fixture, goals_for: int, goals_against: int) -> None:
        """Keep the manager's reputation and confidence alive in BrazilianCareer."""
        if fixture.user_index is None:
            return
        home, away = fixture.tournament.pairs[fixture.user_index]
        local = club_key(home.name) == club_key(self.managed)
        rival = away if local else home
        expectation = max(
            .22, min(
                .78,
                .52 + (self.club.strength() - rival.strength()) * .018
                + (.055 if local else -.055),
            ),
        )
        if self.coach.result(goals_for, goals_against, expectation):
            self.coach.leave(self.year, self.day, self.elapsed, self.managed, self.league.TITLE, "Destitución")
            self.notify(
                f"La directiva de {self.managed} te destituyó. Conservas tu reputación y "
                "puedes buscar otro puesto en las dos divisiones brasileñas."
            )

    def record_match(self, draw: ClubTournament, sides: tuple[Team, Team],
                     result: MatchResult, simulated: bool) -> None:
        """Persist injury, workload, match-bonus and analyst data for the managed club."""
        if result.abandoned:
            return
        side_index = next((index for index, team in enumerate(sides) if team.name == self.managed), None)
        if side_index is None:
            return
        medical_level = self.staff.level("medical")
        physical_level = self.staff.level("fitness")
        notices = self.fitness.post_match(
            self.club, result, side_index, self.elapsed,
            medical_level=medical_level, physical_level=physical_level,
        )
        activity = self.fitness.last_medical_activity.get(self.managed, {})
        self.staff.record_metric("medical", "injuries", activity.get("injuries", 0))
        self.staff.record_metric("medical", "days_saved", activity.get("days_saved", 0))
        self.staff.record_metric("fitness", "minutes", sum(result.minutes[side_index].values()))
        for notice in notices:
            self.notify(notice)
        home, away = sides
        match_key = f"{self.year}:{self.day}:{draw.KEY}:{home.name}:{away.name}"
        scorers = [player.name for team, player, _minute in result.scorers if team.name == self.managed]
        scorer_rows = [
            {"team": team.name, "player": player.name, "minute": minute}
            for team, player, minute in result.scorers
        ]
        self.management.record_match_history(
            match_key, self.year, self.day, f"{draw.TITLE}. {draw.phase_name()}",
            home.name, away.name, result.goals[0], result.goals[1], scorers=scorer_rows,
        )
        goals_for = result.goals[side_index]
        goals_against = result.goals[1 - side_index]
        outcome = 1 if goals_for > goals_against else -1 if goals_for < goals_against else 0
        self.management.record_match_relationships(
            self.club, result.minutes[side_index], outcome, set(scorers),
            leadership_bonus=self.coach.skill_level("leadership"),
        )
        self.management.sync_dressing_room(
            self.club, DressingRoomPersonnel(self.management.dressing_room_morale),
        )
        self.market.award_match_bonuses(
            self.club, self.year, match_key, scorers=scorers, goals_against=goals_against,
            appearances=list(result.minutes[side_index]),
        )
        analyst = self.staff.level("analyst")
        log = build_match_log(
            self.year, self.day, f"{draw.TITLE}. {draw.phase_name()}", sides, result,
            simulated=simulated, analyst_level=analyst,
        )
        if analyst:
            self.staff.record_metric("analyst", "matches", 1)
        self.match_logs = [*self.match_logs[-199:], log]

    def buy(self, seller: Team, player: Player, bid: int, *, accept_counter: bool = False) -> tuple[str, int]:
        status = super().buy(seller, player, bid, accept_counter=accept_counter)
        if status[0] == "accepted":
            self.fitness.move_player(seller, self.club, player.name)
        return status

    def sell(self, player: Player) -> tuple[Team, int]:
        buyer, fee = super().sell(player)
        self.fitness.move_player(self.club, buyer, player.name)
        return buyer, fee

    def scout(self):
        """Run the shared academy scouting flow and evaluate the scouting staff."""
        reports = super().scout()
        self.staff.record_metric("scouting", "reports", len(reports))
        return reports

    def promote(self, prospect) -> Player:
        player = super().promote(prospect)
        self.market.initialize_contracts(self.club, self.year)
        self.staff.record_metric("youth", "promotions", 1)
        self.management.record_youth_promotion()
        return player

    def loan_player_in(self, seller: Team, player: Player, *, seasons: int,
                       wage_share_percent: int, loan_fee: int = 0,
                       option_to_buy_price: int | None = None):
        self._check_window()
        if self.clubs.get(seller.name) is not seller or seller is self.club:
            raise ValueError("El club propietario debe ser otro club de la carrera.")
        loan = self.market.create_loan(
            parent=seller, borrower=self.club, player=player, user_club=self.managed,
            year=self.year, seasons=seasons, wage_share_percent=wage_share_percent,
            loan_fee=loan_fee, option_to_buy_price=option_to_buy_price,
        )
        self.fitness.move_player(seller, self.club, player.name)
        self.refresh_clubs(seller, self.club)
        self.notify(f"{player.name} llegó cedido desde {seller.name} por {seasons} temporada(s).")
        return loan

    def loan_player_out(self, player: Player, borrower: Team, *, seasons: int,
                        wage_share_percent: int, loan_fee: int = 0,
                        option_to_buy_price: int | None = None):
        self._check_window()
        if self.clubs.get(borrower.name) is not borrower or borrower is self.club:
            raise ValueError("El club de destino debe ser otro club de la carrera.")
        loan = self.market.create_loan(
            parent=self.club, borrower=borrower, player=player, user_club=self.managed,
            year=self.year, seasons=seasons, wage_share_percent=wage_share_percent,
            loan_fee=loan_fee, option_to_buy_price=option_to_buy_price,
        )
        self.fitness.move_player(self.club, borrower, player.name)
        self.refresh_clubs(self.club, borrower)
        self.notify(f"{player.name} salió cedido a {borrower.name} por {seasons} temporada(s).")
        return loan

    def exercise_loan_option(self, loan, *, seasons: int = 3, monthly_salary: int | None = None) -> Player:
        self._check_window()
        player = self.market.exercise_loan_option(
            loan=loan, clubs=self.clubs, user_club=self.managed, year=self.year,
            seasons=seasons, monthly_salary=monthly_salary,
        )
        self.refresh_clubs(self.clubs[loan.parent_club], self.club)
        self.notify(f"Ejerciste la opción de compra de {player.name}. Ahora pertenece a {self.managed}.")
        return player

    def return_expired_loan(self, loan) -> Player:
        self._check_window()
        player = self.market.return_expired_loan(
            loan=loan, clubs=self.clubs, user_club=self.managed, year=self.year,
        )
        self.fitness.move_player(self.club, self.clubs[loan.parent_club], player.name)
        self.refresh_clubs(self.club, self.clubs[loan.parent_club])
        self.notify(f"Devolviste a {player.name} al club propietario {loan.parent_club}.")
        return player

    def season_record(self) -> SeasonRecord:
        if not self.finished:
            raise ValueError("Aún quedan competiciones pendientes.")
        first, second = self.draws[BrasileiraoA.KEY], self.draws[BrasileiraoB.KEY]
        cup = self.draws[NATIONAL_CUP]
        a, _ = next_divisions(first, second)
        qualifiers = continental_qualifiers(first, cup)
        return SeasonRecord(
            self.year, self.division, self.league.user_position()[0], self.objective,
            BrasileiraoA.KEY if self.managed in a else BrasileiraoB.KEY,
            next((key for key, names in qualifiers.items() if self.managed in names), None),
            [t.TITLE for t in self.draws.values() if t.champion and t.champion.name == self.managed],
        )

    def new_season(
        self, field: ContinentalField | None = None, offer: BrazilianJobOffer | None = None,
    ) -> SeasonRecord:
        record = self.season_record()
        if offer is not None and offer not in self.job_offers():
            raise ValueError("Ese puesto ya no está disponible para tu entrenador.")
        first, second = self.draws[BrasileiraoA.KEY], self.draws[BrasileiraoB.KEY]
        a, b = next_divisions(first, second)
        next_year = self.year + 1
        # Finish the season's youth and staff evaluation before expiring contracts.
        for message in self.academy.advance(next_year, self.elapsed, self.staff.level("youth")):
            self.notify(message)
        academy_metrics = self.academy.consume_season_metrics()
        self.staff.record_metric("youth", "growth_points", academy_metrics.get("growth_points", 0))
        self.staff.record_metric("youth", "promotions", academy_metrics.get("promotions", 0))
        for review in self.staff.evaluate_season(self.year):
            self.notify(
                f"Evaluación del personal: {review['label']} obtuvo {review['score']}/100 "
                f"({review['rating']}). Consulta Cuerpo técnico."
            )
        champion = bool(record.trophies)
        adapter = CareerMarketAdapter(self.market, self.year, self.management.scouted_free_agents)
        seasonal_wins = sum(
            1 for item in self.management.match_history
            if int(item.get("year", -1)) == self.year
            and ((item.get("home_team") == self.managed
                  and int(item.get("score_home", 0)) > int(item.get("score_away", 0)))
                 or (item.get("away_team") == self.managed
                     and int(item.get("score_away", 0)) > int(item.get("score_home", 0))))
        )
        management_record = self.management.finish_season(
            self.club, self.year, record.place, champion, adapter,
            wins=seasonal_wins, season_days=SEASON_DAYS,
        )
        if self.management.dismissal_pending and self.employed:
            self.coach.leave(self.year, self.day, self.elapsed, self.managed, self.league.TITLE, "Destitución")
        elif self.employed:
            self.coach.complete_season(record.place <= record.objective, champion)
        if self.management.dismissal_pending:
            self.notify(
                "La directiva te ha destituido por el rendimiento de la temporada. "
                "La gestión de la carrera queda registrada en el historial."
            )
        elif management_record.get("objectives_total", 0) and management_record.get("objectives_completed") == management_record.get("objectives_total"):
            self.notify("Has cumplido todos los objetivos de la directiva esta temporada.")
        for message in self.staff.expire_contracts(next_year, self.market, self.club):
            self.notify(message)
        previous_loans = list(self.market.loans)
        for message in self.market.process_expired_loans(self.clubs, next_year, self.managed):
            self.notify(message)
        remaining_loan_ids = {loan.loan_id for loan in self.market.loans}
        for loan in previous_loans:
            if loan.loan_id in remaining_loan_ids:
                continue
            parent = self.clubs.get(loan.parent_club)
            borrower = self.clubs.get(loan.temporary_club)
            if parent is None or borrower is None:
                continue
            returned = next((player for player in parent.players
                             if player_identity(player.player_id, player.name)
                             == player_identity(loan.player_id, loan.player_name)), None)
            if returned is not None:
                self.fitness.move_player(borrower, parent, returned.name)
        initialize_career_ages(list(self.clubs.values()), next_year)
        retirements = retire_veterans(list(self.clubs.values()), next_year, self.market)
        if retirements:
            self.retirement_history.extend(retirements)
            for event in retirements:
                if club_key(str(event["club"])) == club_key(self.managed):
                    player_key = str(event.get("player_id") or event["player"])
                    for values in (self.training.assignments, self.training.potential,
                                   self.training.overall_progress):
                        values.pop(player_key, None)
                    self.fitness.records.get(self.managed, {}).pop(str(event["player"]), None)
                if event["club"] == self.managed:
                    self.notify(
                        f"Retiro de {event['player']}: su sucesor {event['successor_name']} "
                        f"se incorpora con 17 años."
                    )
        if offer is not None:
            # The new manager appointment starts only after this season's old-club
            # objectives, accounts, contracts and history have been closed.
            self._switch_club_account(offer.club, next_year)
        draws = start_domestic([self.clubs[n] for n in a], [self.clubs[n] for n in b], self.managed)
        if key := record.qualified_for:
            if field is None:
                raise ValueError("No se pudieron cargar los participantes de la copa continental.")
            qualifiers = continental_qualifiers(first, self.draws[NATIONAL_CUP])
            draws[key] = start_continental(key, self.clubs, qualifiers[key], self.managed, *field)
        # Commit the rollover only after every new draw has been built successfully.
        self.history.append(record)
        self.year += 1
        self.day = 0
        self.draws = draws
        self.division = (
            BrasileiraoA.KEY if self.managed in a else BrasileiraoB.KEY
        )
        self.notify(f"Temporada {self.year}: jugarás en la {self.league.TITLE}.")
        ai_events = []
        for team_name, team in self.clubs.items():
            before = {player.player_id or player.name for player in team.players}
            released = self.market.release_expired_contracts(team, self.year)
            after = {player.player_id or player.name for player in team.players}
            for message in released:
                if club_key(team_name) == club_key(self.managed):
                    self.notify(message)
                else:
                    ai_events.append({"year": self.year, "club": team_name, "message": message,
                                      "action": "agente libre" if before != after else "renovación automática"})
            # Promotions, regenerations and squad changes receive a new contract
            # only where no current agreement already exists.
            self.market.initialize_contracts(team, self.year)
            self.market.allocate_season_payroll(team, self.year)
        if ai_events:
            self.ai_contract_history.extend(ai_events)
            self.ai_contract_history = self.ai_contract_history[-1000:]
            self.notify(f"Revisión de contratos de clubes de IA: {len(ai_events)} vencimientos o renovaciones procesados.")
        self.staff.ensure_contracts(self.year)
        self.management.start_new_season(self.club, self.year)
        self.market.staff_monthly_wages[club_key(self.managed)] = self.staff.monthly_wage()
        self.training.youth_coach_level = self.staff.level("youth")
        self.training.manager_development_bonus = self.coach.skill_level("development")
        if record.qualified_for:
            self.notify(f"Clasificaste a la {self.draws[record.qualified_for].TITLE}.")
        for message in self.academy.advance(self.year, self.elapsed):
            self.notify(message)
        return record

    def to_dict(self) -> dict[str, Any]:
        return {
            **super().to_dict(),
            "retirement_history": [dict(row) for row in self.retirement_history[-500:]],
            "staff": self.staff.to_dict(), "coach": self.coach.to_dict(),
            "training": self.training.to_dict(), "fitness": self.fitness.to_dict(),
            "match_logs": [asdict(log) for log in self.match_logs[-200:]],
            "ai_contract_history": [dict(row) for row in self.ai_contract_history[-1000:]],
            "management": self.management.to_dict(),
            "management_by_club": self.management_by_club,
            "training_by_club": self.training_by_club,
            "staff_by_club": self.staff_by_club,
            "club_ledgers": self.club_ledgers,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BrazilianCareer:
        if data.get("career_schema") != cls.SCHEMA:
            raise ValueError("Unknown career save schema.")
        clubs = {t.name: t for t in map(Team.from_dict, data["clubs"])}
        draws = {raw["type"]: CAREER_DRAWS[raw["type"]].from_dict(raw) for raw in data["draws"]}
        managed, division, year, day = (data[key] for key in ("managed", "division", "year", "day"))
        if (
            not FIRST_YEAR <= year < 9999 or not 0 <= day < SEASON_DAYS
            or len({club_key(n) for n in clubs}) != 40
            or not {*LEAGUES, NATIONAL_CUP} <= draws.keys()
            or len(draws.keys() & CONTINENTAL_TYPES.keys()) > 1
            or division not in LEAGUES or managed not in clubs or draws[division].user_team.name != managed
        ):
            raise ValueError("Invalid career state.")
        market = CareerMarket.from_dict(data["market"])
        if market.balance < 0 or market.club_funds.keys() != {club_key(n) for n in clubs if n != managed}:
            raise ValueError("Invalid career budget.")
        career = cls(
            managed, division, clubs, draws, market, CareerAcademy.from_dict(data["academy"]), year, day,
            [SeasonRecord(**x) for x in data["history"]], [CareerMessage(**x) for x in data["inbox"]],
            min(len(data["inbox"]), max(0, data["unread"])),
            retirement_history=[dict(row) for row in data.get("retirement_history", [])][-500:],
            staff=CareerStaff.from_dict(data.get("staff", {})),
            coach=ManagerProfile.from_dict(data.get("coach", {})),
            training=CareerTraining.from_dict(data.get("training", {})),
            fitness=CareerFitness.from_dict(data.get("fitness", {})),
            match_logs=[MatchLog(**row) for row in data.get("match_logs", [])][-200:],
            ai_contract_history=[dict(row) for row in data.get("ai_contract_history", [])][-1000:],
            management=CareerManagement.from_dict(data.get("management", {})),
            management_by_club={str(k): dict(v) for k, v in data.get("management_by_club", {}).items()},
            training_by_club={str(k): dict(v) for k, v in data.get("training_by_club", {}).items()},
            staff_by_club={str(k): dict(v) for k, v in data.get("staff_by_club", {}).items()},
            club_ledgers={str(k): [dict(row) for row in v] for k, v in data.get("club_ledgers", {}).items()},
        )
        # Migrate Brazilian career saves created before the WorldCareer systems.
        # Existing contracts, payroll balances, training assignments and staff
        # progress are preserved; only missing player contracts/reserves are added.
        career.staff.ensure_contracts(career.year)
        for message in career.staff.expire_contracts(career.year, career.market, career.club):
            career.notify(message)
        for team in career.clubs.values():
            career.market.initialize_contracts(team, career.year)
        managed_key = club_key(career.managed)
        previous_staff_wage = max(0, int(career.market.staff_monthly_wages.get(managed_key, 0)))
        current_staff_wage = career.staff.monthly_wage()
        career.market.staff_monthly_wages[managed_key] = current_staff_wage
        if current_staff_wage > previous_staff_wage:
            career.market.reserve_additional_payroll(
                career.club, career.year, (current_staff_wage - previous_staff_wage) * 9,
                "Migración de reserva salarial del cuerpo técnico",
            )
        career.training.youth_coach_level = career.staff.level("youth")
        career.training.manager_development_bonus = career.coach.skill_level("development")
        return career
