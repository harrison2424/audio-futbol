"""A portable world career whose manager, club budgets and divisions survive seasons."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from random import Random
from typing import Any, ClassVar

from audiofutbol.domain.competitions.career_academy import CareerAcademy
from audiofutbol.domain.competitions.career_management import (
    CareerManagement, initialize_career_ages, retire_veterans,
)
from audiofutbol.domain.competitions.career_enhancements import CareerMarketAdapter
from audiofutbol.domain.competitions.career_core import FIRST_YEAR, SEASON_DAYS, CareerMessage, CareerRound, ManagerCareer
from audiofutbol.domain.competitions.career_fitness import WARNING_LOAD, CareerFitness
from audiofutbol.domain.competitions.career_training import CareerTraining
from audiofutbol.domain.competitions.career_staff import CareerStaff
from audiofutbol.domain.competitions.career_academy import SCOUT_COST
from audiofutbol.domain.competitions.career_manager_profile import ManagerProfile
from audiofutbol.domain.competitions.career_market import CareerMarket, LedgerEntry
from audiofutbol.domain.competitions.career_match_log import MatchLog, build_match_log
from audiofutbol.domain.competitions.career_squad import club_key, season_copy
from audiofutbol.domain.competitions.career_transfer_desk import OPEN, TransferDesk
from audiofutbol.domain.competitions.career_world_catalog import ClubSeed, DivisionLink, WorldLeagueSpec
from audiofutbol.domain.competitions.career_world_draws import (
    A, B, C, bracket_order, brazilian_qualifiers, encode_draw, restore_draw, start_draws,
)
from audiofutbol.domain.competitions.career_world_league import WorldLeague, background_table, simulate_fixture
from audiofutbol.domain.competitions.career_world_market import budget_for, open_world_budget, recruit
from audiofutbol.domain.competitions.career_world_season import apply_promotions
from audiofutbol.domain.competitions.club_tournaments import ClubTournament
from audiofutbol.domain.match.conditional_changes import CONDITIONS, MAX_PLANNED_CHANGES, ConditionalChange
from audiofutbol.domain.match.ports import MatchSettings
from audiofutbol.domain.models import MatchResult, Player, Team


class _CareerPersonnel:
    def __init__(self, morale: dict[str, int]):
        self.morale = morale
        self.contracts: dict[str, Any] = {}

    def morale_for(self, name: str) -> int:
        return max(0, min(100, int(self.morale.get(name, 65))))


@dataclass(frozen=True)
class WorldSeasonRecord:
    year: int
    club: str
    league: str
    place: int
    league_points: int
    objective: int
    champion: bool
    manager_employed: bool


@dataclass(frozen=True)
class JobOffer:
    league: str
    club: str
    required_points: int


@dataclass
class WorldCareer(ManagerCareer):
    KEY: ClassVar[str] = "carrera_dt_mundial"
    TITLE: ClassVar[str] = "Carrera mundial de DT"
    SCHEMA: ClassVar[int] = 1

    leagues: dict[str, WorldLeagueSpec] = field(default_factory=dict)
    links: list[DivisionLink] = field(default_factory=list)
    stock: dict[str, ClubSeed] = field(default_factory=dict)
    coach: ManagerProfile = field(default_factory=ManagerProfile)
    touched: set[str] = field(default_factory=set)
    closed_seasons: list[WorldSeasonRecord] = field(default_factory=list)
    world_tables: dict[str, list[tuple[str, int]]] = field(default_factory=dict)
    academies: dict[str, CareerAcademy] = field(default_factory=dict)
    club_ledgers: dict[str, list[LedgerEntry]] = field(default_factory=dict)
    processed_windows: set[str] = field(default_factory=set)
    board_target: int = 1
    fitness: CareerFitness = field(default_factory=CareerFitness)
    negotiations: TransferDesk = field(default_factory=TransferDesk)
    match_logs: list[MatchLog] = field(default_factory=list)
    substitution_plans: dict[str, list[ConditionalChange]] = field(default_factory=dict)
    management: CareerManagement = field(default_factory=CareerManagement)
    management_by_club: dict[str, dict[str, Any]] = field(default_factory=dict)
    training: CareerTraining = field(default_factory=CareerTraining)
    training_by_club: dict[str, dict[str, Any]] = field(default_factory=dict)
    staff: CareerStaff = field(default_factory=CareerStaff)
    staff_by_club: dict[str, dict[str, Any]] = field(default_factory=dict)
    retirement_history: list[dict[str, Any]] = field(default_factory=list)
    ai_contract_history: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def start(
        cls, leagues: dict[str, WorldLeagueSpec], links: list[DivisionLink], stock: dict[str, ClubSeed],
        rosters: dict[str, Team], division: str, managed: str, name: str,
    ) -> WorldCareer:
        clubs = {n: seed.generate() for n, seed in stock.items()} | {n: season_copy(t) for n, t in rosters.items()}
        initialize_career_ages(list(clubs.values()), FIRST_YEAR)
        draws = start_draws(leagues, clubs, division, managed, FIRST_YEAR)
        career = cls(managed, division, clubs, draws, open_world_budget(clubs[managed], clubs, FIRST_YEAR),
                     leagues=dict(leagues), links=list(links), stock=dict(stock),
                     coach=ManagerProfile(name=name or "Dirección técnica"))
        career.staff.ensure_contracts(career.year)
        career.market.staff_monthly_wages[club_key(career.managed)] = career.staff.monthly_wage()
        # Every club starts with player contracts and an isolated payroll
        # reserve, not just the club managed by the user. This lets AI clubs
        # pay wages and process expirations through the same market model.
        for team in career.clubs.values():
            career.market.initialize_contracts(team, career.year)
        career._appoint()
        career.management.ensure_objectives(career.club, career.year)
        return career

    @property
    def league(self) -> ClubTournament:
        return self.draws[self.division]

    @property
    def employed(self) -> bool:
        return self.coach.unemployed_since is None

    @property
    def currency(self) -> str:
        return "euros"

    @property
    def objective(self) -> int:
        return self.board_target

    def _appoint(self) -> None:
        n = len(self.league.teams)
        ranking = sorted(self.leagues[self.division].club_names, key=lambda name: -self.clubs[name].strength())
        self.board_target = min(n, max(1, ranking.index(self.managed) + 2))
        if self.day > 0:
            current, _ = self.league.user_position()
            self.board_target = min(n, max(self.board_target, current - 2))
        self.coach.appoint(self.year, self.day, self.managed, self.league.TITLE)
        self.notify(f"{self.managed} te contrató. La directiva espera terminar entre los {self.objective} primeros.")

    def resign(self, *, dismissed: bool = False) -> None:
        if not self.employed:
            raise ValueError("Actualmente no diriges ningún club.")
        reason = "Destitución" if dismissed else "Dimisión"
        self._close_club_talks()
        self.coach.leave(self.year, self.day, self.elapsed, self.managed, self.league.TITLE, reason)
        self.notify(f"{reason} en {self.managed}. Conservas tu historial y tus puntos de entrenador.")

    def round_day(self, tournament: ClubTournament, step: int | None = None) -> int:
        index = tournament.step_idx if step is None else step
        if tournament.KEY in (A, B) and not isinstance(tournament, WorldLeague):
            return 5 + 7 * index
        if tournament.KEY == C and len(self.draws) > 1:
            return 5 + 14 * index
        if tournament.KEY == "copa_do_brasil":
            return 9 + 28 * index
        if tournament.KEY in ("libertadores", "sudamericana"):
            return 13 + 21 * index
        midpoint = max(1, (tournament.rounds_count - 1) // 2)
        if index <= midpoint:
            return 5 + 136 * index // midpoint
        return 141 + 140 * (index - midpoint) // max(1, tournament.rounds_count - 1 - midpoint)

    def refresh_clubs(self, *clubs: Team) -> None:
        super().refresh_clubs(*clubs)
        self.touched.update(team.name for team in clubs)
        for team in clubs:
            if plans := self.substitution_plans.get(team.name):
                names = {p.name for p in team.players}
                self.substitution_plans[team.name] = [r for r in plans if r.incoming in names and r.outgoing in names]

    @property
    def changes(self) -> list[ConditionalChange]:
        return self.substitution_plans.get(self.managed, [])

    def set_changes(self, entries: list[ConditionalChange]) -> None:
        roster = {p.name: p for p in self.club.players}
        if not self.employed or len(entries) > MAX_PLANNED_CHANGES or any(
            r.outgoing == r.incoming or r.outgoing not in roster or r.incoming not in roster
            or r.condition not in CONDITIONS or not 0 <= r.minute < 90
            or (roster[r.outgoing].position == "POR") != (roster[r.incoming].position == "POR")
            for r in entries
        ):
            raise ValueError("Revisa los jugadores y el límite de tres cambios programados.")
        self.substitution_plans[self.managed] = sorted(entries, key=lambda r: r.minute)

    def _close_club_talks(self) -> None:
        for talk in self.negotiations.for_club(self.managed):
            if talk.state in OPEN:
                self.negotiations.withdraw(self, talk)

    def _advance_day(self, day: int) -> None:
        if not self.day <= day < SEASON_DAYS:
            raise ValueError("La fecha está fuera de la temporada.")
        for value in range(self.day + 1, day + 1):
            # Club staff and the manager's own specialisations feed the existing
            # training and academy systems without replacing their data models.
            self.training.youth_coach_level = self.staff.level("youth")
            self.training.manager_development_bonus = self.coach.skill_level("development")
            super()._advance_day(value)
            improved = self.training.advance(self.club, self.elapsed, self.year)
            if improved:
                names = ", ".join(dict.fromkeys(improved))
                self.notify(f"Entrenamiento individual: mejoró {names}. Consulta sus atributos en Entrenamiento.")
            self.negotiations.tick(self)
            adapter = CareerMarketAdapter(self.market, self.year, self.management.scouted_free_agents)
            self.management.advance_day(self.elapsed, adapter)
            reports = self.management.complete_scouting(
                list(self.clubs.values()), self.club, self.year, self.day, adapter,
            )
            if reports:
                self.staff.record_metric("scouting", "reports", len(reports))
                self.staff.record_metric("scouting", "missions", 1)
                self.notify(f"La red de ojeadores entregó {len(reports)} informe(s). Consulta Gestión ampliada.")
            for team in self.clubs.values():
                paid, due, arrears = self.market.pay_monthly_payroll(team, self.year, value)
                if due and club_key(team.name) == club_key(self.managed):
                    if arrears:
                        self.notify(
                            f"Nómina de {self.managed}: se pagaron {paid:,} de {due:,} euros. "
                            f"Quedan {arrears:,} euros pendientes en el fondo salarial."
                        )
                    else:
                        self.notify(f"Nómina de {self.managed} pagada: {paid:,} euros.")

    def wait_days(self, days: int, *, stop_on_news: bool = False) -> int:
        """Advance clock events, without skipping or completing a fixture."""
        before = self.day
        agenda = self.agenda()
        limit = min(agenda[0].day if agenda else SEASON_DAYS - 1, self.day + max(0, days))
        while self.day < limit:
            previous = self.inbox[-1:]  # List is capped, so a count cannot detect every new message.
            self._advance_day(self.day + 1)
            if stop_on_news and self.inbox[-1:] != previous:
                break
        return self.day - before

    def lineup_alerts(self, fixture: CareerRound) -> list[str]:
        day = self.elapsed + fixture.day - self.day
        alerts = []
        suspended = {p.name for p in fixture.tournament.user_team.players if p.suspended_matches > 0}
        for player in self.club.lineup(ignore_suspensions=True):
            if self.fitness.is_injured(self.club, player, day):
                alerts.append(f"{player.name} está lesionado y no estará disponible.")
            elif player.name in suspended:
                alerts.append(f"{player.name} está sancionado en esta competición.")
            else:
                load = self.fitness.load(
                    self.club, player, day, recovery_bonus=(self.coach.skill_level("preparation")
                                                            + self.staff.level("fitness")),
                )
                if load >= WARNING_LOAD:
                    alerts.append(f"{player.name}: cansancio {round(load)} de 100. Considera darle descanso.")
        return alerts

    def health_for_fixture(self, home: Team, away: Team) -> tuple[dict[str, float], dict[str, float]]:
        bonus = self.coach.skill_level("preparation") + self.staff.level("fitness")
        home_bonus = bonus if home.name == self.managed else 0
        away_bonus = bonus if away.name == self.managed else 0
        return (self.fitness.prepare(home, self.elapsed, home_bonus),
                self.fitness.prepare(away, self.elapsed, away_bonus))

    def record_match(self, draw: ClubTournament, sides: tuple[Team, Team], result: MatchResult, simulated: bool) -> None:
        managed = self.employed and any(team.name == self.managed for team in sides)
        for index, team in enumerate(sides):
            is_managed_team = team.name == self.managed and self.employed
            medical_level = self.staff.level("medical") if is_managed_team else 0
            physical_level = self.staff.level("fitness") if is_managed_team else 0
            notices = self.fitness.post_match(
                team, result, index, self.elapsed, medical_level=medical_level,
                physical_level=physical_level,
            )
            if is_managed_team:
                activity = self.fitness.last_medical_activity.get(team.name, {})
                self.staff.record_metric("medical", "injuries", activity.get("injuries", 0))
                self.staff.record_metric("medical", "days_saved", activity.get("days_saved", 0))
                self.staff.record_metric("fitness", "minutes", sum(result.minutes[index].values()))
                for notice in notices:
                    self.notify(notice)
        if managed:
            analyst_level = self.staff.level("analyst")
            log = build_match_log(self.year, self.day, f"{draw.TITLE}. {draw.phase_name()}",
                                  sides, result, simulated=simulated, analyst_level=analyst_level)
            if analyst_level and not result.abandoned:
                self.staff.record_metric("analyst", "matches", 1)
            self.match_logs = [*self.match_logs[-199:], log]
            home, away = sides
            scorers = [{"team": team.name, "player": player.name, "minute": minute}
                       for team, player, minute in result.scorers]
            self.management.record_match_history(
                f"{self.year}:{self.day}:{draw.KEY}:{home.name}:{away.name}", self.year, self.day,
                f"{draw.TITLE}. {draw.phase_name()}", home.name, away.name,
                result.goals[0], result.goals[1], scorers=scorers,
            )
            if self.managed == home.name:
                outcome = 1 if result.goals[0] > result.goals[1] else -1 if result.goals[0] < result.goals[1] else 0
                minutes = result.minutes[0]
            else:
                outcome = 1 if result.goals[1] > result.goals[0] else -1 if result.goals[1] < result.goals[0] else 0
                minutes = result.minutes[1]
            self.management.record_match_relationships(
                self.club, minutes, outcome,
                {player.name for team, player, _ in result.scorers if team.name == self.managed},
                leadership_bonus=self.coach.skill_level("leadership"),
            )
            self.management.sync_dressing_room(self.club, _CareerPersonnel(self.management.dressing_room_morale))
            goals_against = result.goals[1] if sides[0].name == self.managed else result.goals[0]
            self.market.award_match_bonuses(
                self.club, self.year,
                f"{self.year}:{self.day}:{draw.KEY}:{sides[0].name}:{sides[1].name}",
                scorers=[player.name for team, player, _ in result.scorers if team.name == self.managed],
                goals_against=goals_against,
            )

    def loan_player_in(
        self, seller: Team, player: Player, *, seasons: int, wage_share_percent: int,
        loan_fee: int = 0, option_to_buy_price: int | None = None,
    ):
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

    def loan_player_out(
        self, player: Player, borrower: Team, *, seasons: int, wage_share_percent: int,
        loan_fee: int = 0, option_to_buy_price: int | None = None,
    ):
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
        self.refresh_clubs(self.club, self.clubs[loan.parent_club])
        self.notify(f"Devolviste a {player.name} al club propietario {loan.parent_club}.")
        return player

    def sale_offer(self, player: Player) -> tuple[Team, int] | None:
        spec = self.leagues[self.division]
        names = dict.fromkeys(n for league in self.leagues.values() if league.country == spec.country
                              for n in league.club_names)
        domestic = [self.clubs[name] for name in names]
        return self.market.offer_for_sale(player, self.club, domestic)

    def prepare_round(self, fixture: CareerRound) -> None:
        super().prepare_round(fixture)
        if self.window and (key := f"{self.year}:{self.division}:{self.window}") not in self.processed_windows:
            self.processed_windows.add(key)
            field = [self.clubs[n] for n in self.leagues[self.division].club_names]
            deals = recruit(self.market, field, self.managed, Random(key),
                            eligible=lambda team, p: not self.fitness.is_injured(team, p, self.elapsed))
            for buyer, seller, player, _ in deals:
                moved = next((candidate for candidate in buyer.players if candidate.name == player), None)
                if moved is not None:
                    self.market.transfer_ai_contract(seller, buyer, moved, self.year)
                self.fitness.move_player(seller, buyer, player)
                self.refresh_clubs(buyer, seller)
                self.notify(f"Mercado: {player} pasó de {seller.name} a {buyer.name}.")

    def _simulate_round(self, tournament: ClubTournament, settings: MatchSettings) -> None:
        controlled = tournament.user_team if self.employed and tournament.user_team.name == self.managed else None
        for i in range(len(tournament.pairs)):
            if i not in tournament.completed:
                sides = tournament.pairs[i]
                result = simulate_fixture(tournament, i, self.year, controlled, fatigue=self.health_for_fixture(*sides),
                                          changes=self.changes if any(t is controlled for t in sides) else None)
                self.record_match(tournament, sides, result, simulated=True)

    def _manager_result(self, fixture: CareerRound, goals_for: int, goals_against: int) -> None:
        home, away = fixture.tournament.pairs[fixture.user_index]
        local = home is fixture.tournament.user_team
        rival = away if local else home
        expectation = max(.22, min(.78, .52 + (self.club.strength() - rival.strength()) * .018 + (.055 if local else -.055)))
        if self.coach.result(goals_for, goals_against, expectation):
            self.resign(dismissed=True)

    def season_record(self) -> WorldSeasonRecord:
        if not self.finished:
            raise ValueError("Aún quedan jornadas pendientes.")
        place, row = self.league.user_position()
        return WorldSeasonRecord(self.year, self.managed, self.league.TITLE, place, row["pts"],
                                 self.objective, self.league.champion is self.league.user_team, self.employed)

    def job_offers(self, league_key: str) -> list[JobOffer]:
        if not self.finished and (self.employed or league_key != self.division):
            return []
        if not self.finished and self.elapsed - self.coach.unemployed_since < 14:
            return []
        league = self.leagues[league_key]
        ranks = {n: place for place, (n, _) in enumerate(self.world_tables.get(league_key, []), 1)}
        if league_key == self.division:
            ranks = {team.name: place for place, team in enumerate(self.league.standings(), 1)}
        offers = []
        for name in league.club_names:
            if name == self.managed:
                continue
            table_pressure = ranks.get(name, 0) > len(league.club_names) * .65
            if not self.finished and not table_pressure:
                continue
            required = max(0, int((self.clubs[name].strength() - 70) * 24) - 45 * int(table_pressure))
            if self.coach.points >= required:
                offers.append(JobOffer(league_key, name, required))
        return sorted(offers, key=lambda o: (-o.required_points, o.club))

    def _switch_account(self, name: str) -> None:
        old, new = club_key(self.managed), club_key(name)
        self.management_by_club[old] = self.management.to_dict()
        self.management = CareerManagement.from_dict(self.management_by_club.pop(new, {}))
        self.training_by_club[old] = self.training.to_dict()
        self.training = CareerTraining.from_dict(self.training_by_club.pop(new, {}))
        self.staff_by_club[old] = self.staff.to_dict()
        self.staff = CareerStaff.from_dict(self.staff_by_club.pop(new, {}))
        self.staff.ensure_contracts(self.year)
        for message in self.staff.expire_contracts(self.year, self.market, self.clubs[name]):
            self.notify(message)
        self.market.staff_monthly_wages[new] = self.staff.monthly_wage()
        self.training.youth_coach_level = self.staff.level("youth")
        self.training.manager_development_bonus = self.coach.skill_level("development")
        self.market.club_funds[old] = self.market.balance
        self.market.balance = self.market.club_funds.pop(new)
        self.club_ledgers[old] = self.market.ledger
        self.market.ledger = self.club_ledgers.pop(new, [])
        self.academies[old] = self.academy
        self.academy = self.academies.pop(new, CareerAcademy())
        self.managed = name

    def accept_job(self, offer: JobOffer) -> None:
        if offer not in self.job_offers(offer.league):
            raise ValueError("Esa oferta no está disponible para tu entrenador.")
        if self.finished:
            self.new_season(offer)
            return
        self._switch_account(offer.club)
        self.market.initialize_contracts(self.club, self.year)
        for draw in self.draws.values():
            if team := next((t for t in draw.teams if t.name == self.managed), None):
                draw.user_team = team
                draw.user_eliminated = bool(
                    draw.champion is None and draw.step_type() != "liga" and draw.step_idx
                    and not any(team is t for pair in draw.pairs for t in pair)
                )
        self._appoint()
        self.management.ensure_objectives(self.club, self.year)

    def new_season(self, offer: JobOffer | None = None) -> WorldSeasonRecord:
        record = self.season_record()
        if offer is not None and offer not in self.job_offers(offer.league):
            raise ValueError("Esa oferta ya no está disponible.")
        # Complete academy development at the boundary so the youth coach's review
        # reflects the season that has just finished.
        for message in self.academy.advance(self.year + 1, self.elapsed, self.staff.level("youth")):
            self.notify(message)
        academy_metrics = self.academy.consume_season_metrics()
        self.staff.record_metric("youth", "growth_points", academy_metrics.get("growth_points", 0))
        self.staff.record_metric("youth", "promotions", academy_metrics.get("promotions", 0))
        for review in self.staff.evaluate_season(self.year):
            self.notify(
                f"Evaluación del personal: {review['label']} obtuvo {review['score']}/100 "
                f"({review['rating']}). Consulta las evaluaciones en Cuerpo técnico."
            )
        adapter = CareerMarketAdapter(self.market, self.year, self.management.scouted_free_agents)
        seasonal_wins = sum(1 for item in self.management.match_history
                            if item.get("year") == self.year and
                            ((item.get("home_team") == self.managed and item.get("score_home", 0) > item.get("score_away", 0)) or
                             (item.get("away_team") == self.managed and item.get("score_away", 0) > item.get("score_home", 0))))
        self.management.finish_season(self.club, self.year, record.place, record.champion,
                                      adapter, wins=seasonal_wins, season_days=SEASON_DAYS)
        tables = {
            key: ([(t.name, self.league.table[t.name]["pts"]) for t in self.league.standings()]
                  if key == self.division else background_table(spec, self.clubs, self.year))
            for key, spec in self.leagues.items()
        }
        movements = dict(tables)
        if B in movements:
            movements[B] = bracket_order(tables[B], self.draws.get(B), self.clubs, self.year)
        next_leagues = apply_promotions(self.leagues, self.links, movements)
        name, origin = (offer.club, offer.league) if offer else (self.managed, self.division)
        next_year = self.year + 1
        for message in self.staff.expire_contracts(next_year, self.market, self.club):
            self.notify(message)
        for message in self.market.process_expired_loans(self.clubs, next_year, name):
            self.notify(message)
        initialize_career_ages(list(self.clubs.values()), next_year)
        retirements = retire_veterans(list(self.clubs.values()), next_year, self.market)
        if retirements:
            self.retirement_history.extend(retirements)
            self.touched.update(event["club"] for event in retirements)
            for event in retirements:
                player_name = str(event["player"])
                player_key = str(event.get("player_id") or player_name)
                club_name = str(event["club"])
                # Remove stale individual-training state both from the active club
                # and from cached club accounts, so a later return cannot revive
                # an assignment attached to the retired player's former identity.
                if club_key(club_name) == club_key(self.managed):
                    for values in (self.training.assignments, self.training.potential,
                                   self.training.overall_progress):
                        values.pop(player_key, None)
                cached = self.training_by_club.get(club_key(club_name))
                if isinstance(cached, dict):
                    for field_name in ("assignments", "potential", "overall_progress"):
                        values = cached.get(field_name, {})
                        if isinstance(values, dict):
                            values.pop(player_key, None)
                self.fitness.records.get(club_name, {}).pop(player_name, None)
                if club_name == self.managed:
                    self.notify(
                        f"Retiro de {player_name}: terminó su ciclo con {self.managed}. "
                        f"Su sucesor {event['successor_name']} aparece con 17 años y una identidad nueva."
                    )
        ai_contract_events_this_season = 0
        ai_releases_this_season = 0
        ai_renewals_this_season = 0
        for club_name, team in self.clubs.items():
            before = {player.player_id or player.name for player in team.players}
            messages = self.market.release_expired_contracts(team, next_year)
            after = {player.player_id or player.name for player in team.players}
            if before != after or messages:
                self.touched.add(club_name)
            for message in messages:
                if club_key(club_name) in {club_key(self.managed), club_key(name)}:
                    self.notify(message)
                else:
                    action = "renovación automática" if "renovó automáticamente" in message else "agente libre"
                    self.ai_contract_history.append({
                        "year": next_year, "club": club_name, "action": action, "message": message,
                    })
                    ai_contract_events_this_season += 1
                    if action == "agente libre":
                        ai_releases_this_season += 1
                    else:
                        ai_renewals_this_season += 1
            # Successors, academy promotions and prior roster edits receive a
            # contract only when one is absent; current deals are never reset.
            self.market.initialize_contracts(team, next_year)
        if ai_contract_events_this_season:
            self.notify(
                f"Revisión de contratos de clubes de IA: {ai_contract_events_this_season} movimientos. "
                f"{ai_releases_this_season} jugadores quedaron libres y "
                f"{ai_renewals_this_season} renovaron para proteger plantillas. "
                "Puedes consultar el detalle en Finanzas de clubes de IA."
            )
        legal = {origin} | {x.upper for x in self.links if x.lower == origin} | {
            x.lower for x in self.links if x.upper == origin
        }
        division = next(key for key, spec in next_leagues.items() if key in legal and name in spec.club_names)
        qualifiers = brazilian_qualifiers(tables[A], self.draws.get("copa_do_brasil")) if A in tables else None
        draws = start_draws(next_leagues, self.clubs, division, name, next_year, qualifiers)
        league = draws[division]
        if self.employed:
            minimum_games = max(1, min(4, self.league.rounds_count // 4))
            if min(self.coach.tenure_matches, self.coach.season_matches) >= minimum_games:
                self.coach.complete_season(record.place <= record.objective, record.champion)
            if offer is not None:
                self.coach.leave(self.year, self.day, self.elapsed, self.managed, self.league.TITLE, "Cambio de club")
        if offer is not None:
            self._close_club_talks()
            self._switch_account(name)
        self.year, self.day = self.year + 1, 0
        self.staff.ensure_contracts(self.year)
        for message in self.staff.expire_contracts(self.year, self.market, self.club):
            self.notify(message)
        self.training.youth_coach_level = self.staff.level("youth")
        self.management.start_new_season(self.club, self.year)
        self.market.staff_monthly_wages[club_key(self.managed)] = self.staff.monthly_wage()
        for team in self.clubs.values():
            self.market.initialize_contracts(team, self.year)
            payroll_fund = self.market.allocate_season_payroll(team, self.year)
            if payroll_fund and club_key(team.name) == club_key(self.managed):
                self.notify(
                    f"La directiva actualizó el fondo salarial de {self.managed}: "
                    f"{payroll_fund:,} {self.currency}."
                )
        if self.ai_contract_history:
            self.ai_contract_history = self.ai_contract_history[-1000:]
        self.negotiations.offered_windows.clear()
        self.fitness.records = {team: live for team, records in self.fitness.records.items() if (
            live := {n: c for n, c in records.items() if c.recovery > self.elapsed or self.elapsed - c.day < 14}
        )}
        self.coach.season_matches = 0
        self.closed_seasons.append(record)
        self.world_tables, self.leagues = tables, next_leagues
        self.division, self.draws = division, draws
        self.negotiations.tick(self)
        self.processed_windows.clear()
        if offer is not None:
            self._appoint()
        elif self.employed:
            rank = sorted(league.teams, key=lambda t: -t.strength()).index(league.user_team)
            self.board_target = min(len(league.teams), rank + 3)
        if self.employed:
            grant = budget_for(self.club) // 4
            self.market.post(self.year, self.day, "Presupuesto de la nueva temporada", grant)
            self.notify(f"Temporada {self.year}: {self.league.TITLE}. La directiva abonó un nuevo presupuesto.")
        for key, funds in self.market.club_funds.items():
            self.market.club_funds[key] = funds + max(200_000, funds // 10)
        if offer is None and self.employed and self.management.dismissal_pending:
            self.resign(dismissed=True)
            self.notify("La directiva te destituyó por incumplir sus objetivos deportivos y financieros.")
        return record

    def _club_snapshots(self) -> list[dict[str, Any]]:
        return [t.to_dict() for name, t in self.clubs.items() if name not in self.stock or name in self.touched]

    def to_dict(self) -> dict[str, Any]:
        return {
            **super().to_dict(),
            "draws": [encode_draw(draw) for draw in self.draws.values()],
            "leagues": [spec.to_dict() for spec in self.leagues.values()],
            "links": [asdict(x) for x in self.links], "stock": [asdict(x) for x in self.stock.values()],
            "coach": self.coach.to_dict(), "closed_seasons": [asdict(x) for x in self.closed_seasons],
            "world_tables": {key: [list(row) for row in table] for key, table in self.world_tables.items()},
            "academies": {k: v.to_dict() for k, v in self.academies.items()},
            "club_ledgers": {k: [asdict(x) for x in v] for k, v in self.club_ledgers.items()},
            "processed_windows": sorted(self.processed_windows), "board_target": self.board_target,
            "fitness": self.fitness.to_dict(), "negotiations": self.negotiations.to_dict(),
            "match_logs": [asdict(log) for log in self.match_logs],
            "substitution_plans": {name: [asdict(r) for r in rules] for name, rules in self.substitution_plans.items()},
            "management": self.management.to_dict(),
            "management_by_club": self.management_by_club,
            "training": self.training.to_dict(),
            "training_by_club": self.training_by_club,
            "staff": self.staff.to_dict(),
            "staff_by_club": self.staff_by_club,
            "retirement_history": [dict(row) for row in self.retirement_history[-500:]],
            "ai_contract_history": [dict(row) for row in self.ai_contract_history[-1000:]],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WorldCareer:
        if data.get("career_schema") != cls.SCHEMA:
            raise ValueError("Unknown world career save schema.")
        leagues = {spec.key: spec for spec in map(WorldLeagueSpec.from_dict, data["leagues"])}
        stock = {seed.name: seed for seed in (ClubSeed(**row) for row in data["stock"])}
        edits = {team.name: team for team in map(Team.from_dict, data["clubs"])}
        clubs = {n: seed.generate() for n, seed in stock.items() if n not in edits} | edits
        division, name, year, day = (data[k] for k in ("division", "managed", "year", "day"))
        if not FIRST_YEAR <= year < 9999 or not 0 <= day < SEASON_DAYS or name not in clubs:
            raise ValueError("Invalid world career date or club.")
        if any(not set(spec.club_names) <= clubs.keys() for spec in leagues.values()):
            raise ValueError("Invalid world career participants.")
        draws = {raw["type"]: restore_draw(raw, leagues, year) for raw in data["draws"]}
        if division not in draws or draws[division].user_team.name != name or not 1 <= len(draws) <= 3:
            raise ValueError("Invalid active world career league.")
        market = CareerMarket.from_dict(data["market"])
        if market.balance < 0 or market.club_funds.keys() != {club_key(n) for n in clubs if n != name}:
            raise ValueError("Invalid world career budgets.")
        career = cls(
            name, division, clubs, draws, market, CareerAcademy.from_dict(data["academy"]), year, day,
            inbox=[CareerMessage(**m) for m in data["inbox"]], unread=data["unread"],
            leagues=leagues, links=[DivisionLink(**x) for x in data["links"]], stock=stock,
            coach=ManagerProfile.from_dict(data["coach"]), touched=set(edits),
            closed_seasons=[WorldSeasonRecord(**r) for r in data["closed_seasons"]],
            world_tables={key: [tuple(row) for row in table] for key, table in data["world_tables"].items()},
            academies={k: CareerAcademy.from_dict(v) for k, v in data["academies"].items()},
            club_ledgers={k: [LedgerEntry(**x) for x in v] for k, v in data["club_ledgers"].items()},
            processed_windows=set(data["processed_windows"]), board_target=data["board_target"],
            fitness=CareerFitness.from_dict(data.get("fitness", {})),
            negotiations=TransferDesk.from_dict(data.get("negotiations", {})),
            match_logs=[MatchLog(**row) for row in data.get("match_logs", [])][-200:],
            substitution_plans={name: [ConditionalChange(**r) for r in rules]
                                for name, rules in data.get("substitution_plans", {}).items()},
            management=CareerManagement.from_dict(data.get("management", {})),
            management_by_club={str(key): dict(value) for key, value in data.get("management_by_club", {}).items()},
            training=CareerTraining.from_dict(data.get("training", {})),
            training_by_club={str(key): dict(value) for key, value in data.get("training_by_club", {}).items()},
            staff=CareerStaff.from_dict(data.get("staff", {})),
            staff_by_club={str(key): dict(value) for key, value in data.get("staff_by_club", {}).items()},
            retirement_history=[dict(row) for row in data.get("retirement_history", [])][-500:],
            ai_contract_history=[dict(row) for row in data.get("ai_contract_history", [])][-1000:],
        )
        for team in career.clubs.values():
            career.market.initialize_contracts(team, career.year)
        career.staff.ensure_contracts(career.year)
        for message in career.staff.expire_contracts(career.year, career.market, career.club):
            career.notify(message)
        # Reconcile payroll metadata when opening a legacy save that predates
        # club-staff persistence; this does not charge the transfer budget.
        career.market.staff_monthly_wages[club_key(career.managed)] = career.staff.monthly_wage()
        for key, raw_staff in career.staff_by_club.items():
            career.market.staff_monthly_wages[key] = CareerStaff.from_dict(raw_staff).monthly_wage()
        career.training.youth_coach_level = career.staff.level("youth")
        career.training.manager_development_bonus = career.coach.skill_level("development")
        career.management.ensure_objectives(career.club, career.year)
        return career
