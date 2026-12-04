"""Advanced sporting, commercial, board, scouting and squad management systems.

The module is deliberately data-oriented: every subsystem is serializable and old
career saves migrate to safe defaults when the field is absent.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from hashlib import sha256
from random import Random
from zlib import crc32
from typing import Any

from audiofutbol.domain.competitions.career_market import CareerMarket, monthly_wage, transfer_value
from audiofutbol.domain.competitions.sponsor_catalog import SPONSOR_BRANDS
from audiofutbol.domain.football_regions import COUNTRY_REGIONS
from audiofutbol.domain.models import Player, Team
from audiofutbol.domain.text import normalize_text

DEPARTMENTS = (
    "Fútbol profesional", "Cantera", "Ojeadores", "Cuerpo médico",
    "Comercial", "Instalaciones",
)
SCOUT_FOCUSES = ("Primer equipo", "Juveniles", "Defensa", "Mediocampo", "Ataque", "Porteros")


def initialize_career_ages(teams: list[Team] | tuple[Team, ...], year: int) -> int:
    """Give age-less career players a stable simulated age without inventing DOBs.

    Real birth dates, explicit career ages and existing simulated ages are left intact.
    The stable seed means loading a save or changing clubs never rerolls a player's age.
    """
    initialized = 0
    for team in teams:
        for player in team.players:
            if player.age(year) > 0:
                continue
            identity = player.player_id or f"{player.name}|{player.number}"
            seed = sha256(f"career-age|{team.team_id or team.name}|{identity}".encode("utf-8")).digest()
            player.simulation_age = 18 + int.from_bytes(seed[:4], "big") % 17
            player.simulation_year = int(year)
            if not player.club_id:
                player.club_id = team.team_id or team.name
            initialized += 1
    return initialized


def regenerated_successor(retired: Player, team: Team, year: int) -> Player:
    """Create a 17-year-old PES-style successor with a fresh player identity.

    A legend's original archive ID is retained as the lineage root through every
    later regeneration. The Archive Histórico catalog itself is never overwritten.
    """
    occupied = {player.number for player in team.players if player is not retired and player.number > 0}
    number = retired.number if retired.number > 0 and retired.number not in occupied else next(
        (value for value in range(1, 100) if value not in occupied), 0
    )
    overall = max(55, min(82, retired.overall - 7))
    root_id = retired.regenerated_from if retired.is_regenerated and retired.regenerated_from else (
        retired.player_id or sha256(
            f"legend-root|{team.team_id}|{retired.name}|{retired.position}|{retired.number}".encode("utf-8")
        ).hexdigest()[:24]
    )
    identity_seed = f"regen|{root_id}|{team.team_id}|{year}"
    # Preserve detailed position labels and the player's technical profile while
    # creating a distinct 17-year-old identity with a lower initial overall.
    inherited_attributes = {
        str(key): max(35, min(85, int(value) - 6))
        for key, value in (retired.attributes or {}).items()
    }
    return Player(
        name=retired.name,
        position=retired.position,
        overall=overall,
        number=number,
        nationality=retired.nationality,
        puesto=retired.puesto,
        birth_date="",
        retirement_age=42,
        club_id=team.team_id,
        player_id=sha256(identity_seed.encode("utf-8")).hexdigest()[:24],
        birth_date_source="pending",
        club_verification="simulated",
        is_legend=False,
        is_regenerated=True,
        regenerated_from=root_id,
        simulation_age=17,
        simulation_year=year,
        career_age=17,
        career_age_year=year,
        attributes=inherited_attributes,
    )


def retire_veterans(teams: list[Team] | tuple[Team, ...], year: int, market: CareerMarket) -> list[dict[str, Any]]:
    """Retire players whose age threshold has arrived and add a traceable successor.

    A regular club contract does not prevent retirement at the season boundary;
    the obsolete contract is removed with the player. An active loan defers the
    retirement until the player returns to the owning club. Retired originals are
    never moved to the free-agent pool.
    """
    from audiofutbol.domain.competitions.career_contracts import player_identity
    events: list[dict[str, Any]] = []
    for team in teams:
        for player in list(team.players):
            age = player.age(year)
            threshold = max(35, min(45, int(player.retirement_age or 40)))
            if age <= 0 or age < threshold:
                continue
            identity = player_identity(player.player_id, player.name)
            # A normal playing contract must not block retirement forever. The
            # season boundary ends the player's career and the contract is removed
            # below; only an active loan temporarily defers retirement until the
            # player returns to the owning club.
            if any(
                player_identity(loan.player_id, loan.player_name) == identity
                and loan.end_year >= year
                for loan in market.loans
            ):
                continue
            successor = regenerated_successor(player, team, year)
            team.players = [candidate for candidate in team.players if candidate is not player]
            team.players.append(successor)
            market.remove_contracts_for_player(team.name, player.player_id, player.name)
            market.free_agents = [candidate for candidate in market.free_agents
                                  if player_identity(candidate.player_id, candidate.name) != identity]
            market.released_free_agents = [candidate for candidate in market.released_free_agents
                                           if player_identity(candidate.player_id, candidate.name) != identity]
            events.append({
                "year": int(year), "club": team.name, "player": player.name,
                "player_id": player.player_id or player.name,
                "lineage_id": root_id_for(player), "successor_id": successor.player_id,
                "successor_name": successor.name, "age": age, "overall": player.overall,
            })
    return events


def root_id_for(player: Player) -> str:
    if player.is_regenerated and player.regenerated_from:
        return player.regenerated_from
    if player.player_id:
        return player.player_id
    return sha256(f"legend-root|{player.name}|{player.position}|{player.number}".encode("utf-8")).hexdigest()[:24]


@dataclass
class CommercialDeal:
    deal_id: str
    category: str
    partner: str
    annual_value: int
    seasons_left: int = 1
    win_bonus: int = 0
    title_bonus: int = 0
    active: bool = True
    last_renewal_day: int = -1


@dataclass
class SponsorOffer:
    offer_id: str
    category: str
    partner: str
    annual_value: int
    seasons: int
    win_bonus: int
    title_bonus: int
    expires_day: int
    status: str = "disponible"
    negotiation_attempted: bool = False
    interest_reason: str = ""
    reference_url: str = ""


@dataclass
class PlayerSponsorOffer:
    offer_id: str
    player_id: str
    player_name: str
    partner: str
    category: str
    gross_annual_value: int
    club_share_percent: int
    seasons: int
    goal_bonus: int
    assist_bonus: int
    expires_day: int
    status: str = "disponible"


@dataclass
class PlayerSponsorshipDeal:
    deal_id: str
    player_id: str
    player_name: str
    partner: str
    category: str
    gross_annual_value: int
    club_share_percent: int
    seasons_left: int = 1
    goal_bonus: int = 0
    assist_bonus: int = 0
    active: bool = True


@dataclass
class ScoutAssignment:
    assignment_id: str
    country: str
    focus: str
    duration_days: int
    remaining_days: int
    budget: int
    started_day: int
    completed: bool = False
    age_min: int = 16
    age_max: int = 40
    overall_min: int = 0
    report_quality: int = 50


def _stable_scouting_report_player_id(
    player_id: str | None, club_id: str | None, club_name: str | None, player_name: str,
) -> str:
    """Give legacy roster entries without IDs a deterministic, report-only identity."""
    existing = str(player_id or "").strip()
    if existing:
        return existing
    club_identity = str(club_id or club_name or "club-sin-id").strip()
    player_identity = normalize_text(player_name)
    digest = sha256(f"scouting-report|{club_identity}|{player_identity}".encode("utf-8")).hexdigest()[:24]
    return f"scouted-player-{digest}"


@dataclass
class ScoutingReport:
    player_id: str
    player_name: str
    club_id: str
    club_name: str
    country: str
    position: str
    overall_estimate: int
    potential_min: int
    potential_max: int
    value_estimate: int
    report_day: int
    notes: str = ""
    generated: bool = False
    source_url: str = ""
    real_player: bool = True
    confidence: int = 50
    age_estimate: int = 0
    estimated_monthly_wage: int = 0
    report_quality: int = 50

    def __post_init__(self) -> None:
        # Confidence measures the traceability of identity/club membership data,
        # never a player's football ability or projected potential.
        self.confidence = max(0, min(100, int(self.confidence)))
        self.age_estimate = max(0, min(50, int(self.age_estimate)))
        self.estimated_monthly_wage = max(0, int(self.estimated_monthly_wage))
        self.report_quality = max(0, min(100, int(self.report_quality)))


@dataclass
class TransferNegotiation:
    negotiation_id: str
    player_id: str
    player_name: str
    seller_id: str
    seller_name: str
    asking_fee: int
    offered_fee: int
    upfront: int
    installments: int = 0
    agent: str = "Agente del jugador"
    agent_fee: int = 0
    intermediary: str = ""
    intermediary_fee: int = 0
    sell_on_percent: int = 0
    appearance_bonus: int = 0
    goal_bonus: int = 0
    release_clause: int = 0
    salary_monthly: int = 0
    contract_seasons: int = 3
    rounds: int = 0
    status: str = "abierta"
    counter_fee: int = 0
    player_rounds: int = 0
    player_offered_salary: int = 0
    player_counter_salary: int = 0
    promised_role: str = "rotacion"
    player_contract_status: str = "sin_negociar"
    player_response_note: str = ""


@dataclass
class CareerManagement:
    """Persisted advanced systems for a club career."""

    board_trust: int = 70
    board_objectives: list[dict[str, Any]] = field(default_factory=list)
    departments: dict[str, int] = field(default_factory=lambda: {name: 0 for name in DEPARTMENTS})
    commercial_deals: list[CommercialDeal] = field(default_factory=list)
    merchandising_level: int = 0
    broadcast_tier: int = 1
    last_paid_period: int = 0
    last_day: int = 0
    scout_assignments: list[ScoutAssignment] = field(default_factory=list)
    scouting_reports: list[ScoutingReport] = field(default_factory=list)
    captain: str = ""
    vice_captain: str = ""
    squad_roles: dict[str, str] = field(default_factory=dict)
    dressing_room_conflicts: list[dict[str, Any]] = field(default_factory=list)
    negotiations: list[TransferNegotiation] = field(default_factory=list)
    season_history: list[dict[str, Any]] = field(default_factory=list)
    match_history: list[dict[str, Any]] = field(default_factory=list)
    dismissed: bool = False
    next_negotiation_id: int = 1
    next_deal_id: int = 1
    next_scout_id: int = 1
    youth_promotions: int = 0
    dismissal_pending: bool = False
    relationships: dict[str, int] = field(default_factory=dict)
    sponsor_offers: list[SponsorOffer] = field(default_factory=list)
    next_sponsor_id: int = 1
    sponsor_round: int = 0
    recent_sponsors: list[str] = field(default_factory=list)
    followed_player_ids: list[str] = field(default_factory=list)
    player_sponsor_offers: list[PlayerSponsorOffer] = field(default_factory=list)
    player_sponsorship_deals: list[PlayerSponsorshipDeal] = field(default_factory=list)
    next_player_sponsor_id: int = 1
    player_sponsor_round: int = 0
    last_team_meeting_day: int = -30
    team_meetings_count: int = 0
    scouted_free_agents: list[Player] = field(default_factory=list)
    dressing_room_morale: dict[str, int] = field(default_factory=dict)

    def follow_scouted_player(self, player_id: str) -> bool:
        """Follow a player already present in a saved scouting report."""
        key = str(player_id or "").strip()
        if not key or not any(report.player_id == key for report in self.scouting_reports):
            return False
        if key in self.followed_player_ids or len(self.followed_player_ids) >= 100:
            return False
        self.followed_player_ids.append(key)
        return True

    def unfollow_scouted_player(self, player_id: str) -> bool:
        key = str(player_id or "").strip()
        if key not in self.followed_player_ids:
            return False
        self.followed_player_ids = [item for item in self.followed_player_ids if item != key]
        return True

    def is_scouted_player_followed(self, player_id: str) -> bool:
        return str(player_id or "").strip() in self.followed_player_ids

    def followed_scouting_reports(self) -> list[ScoutingReport]:
        """Return the newest saved report for each followed player."""
        latest: dict[str, ScoutingReport] = {}
        for report in self.scouting_reports:
            if report.player_id in self.followed_player_ids:
                latest[report.player_id] = report
        return [latest[key] for key in self.followed_player_ids if key in latest]

    def record_youth_promotion(self) -> None:
        self.youth_promotions = max(0, self.youth_promotions) + 1

    def ensure_objectives(self, team: Team, year: int) -> None:
        """Create or safely upgrade the board's seasonal objectives in old saves."""
        target = "Clasificar a competición continental" if team.level >= 75 else "Terminar en la mitad superior"
        target_wins = max(6, min(16, 7 + (int(team.level) - 50) // 5))
        target_goals = max(24, min(72, 30 + (int(team.level) - 55) // 2))
        target_clean_sheets = max(4, min(12, 5 + (int(team.level) - 60) // 8))
        if not self.board_objectives:
            self.board_objectives = [
                {"season": year, "kind": "league", "label": target, "target_rank": 6 if team.level >= 75 else 10, "done": False},
                {"season": year, "kind": "finance", "label": "Mantener el saldo del club no negativo", "done": False},
                {"season": year, "kind": "youth", "label": "Promover al menos un juvenil", "done": False},
                {"season": year, "kind": "wins", "label": f"Ganar al menos {target_wins} partidos de liga", "target_wins": target_wins, "done": False},
            ]
        # Old saves from earlier builds may contain only the original four goals.
        existing = {str(item.get("kind", "")) for item in self.board_objectives}
        if "goals" not in existing:
            self.board_objectives.append({
                "season": year, "kind": "goals",
                "label": f"Marcar al menos {target_goals} goles",
                "target_goals": target_goals, "done": False,
            })
        if "clean_sheets" not in existing:
            self.board_objectives.append({
                "season": year, "kind": "clean_sheets",
                "label": f"Conseguir {target_clean_sheets} porterías a cero",
                "target_clean_sheets": target_clean_sheets, "done": False,
            })

    def allocate_department(self, market: CareerMarket, department: str, amount: int, day: int) -> bool:
        if department not in DEPARTMENTS or amount <= 0 or amount > market.balance:
            return False
        market.post(-amount, "Presupuesto: asignación departamental",
                    f"Asignación de {amount} al departamento {department}.", day)
        self.departments[department] = self.departments.get(department, 0) + amount
        return True

    def spend_department(self, market: CareerMarket, department: str, amount: int,
                         description: str, day: int) -> bool:
        available = self.departments.get(department, 0)
        if amount <= 0 or amount > available:
            return False
        self.departments[department] = available - amount
        market.post(0, f"Presupuesto: {department}",
                    f"Uso de presupuesto ya asignado: {description} ({amount}).", day)
        return True

    def return_department_budget(self, market: CareerMarket, department: str,
                                 amount: int, day: int) -> bool:
        """Return unused departmental allocation to the club's available cash."""
        available = self.departments.get(department, 0)
        amount = int(amount)
        if department not in DEPARTMENTS or amount <= 0 or amount > available:
            return False
        self.departments[department] = available - amount
        market.post(amount, "Presupuesto: devolución departamental",
                    f"Devolución de {amount} del departamento {department} al saldo general.", day)
        return True

    def sign_commercial_deal(self, category: str, partner: str, annual_value: int,
                             seasons: int = 1, win_bonus: int = 0, title_bonus: int = 0) -> bool:
        if category not in ("Patrocinador principal", "Patrocinador técnico", "Derechos audiovisuales"):
            return False
        if not partner.strip() or annual_value <= 0 or seasons not in (1, 2, 3, 4, 5):
            return False
        deal_id = f"deal-{self.next_deal_id}"
        self.next_deal_id += 1
        self.commercial_deals.append(CommercialDeal(
            deal_id, category, partner.strip(), int(annual_value), seasons,
            max(0, int(win_bonus)), max(0, int(title_bonus)), True,
        ))
        return True

    def generate_sponsor_offers(self, team: Team, day: int, count: int = 3) -> list[SponsorOffer]:
        """Generate a rotating subset of brands with region- and level-based interest.

        Brands are real-world football partners, but all career offers and financial
        terms are fictional game simulations, not actual approaches by those companies.
        """
        self.sponsor_offers = [offer for offer in self.sponsor_offers
                               if offer.status == "disponible" and offer.expires_day >= day]
        if self.sponsor_offers:
            return list(self.sponsor_offers)

        rng = Random(f"sponsors:{team.team_id}:{day}:{self.next_sponsor_id}:{self.sponsor_round}")
        active_categories = {
            deal.category for deal in self.commercial_deals
            if deal.active and deal.seasons_left > 0
        }
        region = COUNTRY_REGIONS.get(team.country, "")
        prestige = max(35, min(100, int(team.level) + self.board_trust // 10))
        recent = {name.casefold() for name in self.recent_sponsors[-10:]}
        candidates: list[tuple[dict[str, object], float, str]] = []
        for brand in SPONSOR_BRANDS:
            category = str(brand["category"])
            name = str(brand["name"])
            if category in active_categories or name.casefold() in recent:
                continue
            if prestige < int(brand["min_level"]):
                continue
            regions = tuple(str(value) for value in brand["regions"])
            regional_fit = "global" in regions or (region and region in regions)
            if regions and not regional_fit:
                continue
            # Many brands decline to enter this market round. High reputation and
            # regional fit improve the chance, but do not make every brand interested.
            chance = 0.20 + (0.14 if regional_fit and region else 0.08)
            chance += max(0, self.board_trust - 50) / 500
            chance += max(0, prestige - int(brand["min_level"])) / 500
            chance = min(0.72, chance)
            reason = (
                f"La marca busca ampliar su presencia en {region}."
                if regional_fit and region else
                "La marca considera que el alcance y la reputación deportiva del club encajan con su campaña."
            )
            candidates.append((brand, chance, reason))

        if not candidates:
            self.sponsor_round += 1
            return []

        interested = [item for item in candidates if rng.random() <= item[1]]
        if not interested:
            # Keep the market useful while preserving selective interest: one
            # best-fit brand may make an exploratory approach, never the whole pool.
            interested = [max(candidates, key=lambda item: item[1])]
        rng.shuffle(interested)
        maximum = max(1, min(3, int(count)))
        limit = rng.randint(1, maximum)
        selected: list[tuple[dict[str, object], float, str]] = []
        categories_seen: set[str] = set()
        for row in interested:
            category = str(row[0]["category"])
            if category in categories_seen:
                continue
            selected.append(row)
            categories_seen.add(category)
            if len(selected) >= limit:
                break

        generated: list[SponsorOffer] = []
        for brand, _chance, reason in selected:
            category = str(brand["category"])
            factor = float(brand["factor"])
            if category == "Patrocinador técnico":
                base_factor = 0.62
            elif category == "Derechos audiovisuales":
                base_factor = 0.48
            else:
                base_factor = 1.0
            annual = int((150_000 + prestige * prestige * 4_100) * base_factor * factor * rng.uniform(.78, 1.16))
            seasons = rng.choice((1, 2, 3))
            offer = SponsorOffer(
                f"sponsor-{self.next_sponsor_id}", category, str(brand["name"]), annual,
                seasons, max(0, annual // rng.randint(30, 45)),
                max(0, annual // rng.randint(9, 16)), day + rng.randint(18, 36),
                interest_reason=reason, reference_url=str(brand["reference"]),
            )
            self.next_sponsor_id += 1
            generated.append(offer)
            self.recent_sponsors.append(offer.partner)
        self.recent_sponsors = self.recent_sponsors[-20:]
        self.sponsor_round += 1
        self.sponsor_offers.extend(generated)
        return generated

    def renew_commercial_deal(
        self, deal_id: str, proposed_annual_value: int, seasons: int, day: int,
    ) -> tuple[bool, str]:
        """Renew a deal nearing expiry once per season, within a trust-based range."""
        deal = next((item for item in self.commercial_deals if item.deal_id == deal_id), None)
        if deal is None or not deal.active or deal.seasons_left > 1:
            return False, "Solo se pueden renovar contratos activos que estén en su última temporada."
        if deal.last_renewal_day >= 0 and day - deal.last_renewal_day < 300:
            return False, "Este contrato ya se renovó durante la temporada actual."
        if seasons not in (1, 2, 3):
            return False, "La duración debe ser de una, dos o tres temporadas."
        try:
            value = int(proposed_annual_value)
        except (TypeError, ValueError, OverflowError):
            return False, "El importe de renovación no es válido."
        trust = max(0, min(100, int(self.board_trust)))
        minimum = int(deal.annual_value * 0.85)
        maximum = int(deal.annual_value * (1.0 + min(0.15, 0.04 + trust / 900)))
        if not minimum <= value <= maximum:
            return False, f"La empresa acepta entre {minimum} y {maximum} al año según la confianza actual de la directiva."
        previous = deal.annual_value
        deal.annual_value = value
        deal.seasons_left = seasons
        deal.last_renewal_day = int(day)
        return True, (
            f"Contrato renovado con {deal.partner}. El ingreso anual pasa de {previous} a {value}. "
            f"Duración nueva: {seasons} temporada(s). Se mantienen las primas por victoria y título."
        )

    def sponsor_counteroffer_ceiling(self, offer_id: str) -> int:
        """Return the highest annual amount an available sponsor would consider."""
        offer = next((item for item in self.sponsor_offers if item.offer_id == offer_id), None)
        if offer is None:
            return 0
        trust = max(0, min(100, int(self.board_trust)))
        flexibility = min(0.12, max(0.0, (trust - 50) / 50 * 0.12))
        return int(round(offer.annual_value * (1.0 + flexibility)))

    def counter_sponsor_offer(
        self, offer_id: str, proposed_annual_value: int, day: int,
    ) -> tuple[bool, str]:
        """Process one counteroffer; the Boolean reports whether the offer state changed.

        Sponsor flexibility is tied to board trust: at 50/100 there is no room
        above the initial guarantee; at 100/100 the sponsor may accept up to 12%.
        A refused counteroffer expires that offer, preventing endless retries.
        """
        offer = next((item for item in self.sponsor_offers if item.offer_id == offer_id), None)
        if offer is None or offer.status != "disponible":
            return False, "La oferta ya no está disponible para negociar."
        if day > offer.expires_day:
            offer.status = "caducada"
            return True, "La oferta venció y ya no puede negociarse."
        if offer.negotiation_attempted:
            return False, "Ya utilizaste la contraoferta de este patrocinador."
        if any(deal.active and deal.seasons_left > 0 and deal.category == offer.category
               for deal in self.commercial_deals):
            return False, "Ya tienes un contrato activo en esa categoría."
        try:
            proposed = int(proposed_annual_value)
        except (TypeError, ValueError, OverflowError):
            return False, "El importe de la contraoferta no es válido."
        if proposed <= 0:
            return False, "El importe de la contraoferta debe ser positivo."

        ceiling = self.sponsor_counteroffer_ceiling(offer_id)
        offer.negotiation_attempted = True
        if proposed <= ceiling:
            original = offer.annual_value
            offer.annual_value = proposed
            return True, (
                f"{offer.partner} acepta la contraoferta. El ingreso anual pasa de "
                f"{original} a {proposed}. Las primas por victoria y título se mantienen. "
                "Ahora puedes firmar o dejar pasar el acuerdo."
            )
        offer.status = "rechazada"
        return True, (
            f"{offer.partner} rechaza la contraoferta de {proposed}. "
            "La oferta queda cerrada y no admite otro intento."
        )

    def accept_sponsor_offer(self, offer_id: str, day: int) -> bool:
        offer = next((item for item in self.sponsor_offers if item.offer_id == offer_id), None)
        if offer is None or offer.status != "disponible" or day > offer.expires_day:
            return False
        if any(deal.active and deal.seasons_left > 0 and deal.category == offer.category
               for deal in self.commercial_deals):
            return False
        if not self.sign_commercial_deal(offer.category, offer.partner, offer.annual_value,
                                         offer.seasons, offer.win_bonus, offer.title_bonus):
            return False
        offer.status = "aceptada"
        for other in self.sponsor_offers:
            if other.offer_id != offer_id and other.status == "disponible":
                other.status = "descartada"
        return True

    def generate_player_sponsor_offers(self, team: Team, day: int, max_per_player: int = 3) -> list[PlayerSponsorOffer]:
        """Generate fictional individual endorsement offers for marketable squad players."""
        self.player_sponsor_offers = [
            offer for offer in self.player_sponsor_offers
            if offer.status == "disponible" and offer.expires_day >= day
        ]
        if self.player_sponsor_offers:
            return list(self.player_sponsor_offers)

        brands = (
            ("Adidas", "Equipamiento deportivo", 1.18),
            ("Nike", "Equipamiento deportivo", 1.22),
            ("Puma", "Equipamiento deportivo", 1.05),
            ("New Balance", "Equipamiento deportivo", 0.94),
            ("Under Armour", "Equipamiento deportivo", 0.91),
            ("Gatorade", "Hidratación y rendimiento", 0.88),
            ("Coca-Cola", "Imagen y publicidad", 1.02),
            ("EA SPORTS", "Imagen y videojuegos", 0.92),
        )
        active_counts: dict[str, int] = {}
        active_partners: dict[str, set[str]] = {}
        active_categories: dict[str, set[str]] = {}
        for deal in self.player_sponsorship_deals:
            if deal.active and deal.seasons_left > 0:
                active_counts[deal.player_id] = active_counts.get(deal.player_id, 0) + 1
                active_partners.setdefault(deal.player_id, set()).add(deal.partner.casefold())
                active_categories.setdefault(deal.player_id, set()).add(deal.category.casefold())

        def identity(player: Player) -> str:
            return str(player.player_id or normalize_text(player.name))

        eligible = [player for player in team.players
                    if int(player.overall) >= 72 and active_counts.get(identity(player), 0) < 3]
        eligible.sort(key=lambda player: (
            int(player.overall) + min(8, max(0, int(player.goals)) // 2)
            + min(5, max(0, int(player.assists)) // 2), player.name.casefold()
        ), reverse=True)
        eligible = eligible[:5]
        rng = Random(f"player-sponsorship:{team.team_id}:{day}:{self.next_player_sponsor_id}:{self.player_sponsor_round}")
        generated: list[PlayerSponsorOffer] = []
        for player in eligible:
            player_id = identity(player)
            excluded = active_partners.get(player_id, set())
            used_categories = active_categories.get(player_id, set())
            candidates = [brand for brand in brands
                          if brand[0].casefold() not in excluded
                          and brand[1].casefold() not in used_categories]
            rng.shuffle(candidates)
            # Never offer two competing brands from the same commercial category.
            unique_categories: set[str] = set()
            distinct_candidates = []
            for brand in candidates:
                if brand[1].casefold() in unique_categories:
                    continue
                unique_categories.add(brand[1].casefold())
                distinct_candidates.append(brand)
            capacity = max(0, min(3, int(max_per_player)) - active_counts.get(player_id, 0))
            count = min(capacity, len(distinct_candidates))
            for partner, category, factor in distinct_candidates[:count]:
                overall = max(50, min(99, int(player.overall)))
                gross = int((40_000 + max(0, overall - 60) ** 2 * 900) * factor * rng.uniform(.88, 1.12))
                club_share = max(8, min(18, 8 + (overall - 70) // 2))
                club_annual = gross * club_share // 100
                seasons = rng.choice((1, 2, 3))
                offer = PlayerSponsorOffer(
                    offer_id=f"player-sponsor-{self.next_player_sponsor_id}",
                    player_id=player_id, player_name=player.name, partner=partner,
                    category=category, gross_annual_value=gross,
                    club_share_percent=club_share, seasons=seasons,
                    goal_bonus=max(500, club_annual // 70),
                    assist_bonus=max(300, club_annual // 100),
                    expires_day=int(day) + rng.randint(18, 35),
                )
                self.next_player_sponsor_id += 1
                generated.append(offer)
        self.player_sponsor_offers.extend(generated)
        self.player_sponsor_round += 1
        return generated

    def accept_player_sponsor_offer(self, offer_id: str, day: int) -> tuple[bool, str]:
        """Accept an endorsement; a player can hold at most three active deals."""
        offer = next((item for item in self.player_sponsor_offers if item.offer_id == offer_id), None)
        if offer is None or offer.status != "disponible" or int(day) > offer.expires_day:
            return False, "La oferta individual ya no está disponible o ha vencido."
        active = [deal for deal in self.player_sponsorship_deals
                  if deal.player_id == offer.player_id and deal.active and deal.seasons_left > 0]
        if len(active) >= 3:
            return False, f"{offer.player_name} ya tiene el máximo de tres patrocinios individuales."
        if any(deal.partner.casefold() == offer.partner.casefold() for deal in active):
            return False, f"{offer.player_name} ya tiene un acuerdo con {offer.partner}."
        self.player_sponsorship_deals.append(PlayerSponsorshipDeal(
            deal_id=f"player-deal-{self.next_player_sponsor_id}",
            player_id=offer.player_id, player_name=offer.player_name,
            partner=offer.partner, category=offer.category,
            gross_annual_value=offer.gross_annual_value,
            club_share_percent=offer.club_share_percent,
            seasons_left=offer.seasons, goal_bonus=offer.goal_bonus,
            assist_bonus=offer.assist_bonus, active=True,
        ))
        self.next_player_sponsor_id += 1
        offer.status = "aceptada"
        return True, (
            f"Acuerdo firmado para {offer.player_name} con {offer.partner}. "
            f"El contrato dura {offer.seasons} temporada(s). El club recibirá el "
            f"{offer.club_share_percent} por ciento de los derechos de imagen acordados, "
            "repartido en doce pagos mensuales, además de primas por goles y asistencias."
        )

    def player_sponsorship_monthly_income(self, market: CareerMarket, day: int) -> int:
        total = 0
        for deal in self.player_sponsorship_deals:
            if not deal.active or deal.seasons_left <= 0:
                continue
            monthly = max(0, (deal.gross_annual_value * deal.club_share_percent // 100) // 12)
            if monthly:
                total += monthly
                market.post(
                    monthly, "Ingresos: patrocinios de futbolistas",
                    f"Participación del club en el acuerdo de imagen de {deal.player_name} con {deal.partner} ({deal.deal_id}).",
                    int(day),
                )
        return total

    def _player_sponsorship_season_bonus(self, team: Team, year: int, champion: bool, market: CareerMarket, season_days: int) -> int:
        players = {str(player.player_id or normalize_text(player.name)): player for player in team.players}
        bonus_total = 0
        payment_day = int(year) * max(1, int(season_days)) + max(1, int(season_days)) - 1
        for deal in self.player_sponsorship_deals:
            if not deal.active:
                continue
            player = players.get(deal.player_id)
            if player is not None:
                bonus = max(0, deal.goal_bonus) * max(0, int(player.goals))
                bonus += max(0, deal.assist_bonus) * max(0, int(player.assists))
                if champion:
                    bonus += max(0, (deal.goal_bonus + deal.assist_bonus) * 2)
                if bonus:
                    market.post(bonus, "Ingresos: primas de patrocinio individual",
                                f"Bonificaciones por rendimiento de {deal.player_name} con {deal.partner}.", payment_day)
                    bonus_total += bonus
            deal.seasons_left -= 1
            if deal.seasons_left <= 0:
                deal.active = False
        return bonus_total

    def commercial_monthly_income(self, market: CareerMarket, day: int) -> int:
        total = 0
        for deal in self.commercial_deals:
            if deal.active and deal.seasons_left > 0:
                value = max(0, deal.annual_value // 12)
                if value:
                    total += value
                    market.post(value, f"Ingresos: {deal.category.lower()}",
                                f"Pago mensual de {deal.partner} ({deal.deal_id}).", day)
        total += self.player_sponsorship_monthly_income(market, day)
        if self.merchandising_level:
            amount = self.merchandising_level * 125_000
            market.post(amount, "Ingresos: merchandising",
                        f"Ventas mensuales de productos oficiales, nivel {self.merchandising_level}.", day)
            total += amount
        return total

    def improve_merchandising(self, market: CareerMarket, day: int) -> bool:
        if self.merchandising_level >= 5:
            return False
        cost = 650_000 * (self.merchandising_level + 1)
        if market.balance < cost:
            return False
        market.post(-cost, "Gastos: merchandising",
                    f"Mejora de tienda y distribución al nivel {self.merchandising_level + 1}.", day)
        self.merchandising_level += 1
        return True

    def improve_broadcast_tier(self, market: CareerMarket, day: int) -> bool:
        if self.broadcast_tier >= 5:
            return False
        cost = 1_250_000 * self.broadcast_tier
        if market.balance < cost:
            return False
        market.post(-cost, "Gastos: producción audiovisual",
                    f"Mejora de producción audiovisual al nivel {self.broadcast_tier + 1}.", day)
        self.broadcast_tier += 1
        return True

    def assign_scout(self, market: CareerMarket, country: str, focus: str,
                     duration_days: int, budget: int, day: int,
                     age_min: int = 16, age_max: int = 40,
                     overall_min: int = 0, department_bonus: int = 0) -> bool:
        """Start a persistent scouting mission with explicit age and quality filters."""
        try:
            age_min, age_max, overall_min = int(age_min), int(age_max), int(overall_min)
            department_bonus = max(0, min(20, int(department_bonus)))
        except (TypeError, ValueError):
            return False
        if (not country.strip() or focus not in SCOUT_FOCUSES or duration_days not in (30, 60, 90)
                or budget <= 0 or budget > market.balance
                or not 16 <= age_min <= age_max <= 40 or not 0 <= overall_min <= 99):
            return False
        quality = max(25, min(95, 38 + budget // 150_000 + department_bonus))
        market.post(-budget, "Gastos: red de ojeadores",
                    f"Misión de {duration_days} días en {country}, enfoque {focus}; edades {age_min}-{age_max}; media mínima {overall_min}.", day)
        assignment_id = f"scout-{self.next_scout_id}"
        self.next_scout_id += 1
        self.scout_assignments.append(ScoutAssignment(
            assignment_id, country.strip(), focus, duration_days, duration_days,
            budget, day, False, age_min, age_max, overall_min, quality,
        ))
        return True

    def advance_day(self, absolute_day: int, market: CareerMarket) -> None:
        absolute_day = max(self.last_day, int(absolute_day))
        period = absolute_day // 30
        periods = max(0, period - self.last_paid_period)
        for offset in range(periods):
            payment_day = (self.last_paid_period + offset + 1) * 30
            self.commercial_monthly_income(market, payment_day)
        self.last_paid_period = max(self.last_paid_period, period)
        for offer in self.sponsor_offers:
            if offer.status == "disponible" and absolute_day > offer.expires_day:
                offer.status = "caducada"
        for offer in self.player_sponsor_offers:
            if offer.status == "disponible" and absolute_day > offer.expires_day:
                offer.status = "caducada"
        elapsed = absolute_day - self.last_day
        if elapsed > 0:
            for assignment in self.scout_assignments:
                if not assignment.completed:
                    assignment.remaining_days = max(0, assignment.remaining_days - elapsed)
                    if assignment.remaining_days == 0:
                        assignment.completed = True
        self.last_day = absolute_day

    def complete_scouting(self, clubs: list[Team], user: Team, year: int, day: int,
                          market: CareerMarket | None = None) -> list[ScoutingReport]:
        """Create reports once per mission, supplementing the local catalog with fictional prospects."""
        created: list[ScoutingReport] = []
        for assignment in self.scout_assignments:
            if not assignment.completed or assignment.remaining_days < 0:
                continue
            # Mark processed before building reports so repeated calls cannot duplicate a mission.
            assignment.remaining_days = -1
            candidates: list[tuple[Team, Player]] = []
            for club in clubs:
                if club is user:
                    continue
                for player in club.players:
                    country_match = (normalize_text(assignment.country) in
                                     (normalize_text(club.country), normalize_text(player.nationality)))
                    position_match = {
                        "Defensa": "DEF", "Mediocampo": "MED", "Ataque": "DEL", "Porteros": "POR",
                    }.get(assignment.focus)
                    player_age = player.age(year)
                    youth_match = player_age <= 21
                    if not country_match or not assignment.age_min <= player_age <= assignment.age_max:
                        continue
                    if int(player.overall) < assignment.overall_min:
                        continue
                    # The real-player scouting pool must come from a current roster
                    # explicitly marked official and backed by an HTTPS club source.
                    if (player.club_verification != "official"
                            or not str(player.club_source_url or "").startswith("https://")):
                        continue
                    if assignment.focus == "Juveniles" and not youth_match:
                        continue
                    if position_match and player.position != position_match:
                        continue
                    candidates.append((club, player))
            candidates.sort(key=lambda item: (-item[1].overall, normalize_text(item[1].name)))
            for club, player in candidates[:12]:
                # Recompute per candidate; the filter loop may have ended on a different player.
                player_age = player.age(year)
                seed = f"{assignment.assignment_id}:{player.player_id or player.name}:{year}"
                rng = Random(seed)
                uncertainty = max(1, 7 - assignment.report_quality // 16)
                potential = min(99, player.overall + rng.randint(3, 14))
                evidence_score = 78
                if str(player.club_source_url or "").startswith("https://"):
                    evidence_score += 10
                if player.date_of_birth():
                    evidence_score += 5
                if player.nationality:
                    evidence_score += 3
                if 1 <= int(player.number or 0) <= 99:
                    evidence_score += 2
                # A number of official roster CSVs predate persistent player IDs.
                # Reports still need a stable key so the user can follow the player
                # and reopen the report after saving. Keep this key on the report;
                # do not rewrite the source roster player's identity.
                report_player_id = _stable_scouting_report_player_id(
                    player.player_id, club.team_id, club.name, player.name,
                )
                created.append(ScoutingReport(
                    report_player_id, player.name, club.team_id, club.name,
                    player.nationality or club.country, player.position,
                    max(1, player.overall + rng.randint(-uncertainty, uncertainty)),
                    max(player.overall, potential - uncertainty),
                    min(99, potential + uncertainty), transfer_value(player, year), day,
                    (
                        "Futbolista real incluido en una plantilla oficial verificada. "
                        "La confianza de identidad y pertenencia no mide la calidad deportiva; solo refleja la trazabilidad de los datos. "
                        "Estimación interna: la media y el potencial son valores del juego, no calificaciones oficiales."
                    ),
                    False,
                    str(player.club_source_url or ""),
                    True,
                    min(98, evidence_score),
                    player_age,
                    monthly_wage(player, year=year),
                    assignment.report_quality,
                ))
            # The game can create clearly labelled fictional prospects beyond its local real-player catalogue.
            if market is not None:
                existing_ids = {player.player_id for player in self.scouted_free_agents}
                positions = {
                    "Defensa": ("DEF",), "Mediocampo": ("MED",), "Ataque": ("DEL",),
                    "Porteros": ("POR",), "Juveniles": ("DEF", "MED", "DEL"),
                    "Primer equipo": ("DEF", "MED", "DEL", "POR"),
                }[assignment.focus]
                for index in range(3):
                    token = f"{assignment.assignment_id}:{assignment.country}:{index}"
                    player_id = f"scout-{crc32(token.encode('utf-8')):08x}"
                    if player_id in existing_ids:
                        continue
                    rng = Random(token)
                    position = rng.choice(positions)
                    age = rng.randint(assignment.age_min, assignment.age_max)
                    low_overall = max(48, assignment.overall_min)
                    overall = rng.randint(low_overall, min(82, max(low_overall, low_overall + 10)))
                    prospect = Player(
                        name=f"Promesa simulada {assignment.country} {self.next_scout_id:02d}-{index + 1}",
                        position=position, overall=overall, nationality=assignment.country,
                        player_id=player_id, birth_date="", birth_date_source="pending",
                        is_regenerated=True,
                        regenerated_from="Prospecto ficticio creado por el sistema de ojeo; no representa a una persona real.",
                        simulation_age=age, simulation_year=year,
                    )
                    self.scouted_free_agents.append(prospect)
                    existing_ids.add(player_id)
                    uncertainty = rng.randint(4, 8)
                    created.append(ScoutingReport(
                        player_id, prospect.name, "scouting_free_agents", "Red internacional de ojeadores",
                        assignment.country, position, overall,
                        max(overall, min(99, overall + 4)), min(99, overall + 4 + uncertainty),
                        transfer_value(prospect, year), day,
                        "Prospecto ficticio generado para ampliar la exploración fuera del catálogo local. "
                        "Estimación simulada: sus atributos y edad son datos de juego, no datos biográficos reales. "
                        "No tiene fecha de nacimiento real. La confianza de identidad es baja "
                        "porque no representa a una persona real.", True, "", False, 20,
                        age, monthly_wage(prospect, year=year), assignment.report_quality,
                    ))
        self.scouting_reports.extend(created)
        self.scouting_reports = self.scouting_reports[-250:]
        return created

    def record_match_history(
        self, match_key: str, year: int, day: int, competition: str,
        home_team: str, away_team: str, score_home: int, score_away: int,
        scorers: list[dict[str, Any]] | None = None,
        cards: list[dict[str, Any]] | None = None,
        performances: list[dict[str, Any]] | None = None,
    ) -> bool:
        """Persist a compact, idempotent match-by-match performance summary."""
        key = str(match_key or "").strip()
        if not key or not str(home_team).strip() or not str(away_team).strip():
            return False
        try:
            goals_home = max(0, int(score_home))
            goals_away = max(0, int(score_away))
            season = int(year)
            match_day = max(0, int(day))
        except (TypeError, ValueError):
            return False
        clean_scorers = []
        for item in (scorers or [])[:40]:
            if not isinstance(item, dict) or not str(item.get("player", "")).strip():
                continue
            clean_scorers.append({
                "team": str(item.get("team", ""))[:100],
                "player": str(item.get("player", ""))[:100],
                "minute": max(0, min(150, int(item.get("minute", 0) or 0))),
            })
        clean_cards = []
        for item in (cards or [])[:40]:
            if not isinstance(item, dict) or not str(item.get("player", "")).strip():
                continue
            clean_cards.append({
                "team": str(item.get("team", ""))[:100],
                "player": str(item.get("player", ""))[:100],
                "card": str(item.get("card", ""))[:30],
                "minute": max(0, min(150, int(item.get("minute", 0) or 0))),
            })
        clean_performances = []
        for item in (performances or [])[:60]:
            if not isinstance(item, dict) or not str(item.get("player", "")).strip():
                continue
            clean_performances.append({
                "player": str(item.get("player", ""))[:100],
                "minutes": max(0, min(150, int(item.get("minutes", 0) or 0))),
                "performance": max(-20, min(20, int(item.get("performance", 0) or 0))),
            })
        record = {
            "match_key": key,
            "year": season,
            "day": match_day,
            "competition": str(competition or "Competición")[:120],
            "home_team": str(home_team)[:100],
            "away_team": str(away_team)[:100],
            "score_home": goals_home,
            "score_away": goals_away,
            "scorers": clean_scorers,
            "cards": clean_cards,
            "performances": clean_performances,
        }
        existing = next((index for index, item in enumerate(self.match_history)
                         if item.get("match_key") == key), None)
        if existing is None:
            self.match_history.append(record)
        else:
            self.match_history[existing] = record
        self.match_history = self.match_history[-300:]
        return True

    @staticmethod
    def _relationship_key(first: str, second: str) -> str:
        left, right = sorted((str(first), str(second)), key=str.casefold)
        return f"{left}\u241f{right}"

    def relationship_score(self, first: str, second: str) -> int:
        if first == second:
            return 100
        return max(-100, min(100, int(self.relationships.get(
            self._relationship_key(first, second), 0))))

    def record_match_relationships(self, team: Team, minutes: dict[str, int], outcome: int,
                                   scorers: set[str] | None = None,
                                   leadership_bonus: int = 0) -> None:
        """Evolve squad chemistry gradually from shared minutes and match events."""
        active = [player.name for player in team.players if int(minutes.get(player.name, 0)) >= 30]
        scorer_names = scorers or set()
        captain = self.captain
        delta = 2 if outcome > 0 else -1 if outcome < 0 else 1
        if outcome >= 0:
            delta += max(0, min(2, int(leadership_bonus) // 2))
        for index, left in enumerate(active):
            for right in active[index + 1:]:
                key = self._relationship_key(left, right)
                value = int(self.relationships.get(key, 0)) + delta
                if captain in (left, right) and outcome >= 0:
                    value += 1
                if left in scorer_names and captain == right or right in scorer_names and captain == left:
                    value += 1
                self.relationships[key] = max(-100, min(100, value))
        # Keep only current-squad relationships and cap the persisted network size.
        if len(self.relationships) > 600:
            self.relationships = dict(list(self.relationships.items())[-600:])

    def relationship_groups(self, team: Team, threshold: int = 8) -> list[list[str]]:
        """Find naturally formed dressing-room groups from positive pair chemistry."""
        names = [player.name for player in team.players]
        parent = {name: name for name in names}

        def root(name: str) -> str:
            while parent[name] != name:
                parent[name] = parent[parent[name]]
                name = parent[name]
            return name

        for index, first in enumerate(names):
            for second in names[index + 1:]:
                if self.relationship_score(first, second) >= int(threshold):
                    a, b = root(first), root(second)
                    if a != b:
                        parent[b] = a
        groups: dict[str, list[str]] = {}
        for name in names:
            groups.setdefault(root(name), []).append(name)
        return sorted((sorted(group, key=str.casefold) for group in groups.values() if len(group) >= 2),
                      key=lambda group: (-len(group), group[0].casefold()))

    def hold_team_meeting(self, team: Team, personnel: Any, market: CareerMarket,
                          day: int, participant_names: list[str] | None = None,
                          cost: int = 150_000) -> tuple[bool, str]:
        """Organize a modest team-bonding session with a 30-day cooldown."""
        day, cost = int(day), int(cost)
        current = {player.name for player in team.players}
        participants = list(dict.fromkeys(
            name for name in (participant_names or list(current)) if name in current
        ))
        if len(participants) < 2:
            return False, "Se necesitan al menos dos futbolistas para organizar una convivencia."
        if day - self.last_team_meeting_day < 30:
            remaining = 30 - (day - self.last_team_meeting_day)
            return False, f"La plantilla ya tuvo una jornada de convivencia. Podrás organizar otra en {remaining} día(s)."
        if cost <= 0 or cost > market.balance:
            return False, "El presupuesto general no alcanza para organizar la actividad."
        market.post(-cost, "Gastos: convivencia de plantilla",
                    f"Jornada de convivencia para {len(participants)} futbolistas.", day)
        for name in participants:
            personnel.morale[name] = max(0, min(100, personnel.morale_for(name) + 3))
            contract = personnel.contracts.get(name)
            if contract is not None:
                contract.satisfaction = max(0, min(100, int(contract.satisfaction) + 2))
        for index, first in enumerate(participants):
            for second in participants[index + 1:]:
                key = self._relationship_key(first, second)
                self.relationships[key] = max(-100, min(100, int(self.relationships.get(key, 0)) + 3))
        self.last_team_meeting_day = day
        self.team_meetings_count += 1
        self.sync_dressing_room(team, personnel)
        return True, (f"Jornada completada con {len(participants)} futbolistas. Mejoró ligeramente la moral, "
                      "la satisfacción y la convivencia. Próxima actividad disponible dentro de 30 días.")

    def mediate_relationship(self, first: str, second: str, personnel: Any) -> bool:
        if first == second or not first or not second:
            return False
        key = self._relationship_key(first, second)
        value = self.relationships.get(key)
        if value is None or value > -3:
            return False
        self.relationships[key] = min(5, int(value) + 12)
        for name in (first, second):
            personnel.morale[name] = max(0, min(100, personnel.morale_for(name) + 5))
            contract = personnel.contracts.get(name)
            if contract is not None:
                contract.satisfaction = max(0, min(100, int(contract.satisfaction) + 3))
        # Remove the matching pair conflict so the resolved issue is not shown again.
        pair = {first, second}
        self.dressing_room_conflicts = [
            item for item in self.dressing_room_conflicts
            if not (item.get("players") and set(item.get("players", [])) == pair)
        ]
        return True

    def set_leadership(self, team: Team, captain: str, vice_captain: str) -> bool:
        names = {player.name for player in team.players}
        if captain not in names or vice_captain not in names or captain == vice_captain:
            return False
        self.captain, self.vice_captain = captain, vice_captain
        self.squad_roles[captain] = "Capitán"
        self.squad_roles[vice_captain] = "Segundo capitán"
        for name, role in list(self.squad_roles.items()):
            if role in ("Capitán", "Segundo capitán") and name not in (captain, vice_captain):
                self.squad_roles.pop(name, None)
        return True

    def sync_dressing_room(self, team: Team, personnel: Any) -> None:
        current = {player.name for player in team.players}
        self.squad_roles = {name: role for name, role in self.squad_roles.items() if name in current}
        if self.captain not in current:
            self.captain = ""
        if self.vice_captain not in current:
            self.vice_captain = ""
        self.dressing_room_conflicts = [
            item for item in self.dressing_room_conflicts
            if (item.get("player") in current if item.get("player") else
                all(name in current for name in item.get("players", [])))
        ]
        for player in team.players:
            morale = personnel.morale_for(player.name)
            contract = personnel.contracts.get(player.name)
            satisfaction = int(getattr(contract, "satisfaction", 75)) if contract else 75
            reasons = []
            if morale <= 35:
                reasons.append("moral baja; revisar minutos y rol")
            if contract is not None and satisfaction <= 35:
                reasons.append("insatisfacción contractual; revisar salario, duración o promesa deportiva")
            if reasons:
                existing = next((item for item in self.dressing_room_conflicts
                                 if item.get("player") == player.name), None)
                details = "; ".join(reasons)
                if existing is None:
                    self.dressing_room_conflicts.append({
                        "player": player.name,
                        "reason": details.capitalize() + ".",
                        "severity": 2 if satisfaction <= 35 else 1,
                    })
                else:
                    existing["reason"] = details.capitalize() + "."
                    existing["severity"] = 2 if satisfaction <= 35 else 1
        names = sorted(current, key=str.casefold)
        existing_pairs = {tuple(item.get("players", [])) for item in self.dressing_room_conflicts}
        for index, first in enumerate(names):
            for second in names[index + 1:]:
                pair = (first, second)
                if self.relationship_score(first, second) <= -8 and pair not in existing_pairs:
                    self.dressing_room_conflicts.append({
                        "players": list(pair),
                        "reason": "Relación deteriorada por resultados y convivencia; conviene mediar.",
                        "severity": 2,
                    })
        for conflict in self.dressing_room_conflicts:
            name = conflict.get("player", "")
            if name in current:
                contract = personnel.contracts.get(name)
                low_satisfaction = contract is not None and int(contract.satisfaction) <= 35
                low_morale = personnel.morale_for(name) < 50
                conflict["severity"] = 2 if low_satisfaction or low_morale else 1

    def mediate_conflict(self, player_name: str, personnel: Any) -> bool:
        conflict = next((item for item in self.dressing_room_conflicts if item.get("player") == player_name), None)
        if conflict is None:
            return False
        # Mediation must actually clear the low-morale trigger; otherwise the next
        # dressing-room sync would recreate the same conflict immediately.
        personnel.morale[player_name] = max(50, min(100, personnel.morale_for(player_name) + 15))
        contract = personnel.contracts.get(player_name)
        if contract is not None:
            contract.satisfaction = max(50, min(100, int(contract.satisfaction) + 10))
        self.dressing_room_conflicts.remove(conflict)
        return True

    def begin_negotiation(self, player: Player, seller: Team, asking_fee: int,
                          salary_monthly: int, contract_seasons: int = 3) -> TransferNegotiation:
        negotiation = TransferNegotiation(
            f"neg-{self.next_negotiation_id}", player.player_id, player.name,
            seller.team_id, seller.name, max(0, int(asking_fee)), 0, 0,
            salary_monthly=max(0, int(salary_monthly)),
            contract_seasons=max(1, min(5, int(contract_seasons))),
        )
        self.next_negotiation_id += 1
        self.negotiations.append(negotiation)
        self.negotiations = self.negotiations[-100:]
        return negotiation

    def counter_negotiation(self, negotiation_id: str, fee: int, upfront: int,
                            installments: int, agent_fee: int = 0, sell_on_percent: int = 0,
                            appearance_bonus: int = 0, goal_bonus: int = 0,
                            release_clause: int = 0, intermediary: str = "",
                            intermediary_fee: int = 0) -> tuple[bool, int]:
        negotiation = next((item for item in self.negotiations if item.negotiation_id == negotiation_id), None)
        if negotiation is None or negotiation.status != "abierta" or negotiation.rounds >= 4:
            return False, 0
        fee, upfront, installments = int(fee), int(upfront), int(installments)
        if fee <= 0 or upfront < 0 or upfront > fee or installments not in (0, 1, 2, 3, 4, 6):
            return False, 0
        if not 0 <= sell_on_percent <= 30 or agent_fee < 0 or appearance_bonus < 0 or goal_bonus < 0:
            return False, 0
        negotiation.rounds += 1
        negotiation.offered_fee = fee
        negotiation.upfront = upfront
        negotiation.installments = installments
        negotiation.agent_fee = int(agent_fee)
        negotiation.sell_on_percent = int(sell_on_percent)
        negotiation.appearance_bonus = int(appearance_bonus)
        negotiation.goal_bonus = int(goal_bonus)
        negotiation.release_clause = max(0, int(release_clause))
        negotiation.intermediary = intermediary.strip()
        negotiation.intermediary_fee = max(0, int(intermediary_fee))
        # Seller response improves with guaranteed cash and legitimate add-ons.
        package = fee + min(negotiation.appearance_bonus, fee // 5) + min(negotiation.goal_bonus, fee // 5)
        guaranteed = upfront + (fee - upfront) * .55 + min(negotiation.sell_on_percent, 20) * fee / 100
        threshold = negotiation.asking_fee * (0.94 if negotiation.rounds == 1 else 0.91 if negotiation.rounds == 2 else 0.88)
        effective = package * .5 + guaranteed * .5
        if effective >= threshold:
            negotiation.counter_fee = 0
            negotiation.status = "aceptada"
            return True, fee
        if negotiation.rounds >= 4:
            negotiation.status = "rechazada"
            return False, 0
        # Counteroffer between the player's asking price and the submitted package.
        counter = max(fee + 1, round(negotiation.asking_fee * (0.98 - .025 * (negotiation.rounds - 1))))
        negotiation.counter_fee = counter
        return False, counter

    def season_match_totals(self, team: Team, year: int) -> dict[str, int]:
        """Calculate goals and clean sheets from this career's saved match history."""
        goals_for = goals_against = matches = clean_sheets = 0
        team_key = normalize_text(team.name)
        for row in self.match_history:
            if int(row.get("year", -1)) != int(year):
                continue
            home = normalize_text(str(row.get("home_team", "")))
            away = normalize_text(str(row.get("away_team", "")))
            if home == team_key:
                scored, conceded = int(row.get("score_home", 0)), int(row.get("score_away", 0))
            elif away == team_key:
                scored, conceded = int(row.get("score_away", 0)), int(row.get("score_home", 0))
            else:
                continue
            matches += 1
            goals_for += max(0, scored)
            goals_against += max(0, conceded)
            clean_sheets += int(conceded == 0)
        return {"matches": matches, "goals_for": goals_for,
                "goals_against": goals_against, "clean_sheets": clean_sheets}

    def board_objective_progress(self, team: Team, year: int, market: CareerMarket) -> list[dict[str, Any]]:
        """Return live, serializable progress rows for the board dashboard."""
        totals = self.season_match_totals(team, year)
        result: list[dict[str, Any]] = []
        for objective in self.board_objectives:
            kind = objective.get("kind")
            if kind == "finance":
                current, target = int(market.balance >= 0), 1
                label = "Saldo no negativo" if current else "Saldo negativo"
            elif kind == "youth":
                current, target = self.youth_promotions, 1
                label = "Juveniles promovidos"
            elif kind == "wins":
                wins = sum(
                    1 for row in self.match_history
                    if int(row.get("year", -1)) == int(year)
                    and (normalize_text(str(row.get("home_team", ""))) == normalize_text(team.name)
                         or normalize_text(str(row.get("away_team", ""))) == normalize_text(team.name))
                    and ((normalize_text(str(row.get("home_team", ""))) == normalize_text(team.name)
                          and int(row.get("score_home", 0)) > int(row.get("score_away", 0)))
                         or (normalize_text(str(row.get("away_team", ""))) == normalize_text(team.name)
                             and int(row.get("score_away", 0)) > int(row.get("score_home", 0))))
                )
                current, target = wins, int(objective.get("target_wins", 0))
                label = "Victorias registradas"
            elif kind == "goals":
                current, target, label = totals["goals_for"], int(objective.get("target_goals", 0)), "Goles marcados"
            elif kind == "clean_sheets":
                current, target, label = totals["clean_sheets"], int(objective.get("target_clean_sheets", 0)), "Porterías a cero"
            elif kind == "league":
                current, target, label = 0, int(objective.get("target_rank", 0)), "Puesto final de liga"
            else:
                current, target, label = 0, 0, "Objetivo"
            result.append({"kind": kind, "label": objective.get("label", label),
                           "current": int(current), "target": int(target),
                           "done": bool(objective.get("done", False)), "metric": label})
        return result

    def negotiate_player_contract(self, negotiation_id: str, salary_monthly: int,
                                  contract_seasons: int, promised_role: str,
                                  player_overall: int, club_level: int) -> tuple[bool, int, str]:
        """Negotiate the player's wage and role after the selling club accepts."""
        negotiation = next((item for item in self.negotiations
                            if item.negotiation_id == negotiation_id), None)
        roles = {"titular", "rotacion", "promesa"}
        try:
            salary_monthly, contract_seasons = int(salary_monthly), int(contract_seasons)
            player_overall, club_level = int(player_overall), int(club_level)
        except (TypeError, ValueError):
            return False, 0, "Las condiciones del contrato no son válidas."
        if (negotiation is None or negotiation.status != "aceptada"
                or negotiation.player_contract_status in ("aceptado", "rechazado")
                or salary_monthly <= 0 or contract_seasons not in (2, 3, 4, 5)
                or promised_role not in roles or negotiation.player_rounds >= 3):
            return False, 0, "La negociación contractual no está disponible o contiene condiciones no válidas."
        base = max(1, int(negotiation.salary_monthly))
        overall = max(40, min(99, player_overall))
        role_bonus = 0.06 if promised_role == "titular" and overall >= 78 else (
            -0.06 if promised_role == "rotacion" and overall >= 86 else
            0.025 if promised_role == "promesa" and overall <= 75 else 0.0
        )
        term_bonus = 0.025 if contract_seasons in (3, 4) else -0.015 if contract_seasons == 5 else 0.0
        prestige_bonus = max(-0.025, min(0.035, (club_level - overall) / 1000))
        attractiveness = role_bonus + term_bonus + prestige_bonus
        expected = base * (1.04 + max(0, overall - 80) * 0.002)
        effective = salary_monthly * (1 + attractiveness)
        negotiation.player_rounds += 1
        negotiation.player_offered_salary = salary_monthly
        negotiation.promised_role = promised_role
        negotiation.contract_seasons = contract_seasons
        if effective >= expected:
            negotiation.player_counter_salary = 0
            negotiation.player_contract_status = "aceptado"
            negotiation.player_response_note = "El futbolista acepta el salario, la duración y el rol ofrecidos."
            return True, salary_monthly, negotiation.player_response_note
        if negotiation.player_rounds >= 3:
            negotiation.player_contract_status = "rechazado"
            negotiation.player_response_note = "El futbolista rechaza las condiciones tras tres rondas."
            return False, 0, negotiation.player_response_note
        counter = max(salary_monthly + 1, int((expected / max(0.75, 1 + attractiveness)) + 0.999))
        negotiation.player_counter_salary = counter
        negotiation.player_response_note = "El representante pide mejorar el salario mensual o el rol deportivo."
        return False, counter, negotiation.player_response_note

    def finish_season(self, team: Team, year: int, league_rank: int,
                      champion: bool, market: CareerMarket, youth_promotions: int = 0,
                      wins: int = 0, season_days: int = 300) -> dict[str, Any]:
        self.ensure_objectives(team, year)
        youth_promotions = max(int(youth_promotions), self.youth_promotions)
        completed = 0
        match_totals = self.season_match_totals(team, year)
        for objective in self.board_objectives:
            kind = objective.get("kind")
            done = (
                league_rank <= int(objective.get("target_rank", len(team.players))) if kind == "league" else
                market.balance >= 0 if kind == "finance" else
                youth_promotions >= 1 if kind == "youth" else
                max(0, int(wins)) >= int(objective.get("target_wins", 0)) if kind == "wins" else
                match_totals["goals_for"] >= int(objective.get("target_goals", 9999)) if kind == "goals" else
                match_totals["clean_sheets"] >= int(objective.get("target_clean_sheets", 9999)) if kind == "clean_sheets" else False
            )
            objective["done"] = bool(done)
            completed += int(done)
        delta = (completed - len(self.board_objectives) / 2) * 4
        if champion:
            delta += 8
        if market.balance < 0 or market.bankrupt:
            delta -= 15
        self.board_trust = max(0, min(100, self.board_trust + round(delta)))
        commercial_bonus = 0
        player_sponsorship_bonus = self._player_sponsorship_season_bonus(
            team, year, champion, market, season_days,
        )
        commercial_bonus += player_sponsorship_bonus
        for deal in self.commercial_deals:
            if not deal.active:
                continue
            bonus = max(0, deal.win_bonus) * max(0, int(wins))
            if champion:
                bonus += max(0, deal.title_bonus)
            if bonus:
                market.post(bonus, f"Ingresos: prima comercial de {deal.category.lower()}",
                            f"Bonificación de temporada del socio {deal.partner}.",
                            int(year) * max(1, int(season_days)) + max(1, int(season_days)) - 1)
                commercial_bonus += bonus
        record = {
            "season": int(year), "club": team.name, "league_rank": int(league_rank),
            "champion": bool(champion), "objectives_completed": completed,
            "objectives_total": len(self.board_objectives), "board_trust": self.board_trust,
            "balance": market.balance, "debt": market.debt,
            "wins": max(0, int(wins)), "youth_promotions": youth_promotions,
            "goals_scored": match_totals["goals_for"],
            "clean_sheets": match_totals["clean_sheets"],
            "matches_recorded": match_totals["matches"],
            "commercial_bonus": commercial_bonus,
            "player_sponsorship_bonus": player_sponsorship_bonus,
        }
        self.season_history.append(record)
        self.season_history = self.season_history[-40:]
        for deal in self.commercial_deals:
            if deal.active:
                deal.seasons_left -= 1
                if deal.seasons_left <= 0:
                    deal.active = False
        self.board_objectives = []
        self.dismissed = self.board_trust <= 10
        self.dismissal_pending = self.dismissed
        self.youth_promotions = 0
        return record

    def start_new_season(self, team: Team, year: int) -> None:
        self.ensure_objectives(team, year)
        self.dressing_room_conflicts = []
        self.negotiations = [item for item in self.negotiations if item.status == "abierta"]

    def to_dict(self) -> dict[str, Any]:
        return {
            "board_trust": self.board_trust,
            "board_objectives": self.board_objectives,
            "departments": self.departments,
            "commercial_deals": [asdict(item) for item in self.commercial_deals],
            "merchandising_level": self.merchandising_level,
            "broadcast_tier": self.broadcast_tier,
            "last_paid_period": self.last_paid_period,
            "last_day": self.last_day,
            "scout_assignments": [asdict(item) for item in self.scout_assignments],
            "scouting_reports": [asdict(item) for item in self.scouting_reports],
            "captain": self.captain,
            "vice_captain": self.vice_captain,
            "squad_roles": self.squad_roles,
            "dressing_room_conflicts": self.dressing_room_conflicts,
            "negotiations": [asdict(item) for item in self.negotiations],
            "season_history": self.season_history,
            "match_history": self.match_history,
            "dismissed": self.dismissed,
            "next_negotiation_id": self.next_negotiation_id,
            "next_deal_id": self.next_deal_id,
            "next_scout_id": self.next_scout_id,
            "youth_promotions": self.youth_promotions,
            "dismissal_pending": self.dismissal_pending,
            "relationships": self.relationships,
            "sponsor_offers": [asdict(item) for item in self.sponsor_offers],
            "next_sponsor_id": self.next_sponsor_id,
            "sponsor_round": self.sponsor_round,
            "recent_sponsors": self.recent_sponsors,
            "followed_player_ids": self.followed_player_ids,
            "player_sponsor_offers": [asdict(item) for item in self.player_sponsor_offers],
            "player_sponsorship_deals": [asdict(item) for item in self.player_sponsorship_deals],
            "next_player_sponsor_id": self.next_player_sponsor_id,
            "player_sponsor_round": self.player_sponsor_round,
            "last_team_meeting_day": self.last_team_meeting_day,
            "team_meetings_count": self.team_meetings_count,
            "scouted_free_agents": [player.to_dict() for player in self.scouted_free_agents],
            "dressing_room_morale": self.dressing_room_morale,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "CareerManagement":
        data = data or {}
        return cls(
            board_trust=max(0, min(100, int(data.get("board_trust", 70)))),
            board_objectives=list(data.get("board_objectives", [])),
            departments={name: max(0, int(data.get("departments", {}).get(name, 0))) for name in DEPARTMENTS},
            commercial_deals=[CommercialDeal(**item) for item in data.get("commercial_deals", [])],
            merchandising_level=max(0, min(5, int(data.get("merchandising_level", 0)))),
            broadcast_tier=max(1, min(5, int(data.get("broadcast_tier", 1)))),
            last_paid_period=max(0, int(data.get("last_paid_period", 0))),
            last_day=max(0, int(data.get("last_day", 0))),
            scout_assignments=[ScoutAssignment(**item) for item in data.get("scout_assignments", [])],
            scouting_reports=[
                ScoutingReport(**{
                    **item,
                    "player_id": _stable_scouting_report_player_id(
                        item.get("player_id"), item.get("club_id"), item.get("club_name"),
                        str(item.get("player_name", "")),
                    ),
                })
                for item in data.get("scouting_reports", [])
            ],
            captain=str(data.get("captain", "")), vice_captain=str(data.get("vice_captain", "")),
            squad_roles=dict(data.get("squad_roles", {})),
            dressing_room_conflicts=list(data.get("dressing_room_conflicts", [])),
            negotiations=[TransferNegotiation(**item) for item in data.get("negotiations", [])],
            season_history=list(data.get("season_history", [])),
            match_history=[dict(item) for item in data.get("match_history", [])
                           if isinstance(item, dict)][-300:],
            dismissed=bool(data.get("dismissed", False)),
            next_negotiation_id=max(1, int(data.get("next_negotiation_id", 1))),
            next_deal_id=max(1, int(data.get("next_deal_id", 1))),
            next_scout_id=max(1, int(data.get("next_scout_id", 1))),
            youth_promotions=max(0, int(data.get("youth_promotions", 0))),
            dismissal_pending=bool(data.get("dismissal_pending", data.get("dismissed", False))),
            relationships={str(key): max(-100, min(100, int(value)))
                           for key, value in data.get("relationships", {}).items()},
            sponsor_offers=[SponsorOffer(**item) for item in data.get("sponsor_offers", [])],
            next_sponsor_id=max(1, int(data.get("next_sponsor_id", 1))),
            sponsor_round=max(0, int(data.get("sponsor_round", 0))),
            recent_sponsors=[str(name) for name in data.get("recent_sponsors", []) if str(name).strip()][-20:],
            followed_player_ids=list(dict.fromkeys(
                str(player_id).strip() for player_id in data.get("followed_player_ids", [])
                if str(player_id).strip()
            ))[-100:],
            player_sponsor_offers=[PlayerSponsorOffer(**item) for item in data.get("player_sponsor_offers", [])],
            player_sponsorship_deals=[PlayerSponsorshipDeal(**item) for item in data.get("player_sponsorship_deals", [])],
            next_player_sponsor_id=max(1, int(data.get("next_player_sponsor_id", 1))),
            player_sponsor_round=max(0, int(data.get("player_sponsor_round", 0))),
            last_team_meeting_day=int(data.get("last_team_meeting_day", -30)),
            team_meetings_count=max(0, int(data.get("team_meetings_count", 0))),
            scouted_free_agents=[Player.from_dict(item) for item in data.get("scouted_free_agents", [])],
            dressing_room_morale={str(k): max(0, min(100, int(v))) for k, v in data.get("dressing_room_morale", {}).items()},
        )
