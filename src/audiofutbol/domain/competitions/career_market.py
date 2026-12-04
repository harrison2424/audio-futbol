"""Negotiation and an auditable budget for the manager career."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from audiofutbol.domain.competitions.career_contracts import LoanAgreement, PlayerContract, player_identity
from audiofutbol.domain.competitions.career_squad import can_release, can_sign, club_key, sign_player
from audiofutbol.domain.models import Player, Team


def starting_budget(team: Team) -> int:
    return round(12_000_000 * max(.35, min(4.0, 1.09 ** (team.level - 72))))


def transfer_value(player: Player, year: int = 2026) -> int:
    rating = max(0, player.overall - 48)
    elite = max(0, player.overall - 78)
    return max(150_000, round((rating ** 2 * 4_000 + elite ** 3 * 18_000) / 10_000) * 10_000)


def monthly_wage(player: Player, seasons: int = 2, year: int = 2026) -> int:
    """Estimated monthly wage for optional management and scouting systems."""
    age_factor = max(.35, 1.0 - .04 * max(0, player.age(year) - 32))
    base = max(3_000, (player.overall - 48) ** 2 * 320)
    star_salary = transfer_value(player) * .03 / 12 if player.overall >= 85 else 0
    return round((base + star_salary) * age_factor + max(0, seasons - 1) * 9_000)


def negotiate(player: Player, bid: int) -> tuple[str, int]:
    asking = transfer_value(player)
    if bid * 100 >= asking * 95:
        return "accepted", bid
    if bid * 100 >= asking * 72:
        return "counter", asking * 94 // 100
    return "rejected", 0


@dataclass(frozen=True)
class LedgerEntry:
    year: int
    day: int
    reason: str
    amount: int
    balance: int


@dataclass
class CareerMarket:
    balance: int
    club_funds: dict[str, int]
    ledger: list[LedgerEntry] = field(default_factory=list)
    free_agents: list[Player] = field(default_factory=list)
    contracts: list[PlayerContract] = field(default_factory=list)
    loans: list[LoanAgreement] = field(default_factory=list)
    released_free_agents: list[Player] = field(default_factory=list)
    payroll_accounts: dict[str, int] = field(default_factory=dict)
    payroll_ledgers: dict[str, list[LedgerEntry]] = field(default_factory=dict)
    payroll_arrears: dict[str, int] = field(default_factory=dict)
    payroll_paid_periods: set[str] = field(default_factory=set)
    processed_bonus_matches: set[str] = field(default_factory=set)
    next_loan_id: int = 1
    staff_monthly_wages: dict[str, int] = field(default_factory=dict)
    # Lazily built indexes keep large world careers (2,000+ clubs) from
    # repeatedly scanning every player's contract for each roster member.
    _contract_index: dict[tuple[str, str], PlayerContract] | None = field(
        default=None, init=False, repr=False, compare=False,
    )
    _contracts_by_club: dict[str, list[PlayerContract]] | None = field(
        default=None, init=False, repr=False, compare=False,
    )
    _contract_index_signature: tuple[int, int] | None = field(
        default=None, init=False, repr=False, compare=False,
    )

    @classmethod
    def start(cls, club: Team, clubs: list[Team]) -> CareerMarket:
        return cls(starting_budget(club), {
            club_key(t.name): starting_budget(t) for t in clubs if t is not club
        })

    def post(self, year: int, day: int, reason: str, amount: int) -> None:
        if self.balance + amount < 0:
            raise ValueError("El presupuesto no alcanza para esta operación.")
        self.balance += amount
        self.ledger.append(LedgerEntry(year, day, reason, amount, self.balance))

    def _ensure_contract_indexes(self) -> None:
        """Build O(1) player/club lookups and detect direct list replacement/appends.

        Some legacy integrations and tests still edit ``contracts`` directly.
        The list identity/length signature detects those common mutations and
        rebuilds once, while internal helpers maintain the indexes incrementally.
        """
        signature = (id(self.contracts), len(self.contracts))
        if signature == self._contract_index_signature:
            return
        by_player: dict[tuple[str, str], PlayerContract] = {}
        by_club: dict[str, list[PlayerContract]] = {}
        for contract in self.contracts:
            club_identity = club_key(contract.club)
            player_identity_key = player_identity(contract.player_id, contract.player_name)
            by_player.setdefault((club_identity, player_identity_key), contract)
            by_club.setdefault(club_identity, []).append(contract)
        self._contract_index = by_player
        self._contracts_by_club = by_club
        self._contract_index_signature = signature

    def _append_contract(self, contract: PlayerContract) -> None:
        if self._contract_index is not None or self._contracts_by_club is not None:
            self._ensure_contract_indexes()
        self.contracts.append(contract)
        if self._contract_index is None or self._contracts_by_club is None:
            self._contract_index_signature = None
            return
        club_identity = club_key(contract.club)
        player_identity_key = player_identity(contract.player_id, contract.player_name)
        self._contract_index.setdefault((club_identity, player_identity_key), contract)
        self._contracts_by_club.setdefault(club_identity, []).append(contract)
        self._contract_index_signature = (id(self.contracts), len(self.contracts))

    def _remove_contract(self, contract: PlayerContract) -> None:
        if self._contract_index is not None or self._contracts_by_club is not None:
            self._ensure_contract_indexes()
        self.contracts.remove(contract)
        if self._contract_index is None or self._contracts_by_club is None:
            self._contract_index_signature = None
            return
        club_identity = club_key(contract.club)
        player_identity_key = player_identity(contract.player_id, contract.player_name)
        club_contracts = self._contracts_by_club.get(club_identity, [])
        try:
            club_contracts.remove(contract)
        except ValueError:
            pass
        if not club_contracts:
            self._contracts_by_club.pop(club_identity, None)
        index_key = (club_identity, player_identity_key)
        if self._contract_index.get(index_key) is contract:
            replacement = next((item for item in club_contracts
                                if player_identity(item.player_id, item.player_name) == player_identity_key), None)
            if replacement is None:
                self._contract_index.pop(index_key, None)
            else:
                self._contract_index[index_key] = replacement
        self._contract_index_signature = (id(self.contracts), len(self.contracts))

    def replace_contracts(self, contracts: list[PlayerContract]) -> None:
        """Replace the contract collection and invalidate its derived indexes."""
        self.contracts = list(contracts)
        self._contract_index = None
        self._contracts_by_club = None
        self._contract_index_signature = None

    def remove_contracts_for_player(self, club: str, player_id: str, player_name: str) -> int:
        """Remove all deals for one player/club without rebuilding the global list."""
        identity = player_identity(player_id, player_name)
        removed = 0
        contract = self.contract_for(club, Player(player_name, "MED", 1, player_id=player_id))
        while contract is not None and player_identity(contract.player_id, contract.player_name) == identity:
            self._remove_contract(contract)
            removed += 1
            contract = self.contract_for(club, Player(player_name, "MED", 1, player_id=player_id))
        return removed

    def contract_for(self, club: str, player: Player) -> PlayerContract | None:
        self._ensure_contract_indexes()
        assert self._contract_index is not None
        return self._contract_index.get((club_key(club), player_identity(player.player_id, player.name)))

    def contracts_for(self, club: str) -> list[PlayerContract]:
        self._ensure_contract_indexes()
        assert self._contracts_by_club is not None
        return sorted(self._contracts_by_club.get(club_key(club), ()),
                      key=lambda item: item.player_name.casefold())

    def ensure_contract(
        self, club: Team, player: Player, year: int, *, seasons: int = 3,
    ) -> PlayerContract:
        """Create a default contract only when the player has no saved contract."""
        if not 2 <= seasons <= 5:
            raise ValueError("Los contratos deben durar entre dos y cinco temporadas.")
        current = self.contract_for(club.name, player)
        if current is not None:
            return current
        contract = PlayerContract(
            club=club.name, player_name=player.name, player_id=player.player_id,
            start_year=year, end_year=year + seasons - 1,
            monthly_wage=monthly_wage(player, seasons=seasons, year=year),
        )
        self._append_contract(contract)
        return contract

    def initialize_contracts(self, club: Team, year: int, *, seasons: int = 3) -> int:
        added = 0
        added_monthly = 0
        for player in club.players:
            if self.contract_for(club.name, player) is None:
                contract = self.ensure_contract(club, player, year, seasons=seasons)
                added += 1
                added_monthly += contract.monthly_wage
        key = club_key(club.name)
        if key not in self.payroll_accounts:
            self.ensure_payroll_reserve(club, year)
        elif added_monthly:
            self.reserve_additional_payroll(club, year, added_monthly * 9,
                                            "Ampliación de plantilla y contratos")
        return added

    def renew_contract(
        self, *, club: Team, player: Player, year: int, seasons: int, monthly_salary: int,
        signing_bonus: int = 0, appearance_bonus: int = 0, goal_bonus: int = 0,
        clean_sheet_bonus: int = 0,
    ) -> PlayerContract:
        if not 2 <= int(seasons) <= 5:
            raise ValueError("La renovación debe durar entre dos y cinco temporadas.")
        amounts = (monthly_salary, signing_bonus, appearance_bonus, goal_bonus, clean_sheet_bonus)
        if any(int(value) < 0 for value in amounts) or monthly_salary <= 0:
            raise ValueError("El salario debe ser positivo y las primas no pueden ser negativas.")
        if not any(item is player for item in club.players):
            raise ValueError("El jugador ya no pertenece a este club.")
        if signing_bonus > self.balance:
            raise ValueError("El presupuesto de fichajes no alcanza para pagar la prima de renovación.")
        previous = self.contract_for(club.name, player)
        self.post(year, 0, f"Prima de renovación de {player.name}", -signing_bonus) if signing_bonus else None
        if previous is not None:
            self._remove_contract(previous)
        contract = PlayerContract(
            club=club.name, player_name=player.name, player_id=player.player_id,
            start_year=year, end_year=year + int(seasons) - 1,
            monthly_wage=int(monthly_salary), signing_bonus=int(signing_bonus),
            appearance_bonus=int(appearance_bonus), goal_bonus=int(goal_bonus),
            clean_sheet_bonus=int(clean_sheet_bonus),
        )
        self._append_contract(contract)
        if previous is None:
            additional_monthly = contract.monthly_wage
        else:
            additional_monthly = max(0, contract.monthly_wage - previous.monthly_wage)
        if additional_monthly:
            self.reserve_additional_payroll(club, year, additional_monthly * 9,
                                            f"Ajuste salarial de {player.name}")
        return contract

    def monthly_payroll_cost(self, club: Team, year: int) -> int:
        """Monthly wage share paid by this club, including players loaned in/out."""
        total = 0
        loans_by_identity = {
            player_identity(loan.player_id, loan.player_name): loan for loan in self.loans
        }
        roster = {player_identity(player.player_id, player.name): player for player in club.players}
        for contract in self.contracts_for(club.name):
            if not contract.active(year):
                continue
            identity = player_identity(contract.player_id, contract.player_name)
            loan = loans_by_identity.get(identity)
            if loan and club_key(loan.parent_club) == club_key(club.name):
                total += contract.monthly_wage * (100 - loan.wage_share_percent) // 100
            elif identity in roster:
                total += contract.monthly_wage
        for loan in self.loans:
            if club_key(loan.temporary_club) != club_key(club.name) or club_key(loan.parent_club) == club_key(club.name):
                continue
            parent_contract = self.contract_for(loan.parent_club, Player(loan.player_name, "MED", 1, player_id=loan.player_id))
            borrowed_player = roster.get(player_identity(loan.player_id, loan.player_name))
            wage = parent_contract.monthly_wage if parent_contract else (
                monthly_wage(borrowed_player, year=year) if borrowed_player else 0
            )
            total += wage * loan.wage_share_percent // 100
        total += max(0, int(self.staff_monthly_wages.get(club_key(club.name), 0)))
        return total

    def ensure_payroll_reserve(self, club: Team, year: int, *, cycles: int = 9) -> int:
        key = club_key(club.name)
        if key in self.payroll_accounts:
            return max(0, int(self.payroll_accounts[key]))
        target = self.monthly_payroll_cost(club, year) * max(1, cycles)
        self.payroll_accounts[key] = target
        self.payroll_ledgers.setdefault(key, []).append(
            LedgerEntry(year, 0, "Asignación de nómina de la directiva", target, target)
        )
        return target

    def reserve_additional_payroll(self, club: Team, year: int, amount: int, reason: str) -> int:
        if amount <= 0:
            return self.payroll_accounts.get(club_key(club.name), 0)
        key = club_key(club.name)
        balance = max(0, self.payroll_accounts.get(key, 0)) + int(amount)
        self.payroll_accounts[key] = balance
        self.payroll_ledgers.setdefault(key, []).append(
            LedgerEntry(year, 0, reason, int(amount), balance)
        )
        return balance

    def allocate_season_payroll(self, club: Team, year: int, *, cycles: int = 9) -> int:
        """Restore the board-funded reserve at a new-season boundary, never on load."""
        key = club_key(club.name)
        target = self.monthly_payroll_cost(club, year) * max(1, cycles)
        current = max(0, self.payroll_accounts.get(key, 0))
        if current < target:
            return self.reserve_additional_payroll(
                club, year, target - current, "Asignación salarial para la nueva temporada",
            )
        return current

    def pay_monthly_payroll(self, club: Team, year: int, day: int) -> tuple[int, int, int]:
        """Pay wages and accumulated bonuses once per 30-day period.

        Returns (paid, due, arrears). Payroll is kept in a separate board-funded
        reserve; it never silently consumes the transfer budget.
        """
        if day <= 0 or day % 30:
            return 0, 0, self.payroll_arrears.get(club_key(club.name), 0)
        key = club_key(club.name)
        period = f"{key}:{year}:{day // 30}"
        if period in self.payroll_paid_periods:
            return 0, 0, self.payroll_arrears.get(key, 0)
        self.payroll_paid_periods.add(period)
        contracts = [item for item in self.contracts_for(club.name) if item.active(year)]
        bonuses = sum(item.bonus_due for item in contracts)
        for item in contracts:
            item.bonus_due = 0
        due = self.monthly_payroll_cost(club, year) + bonuses + self.payroll_arrears.get(key, 0)
        balance = max(0, self.payroll_accounts.get(key, 0))
        paid = min(balance, due)
        remaining = due - paid
        self.payroll_accounts[key] = balance - paid
        self.payroll_arrears[key] = remaining
        self.payroll_ledgers.setdefault(key, []).append(
            LedgerEntry(year, day, "Nómina mensual y primas deportivas", -paid, balance - paid)
        )
        return paid, due, remaining

    def award_match_bonuses(
        self, club: Team, year: int, match_key: str, *, scorers: list[str],
        goals_against: int, appearances: list[str] | None = None,
    ) -> int:
        if not match_key or match_key in self.processed_bonus_matches:
            return 0
        self.processed_bonus_matches.add(match_key)
        paid_due = 0
        appearance_names = appearances if appearances is not None else [
            player.name for player in club.lineup(ignore_suspensions=True)
        ]
        appearance_names = list(dict.fromkeys([*appearance_names, *scorers]))
        for name in appearance_names:
            player = next((item for item in club.players if item.name == name), None)
            contract = self.contract_for(club.name, player) if player else None
            if contract is None or not contract.active(year):
                continue
            contract.appearances += 1
            contract.bonus_due += contract.appearance_bonus
        for name in scorers:
            player = next((item for item in club.players if item.name == name), None)
            contract = self.contract_for(club.name, player) if player else None
            if contract is None or not contract.active(year):
                continue
            contract.goals += 1
            contract.bonus_due += contract.goal_bonus
        if goals_against == 0:
            keeper = next((player for player in club.lineup(ignore_suspensions=True)
                           if player.position == "POR"), None)
            contract = self.contract_for(club.name, keeper) if keeper else None
            if contract and contract.active(year):
                contract.bonus_due += contract.clean_sheet_bonus
        return paid_due

    def create_loan(
        self, *, parent: Team, borrower: Team, player: Player, user_club: str, year: int,
        seasons: int, wage_share_percent: int, loan_fee: int = 0,
        option_to_buy_price: int | None = None,
    ) -> LoanAgreement:
        from audiofutbol.domain.competitions.career_squad import can_release, can_sign, sign_player

        if parent is borrower or not 1 <= int(seasons) <= 2:
            raise ValueError("La cesión debe durar una o dos temporadas entre clubes distintos.")
        if not 0 <= int(wage_share_percent) <= 100 or not 0 <= int(loan_fee) <= 2_000_000_000:
            raise ValueError("Revisa el porcentaje salarial y la prima de cesión.")
        if option_to_buy_price is not None and not 0 < int(option_to_buy_price) <= 2_000_000_000:
            raise ValueError("La opción de compra debe ser un importe positivo.")
        if not can_release(parent, player) or not can_sign(borrower, player.name):
            raise ValueError("La cesión no es viable por profundidad o capacidad de las plantillas.")
        user_is_borrower = club_key(borrower.name) == club_key(user_club)
        user_is_parent = club_key(parent.name) == club_key(user_club)
        if not (user_is_borrower or user_is_parent):
            raise ValueError("La cesión debe involucrar al club que diriges.")
        if user_is_borrower and loan_fee > self.balance:
            raise ValueError("El presupuesto no alcanza para la prima de cesión.")
        signed = sign_player(borrower, player)
        parent.players = [item for item in parent.players if item is not player]
        if user_is_borrower and loan_fee:
            self.post(year, 0, f"Prima de cesión de {player.name}", -loan_fee)
        elif user_is_parent and loan_fee:
            self.post(year, 0, f"Ingreso por cesión de {player.name}", loan_fee)
        loan = LoanAgreement(
            self.next_loan_id, player.name, player.player_id, parent.name, borrower.name,
            year, year + int(seasons) - 1, int(wage_share_percent), int(loan_fee),
            int(option_to_buy_price) if option_to_buy_price else None,
        )
        self.next_loan_id += 1
        self.loans.append(loan)
        if user_is_borrower:
            parent_contract = self.contract_for(parent.name, player)
            wage = parent_contract.monthly_wage if parent_contract else monthly_wage(player, year=year)
            self.reserve_additional_payroll(borrower, year, wage * int(wage_share_percent) // 100 * 9,
                                            f"Reserva de salario de cesión: {player.name}")
        return loan

    def exercise_loan_option(
        self, *, loan: LoanAgreement, clubs: dict[str, Team], user_club: str, year: int,
        seasons: int = 3, monthly_salary: int | None = None,
    ) -> Player:
        if loan not in self.loans or club_key(loan.temporary_club) != club_key(user_club):
            raise ValueError("No tienes una opción de compra sobre esta cesión.")
        if loan.option_to_buy_price is None:
            raise ValueError("Este préstamo no incluye opción de compra.")
        if not 2 <= seasons <= 5:
            raise ValueError("El nuevo contrato debe durar entre dos y cinco temporadas.")
        borrower = clubs[loan.temporary_club]
        player = next((item for item in borrower.players
                       if player_identity(item.player_id, item.name) == player_identity(loan.player_id, loan.player_name)), None)
        if player is None:
            raise ValueError("El jugador cedido ya no está en la plantilla.")
        fee = loan.option_to_buy_price
        if fee > self.balance:
            raise ValueError("El presupuesto no alcanza para ejecutar la opción de compra.")
        salary = int(monthly_salary or monthly_wage(player, seasons=seasons, year=year))
        if salary <= 0:
            raise ValueError("El salario del nuevo contrato debe ser positivo.")
        parent_contract = self.contract_for(loan.parent_club, player)
        former_wage = parent_contract.monthly_wage if parent_contract else monthly_wage(player, year=year)
        self.post(year, 0, f"Opción de compra de {player.name} desde {parent_contract.club if parent_contract else loan.parent_club}", -fee)
        # The original club receives the agreed fee; the managed club pays from
        # its transfer budget through the ledger above.
        parent_key = club_key(loan.parent_club)
        self.club_funds[parent_key] = self.club_funds.get(parent_key, 0) + fee
        self.remove_contracts_for_player(loan.parent_club, loan.player_id, loan.player_name)
        self.loans.remove(loan)
        contract = PlayerContract(
            borrower.name, player.name, player.player_id, year, year + seasons - 1, salary,
        )
        self._append_contract(contract)
        # The reserve already covered the agreed percentage while the player was
        # on loan; allocate only the difference needed for the permanent contract.
        self.reserve_additional_payroll(
            borrower, year, max(0, salary - former_wage * loan.wage_share_percent // 100) * 9,
            f"Conversión de cesión a contrato: {player.name}",
        )
        return player

    def process_expired_loans(self, clubs: dict[str, Team], next_year: int, user_club: str) -> list[str]:
        messages: list[str] = []
        for loan in list(self.loans):
            if loan.end_year >= next_year:
                continue
            parent = clubs.get(loan.parent_club)
            borrower = clubs.get(loan.temporary_club)
            if parent is None or borrower is None:
                continue
            player = next((item for item in borrower.players
                           if player_identity(item.player_id, item.name)
                           == player_identity(loan.player_id, loan.player_name)), None)
            if player is None:
                self.loans.remove(loan)
                continue
            # A computer club can exercise a realistic option automatically. The
            # user's own option is always left for an explicit decision before rollover.
            ai_borrower = club_key(borrower.name) != club_key(user_club)
            identity = player_identity(loan.player_id, loan.player_name)
            if ai_borrower and loan.option_to_buy_price:
                buyer_key = club_key(borrower.name)
                seller_is_user = club_key(parent.name) == club_key(user_club)
                buyer_funds = self.balance if buyer_key == club_key(user_club) else self.club_funds.get(buyer_key, 0)
                fair = transfer_value(player) * 115 // 100
                if loan.option_to_buy_price <= min(fair, buyer_funds):
                    if buyer_key != club_key(user_club):
                        self.club_funds[buyer_key] = max(0, buyer_funds - loan.option_to_buy_price)
                    if seller_is_user:
                        self.post(next_year, 0, f"Venta por opción de compra: {player.name}", loan.option_to_buy_price)
                    else:
                        self.club_funds[club_key(parent.name)] = self.club_funds.get(club_key(parent.name), 0) + loan.option_to_buy_price
                    # The player stays with the AI borrower, so the contract and
                    # its wage obligation must move with them. Removing only the
                    # parent contract would leave the buyer with an unpaid player.
                    self.transfer_ai_contract(parent, borrower, player, next_year)
                    self.loans.remove(loan)
                    messages.append(f"{borrower.name} ejecutó la opción de compra de {player.name}.")
                    continue
            if not ai_borrower and loan.option_to_buy_price:
                # Keep a user-owned option available through the next transfer
                # window. The manager can buy the player or return him explicitly.
                loan.end_year = next_year
                messages.append(
                    f"Terminó el plazo inicial de la cesión de {player.name}; puedes ejercer la opción de compra o devolverlo a {parent.name}."
                )
                continue
            if not can_sign(parent, player.name):
                loan.end_year = next_year
                messages.append(f"La cesión de {player.name} se amplió: {parent.name} no tiene espacio para recibirlo.")
                continue
            borrower.players = [item for item in borrower.players if item is not player]
            sign_player(parent, player)
            self.loans.remove(loan)
            messages.append(f"Terminó la cesión de {player.name}; regresó a {parent.name}.")
        return messages

    def return_expired_loan(self, *, loan: LoanAgreement, clubs: dict[str, Team], user_club: str, year: int) -> Player:
        """Return a user-managed incoming loanee after the agreed term."""
        if loan not in self.loans or club_key(loan.temporary_club) != club_key(user_club):
            raise ValueError("Esta cesión no pertenece al club que diriges.")
        if loan.end_year > year:
            raise ValueError("La cesión todavía no ha llegado a su fecha de finalización.")
        borrower = clubs[loan.temporary_club]
        parent = clubs[loan.parent_club]
        player = next((item for item in borrower.players
                       if player_identity(item.player_id, item.name)
                       == player_identity(loan.player_id, loan.player_name)), None)
        if player is None:
            self.loans.remove(loan)
            raise ValueError("El jugador cedido ya no está en tu plantilla.")
        if not can_sign(parent, player.name):
            raise ValueError(f"{parent.name} no tiene espacio para recibir al jugador. La cesión sigue pendiente.")
        borrower.players = [item for item in borrower.players if item is not player]
        sign_player(parent, player)
        self.loans.remove(loan)
        return player

    def release_expired_contracts(self, club: Team, next_year: int) -> list[str]:
        from audiofutbol.domain.competitions.career_squad import can_release

        messages: list[str] = []
        loaned_out = {player_identity(loan.player_id, loan.player_name) for loan in self.loans
                      if club_key(loan.parent_club) == club_key(club.name)}
        for contract in list(self.contracts_for(club.name)):
            if contract.end_year >= next_year:
                continue
            identity = player_identity(contract.player_id, contract.player_name)
            if identity in loaned_out:
                continue
            player = next((item for item in club.players
                           if player_identity(item.player_id, item.name) == identity), None)
            if player is None:
                self._remove_contract(contract)
                continue
            if can_release(club, player):
                club.players = [item for item in club.players if item is not player]
                if not any(player_identity(item.player_id, item.name) == identity for item in self.released_free_agents):
                    self.released_free_agents.append(player)
                self._remove_contract(contract)
                messages.append(f"{player.name} terminó contrato y quedó como agente libre.")
            else:
                contract.start_year = next_year
                contract.end_year = next_year
                contract.monthly_wage = max(contract.monthly_wage, round(contract.monthly_wage * 1.05))
                messages.append(f"{player.name} renovó automáticamente por una temporada para proteger la plantilla mínima.")
        return messages

    def transfer_ai_contract(
        self, seller: Team, buyer: Team, player: Player, year: int, *, default_seasons: int = 3,
    ) -> PlayerContract:
        """Move an AI player's current contract with them to the buying club.

        The contract term and wage are preserved when still active. If the old
        contract is missing or already expired, the buyer creates a fresh deal.
        This keeps AI payroll attached to the player's actual club after a transfer.
        """
        previous = self.contract_for(seller.name, player)
        if previous is not None:
            self._remove_contract(previous)
        if previous is not None and previous.end_year >= year:
            contract = PlayerContract(
                club=buyer.name,
                player_name=player.name,
                player_id=player.player_id,
                start_year=max(year, previous.start_year),
                end_year=previous.end_year,
                monthly_wage=previous.monthly_wage,
                signing_bonus=previous.signing_bonus,
                appearance_bonus=previous.appearance_bonus,
                goal_bonus=previous.goal_bonus,
                clean_sheet_bonus=previous.clean_sheet_bonus,
                appearances=previous.appearances,
                goals=previous.goals,
                bonus_due=previous.bonus_due,
            )
            self._append_contract(contract)
        else:
            contract = self.ensure_contract(buyer, player, year, seasons=default_seasons)
        self.reserve_additional_payroll(
            buyer, year, contract.monthly_wage * 9,
            f"Reserva salarial por incorporación de {player.name}",
        )
        return contract

    def sign_released_free_agent(
        self, *, club: Team, player: Player, year: int, day: int, seasons: int = 2,
        monthly_salary: int | None = None, signing_bonus: int = 0,
    ) -> Player:
        from audiofutbol.domain.competitions.career_squad import can_sign, sign_player

        identity = player_identity(player.player_id, player.name)
        available = next((item for item in self.released_free_agents
                          if player_identity(item.player_id, item.name) == identity), None)
        if available is None:
            raise ValueError("Este jugador ya no está disponible como agente libre.")
        if not 2 <= seasons <= 5 or not can_sign(club, player.name):
            raise ValueError("Revisa la duración del contrato y el espacio de la plantilla.")
        salary = int(monthly_salary or monthly_wage(player, seasons=seasons, year=year))
        if salary <= 0 or signing_bonus < 0 or signing_bonus > self.balance:
            raise ValueError("El salario o la prima de firma no son válidos para el presupuesto.")
        signed = sign_player(club, available)
        self.released_free_agents = [item for item in self.released_free_agents
                                     if player_identity(item.player_id, item.name) != identity]
        if signing_bonus:
            self.post(year, day, f"Prima de firma de agente libre: {player.name}", -signing_bonus)
        self._append_contract(PlayerContract(
            club.name, signed.name, signed.player_id, year, year + seasons - 1, salary,
            signing_bonus=signing_bonus,
        ))
        self.reserve_additional_payroll(club, year, salary * 9,
                                        f"Reserva salarial de agente libre: {player.name}")
        return signed

    def offer_for_sale(self, player: Player, seller: Team, clubs: list[Team]) -> tuple[Team, int] | None:
        if not can_release(seller, player):
            return None
        price = transfer_value(player) * 85 // 100
        buyers = [
            t for t in clubs if t is not seller and can_sign(t, player.name)
            and self.club_funds[club_key(t.name)] >= price
        ]
        if not buyers:
            return None
        buyer = min(buyers, key=lambda t: (
            sum(p.position == player.position for p in t.players), club_key(t.name),
        ))
        return buyer, price

    def transfer(
        self, *, user: Team, seller: Team, buyer: Team, player: Player,
        fee: int, year: int, day: int,
    ) -> Player:
        buying = buyer is user
        other = seller if buying else buyer
        key = club_key(other.name)
        funds = self.balance if buying else self.club_funds[key]
        if fee <= 0 or fee > funds:
            raise ValueError("El comprador no tiene presupuesto suficiente.")
        if not can_release(seller, player):
            raise ValueError("El club no puede liberar al jugador sin debilitar su plantilla.")
        signed = sign_player(buyer, player)
        seller.players = [p for p in seller.players if p is not player]
        self.club_funds[key] += fee if buying else -fee
        reason = f"Fichaje de {player.name} desde {seller.name}" if buying else f"Venta de {player.name} a {buyer.name}"
        self.post(year, day, reason, -fee if buying else fee)
        if buying:
            self.remove_contracts_for_player(seller.name, player.player_id, player.name)
            contract = self.ensure_contract(buyer, signed, year, seasons=3)
            self.reserve_additional_payroll(buyer, year, contract.monthly_wage * 9,
                                            f"Reserva salarial de fichaje: {player.name}")
        elif seller is user:
            self.transfer_ai_contract(seller, buyer, player, year)
        return signed

    def sign_free_agent(self, *, club: Team, player: Player, year: int, day: int) -> Player:
        """Sign an already-acquired historical legend from the shared free-agent pool.

        The historical points purchase is separate from a club contract: the club
        pays an initial amount equal to two estimated monthly wages. The archive
        item is removed only after the squad addition and ledger posting succeed.
        """
        from audiofutbol.domain.competitions.career_squad import can_sign, sign_player

        identity = player.player_id or player.name.casefold()
        listed = next((item for item in self.free_agents
                       if (item.player_id or item.name.casefold()) == identity), None)
        if listed is None:
            raise ValueError("Esta leyenda no está disponible en el mercado de agentes libres.")
        if not can_sign(club, player.name):
            raise ValueError("La plantilla está llena o ya tiene un jugador con ese nombre.")
        fee = max(1, monthly_wage(player, seasons=2, year=year) * 2)
        if fee > self.balance:
            raise ValueError("El presupuesto del club no alcanza para contratar a esta leyenda.")
        signed = sign_player(club, listed)
        self.post(year, day, f"Incorporación de leyenda libre: {player.name}", -fee)
        contract = self.ensure_contract(club, signed, year, seasons=3)
        self.reserve_additional_payroll(club, year, contract.monthly_wage * 9,
                                        f"Reserva salarial de leyenda: {player.name}")
        self.free_agents = [item for item in self.free_agents
                            if (item.player_id or item.name.casefold()) != identity]
        return signed

    def to_dict(self) -> dict[str, Any]:
        return {
            "balance": self.balance,
            "club_funds": dict(self.club_funds),
            "ledger": [asdict(entry) for entry in self.ledger],
            "free_agents": [player.to_dict() for player in self.free_agents],
            "contracts": [item.to_dict() for item in self.contracts],
            "loans": [item.to_dict() for item in self.loans],
            "released_free_agents": [player.to_dict() for player in self.released_free_agents],
            "payroll_accounts": dict(self.payroll_accounts),
            "payroll_ledgers": {key: [asdict(entry) for entry in entries]
                                for key, entries in self.payroll_ledgers.items()},
            "payroll_arrears": dict(self.payroll_arrears),
            "payroll_paid_periods": sorted(self.payroll_paid_periods),
            "processed_bonus_matches": sorted(self.processed_bonus_matches),
            "next_loan_id": self.next_loan_id,
            "staff_monthly_wages": dict(self.staff_monthly_wages),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CareerMarket:
        return cls(
            balance=int(data["balance"]), club_funds=dict(data["club_funds"]),
            ledger=[LedgerEntry(**x) for x in data.get("ledger", [])],
            free_agents=[Player.from_dict(x) for x in data.get("free_agents", []) if isinstance(x, dict)],
            contracts=[PlayerContract.from_dict(x) for x in data.get("contracts", []) if isinstance(x, dict)],
            loans=[LoanAgreement.from_dict(x) for x in data.get("loans", []) if isinstance(x, dict)],
            released_free_agents=[Player.from_dict(x) for x in data.get("released_free_agents", []) if isinstance(x, dict)],
            payroll_accounts={str(k): max(0, int(v)) for k, v in data.get("payroll_accounts", {}).items()},
            payroll_ledgers={str(k): [LedgerEntry(**entry) for entry in entries]
                             for k, entries in data.get("payroll_ledgers", {}).items()},
            payroll_arrears={str(k): max(0, int(v)) for k, v in data.get("payroll_arrears", {}).items()},
            payroll_paid_periods=set(data.get("payroll_paid_periods", [])),
            processed_bonus_matches=set(data.get("processed_bonus_matches", [])),
            next_loan_id=max(1, int(data.get("next_loan_id", 1))),
            staff_monthly_wages={str(k): max(0, int(v)) for k, v in data.get("staff_monthly_wages", {}).items()},
        )
