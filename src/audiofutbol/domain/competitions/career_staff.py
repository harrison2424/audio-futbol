"""Club technical staff, seasonal contracts and manager specialisations.

Club staff contracts remain attached to each club; manager specialisations travel
with the manager. The market remains the single source of truth for staff payroll.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from audiofutbol.domain.competitions.career_squad import club_key
from audiofutbol.domain.competitions.career_market import CareerMarket
from audiofutbol.domain.models import Team

STAFF_LABELS = {
    "youth": "Preparador juvenil",
    "medical": "Cuerpo médico",
    "scouting": "Ojeador principal",
    "analyst": "Analista de rendimiento",
    "fitness": "Preparador físico",
}
# One-time hiring fee and monthly wage by staff level. Kept stable for the
# original youth/medical roles so existing 0.25.0 budgets are not repriced.
STAFF_COSTS = {
    1: (180_000, 12_000),
    2: (480_000, 32_000),
    3: (1_050_000, 70_000),
}
STAFF_LEVEL_MAX = 3
STAFF_CONTRACT_TERMS = (1, 2, 3, 4)


@dataclass
class StaffContract:
    role: str
    start_year: int
    end_year: int
    level: int
    monthly_wage: int
    renewals: int = 0

    def active(self, year: int) -> bool:
        return self.start_year <= int(year) <= self.end_year


@dataclass
class CareerStaff:
    """Staff employed by the currently managed club."""

    levels: dict[str, int] = field(default_factory=lambda: {key: 0 for key in STAFF_LABELS})
    history: list[str] = field(default_factory=list)
    contracts: dict[str, StaffContract] = field(default_factory=dict)
    performance_metrics: dict[str, dict[str, int]] = field(default_factory=dict)
    reviews: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        raw = self.levels if isinstance(self.levels, dict) else {}
        clean: dict[str, int] = {}
        for role in STAFF_LABELS:
            try:
                level = int(raw.get(role, 0))
            except (TypeError, ValueError):
                level = 0
            clean[role] = max(0, min(STAFF_LEVEL_MAX, level))
        self.levels = clean
        self.history = [str(item) for item in self.history][-100:]
        clean_contracts: dict[str, StaffContract] = {}
        for role, raw_contract in (self.contracts or {}).items():
            if role not in STAFF_LABELS or not isinstance(raw_contract, dict):
                continue
            try:
                clean_contracts[role] = StaffContract(
                    role=role,
                    start_year=int(raw_contract.get("start_year", 2026)),
                    end_year=int(raw_contract.get("end_year", raw_contract.get("start_year", 2026))),
                    level=max(1, min(STAFF_LEVEL_MAX, int(raw_contract.get("level", self.levels.get(role, 1))))),
                    monthly_wage=max(0, int(raw_contract.get("monthly_wage", 0))),
                    renewals=max(0, int(raw_contract.get("renewals", 0))),
                )
            except (TypeError, ValueError):
                continue
        self.contracts = clean_contracts
        normalized_metrics: dict[str, dict[str, int]] = {}
        for role in STAFF_LABELS:
            raw_values = (self.performance_metrics or {}).get(role, {})
            values: dict[str, int] = {}
            if isinstance(raw_values, dict):
                for key, value in raw_values.items():
                    try:
                        values[str(key)] = max(0, int(value))
                    except (TypeError, ValueError):
                        continue
            normalized_metrics[role] = values
        self.performance_metrics = normalized_metrics
        self.reviews = [dict(item) for item in (self.reviews or []) if isinstance(item, dict)][-100:]

    def ensure_contracts(self, year: int, default_seasons: int = 2) -> None:
        """Migrate staff hired by 0.25.0 to a finite initial contract."""
        seasons = max(1, min(4, int(default_seasons)))
        for role, level in self.levels.items():
            if level <= 0 or role in self.contracts:
                continue
            self.contracts[role] = StaffContract(
                role, int(year), int(year) + seasons - 1, level,
                STAFF_COSTS[level][1], 0,
            )

    def level(self, role: str) -> int:
        return max(0, min(STAFF_LEVEL_MAX, int(self.levels.get(role, 0)))) if role in STAFF_LABELS else 0

    def monthly_wage(self) -> int:
        return sum(STAFF_COSTS.get(self.level(role), (0, 0))[1] for role in STAFF_LABELS)

    def contract_for(self, role: str) -> StaffContract | None:
        return self.contracts.get(role) if role in STAFF_LABELS else None

    def record_metric(self, role: str, metric: str, amount: int = 1) -> None:
        if role not in STAFF_LABELS or self.level(role) <= 0 or amount <= 0:
            return
        values = self.performance_metrics.setdefault(role, {})
        values[metric] = max(0, int(values.get(metric, 0))) + int(amount)

    def hire_or_upgrade(
        self, role: str, target_level: int, market: CareerMarket,
        club: Team, year: int, day: int, seasons: int = 2,
    ) -> tuple[bool, str]:
        if role not in STAFF_LABELS or target_level not in STAFF_COSTS:
            return False, "El puesto o nivel de personal no está disponible."
        if seasons not in STAFF_CONTRACT_TERMS:
            return False, "El contrato del personal debe durar entre una y cuatro temporadas."
        current = self.level(role)
        if target_level <= current:
            return False, "El nuevo nivel debe ser superior al actual."
        fee, new_monthly = STAFF_COSTS[target_level]
        old_monthly = STAFF_COSTS.get(current, (0, 0))[1]
        monthly_delta = new_monthly - old_monthly
        if market.balance < fee:
            return False, f"No hay presupuesto suficiente para contratar a {STAFF_LABELS[role]} nivel {target_level}."
        try:
            market.post(year, day, f"Contratación de {STAFF_LABELS[role]}", -fee)
            if monthly_delta > 0:
                market.reserve_additional_payroll(
                    club, year, monthly_delta * 9,
                    f"Reserva salarial de {STAFF_LABELS[role]} nivel {target_level}",
                )
        except ValueError as exc:
            return False, str(exc)
        previous_contract = self.contracts.get(role)
        self.levels[role] = target_level
        self.contracts[role] = StaffContract(
            role=role,
            start_year=previous_contract.start_year if previous_contract else int(year),
            end_year=int(year) + int(seasons) - 1,
            level=target_level,
            monthly_wage=new_monthly,
            renewals=previous_contract.renewals if previous_contract else 0,
        )
        market.staff_monthly_wages[club_key(club.name)] = self.monthly_wage()
        message = (
            f"{STAFF_LABELS[role]} contratado o mejorado al nivel {target_level} por {seasons} temporada(s). "
            f"Coste inicial {fee:,}; salario mensual total del cuerpo técnico {self.monthly_wage():,}."
        )
        self.history.append(message)
        self.history = self.history[-100:]
        return True, message

    def renew_contract(
        self, role: str, year: int, seasons: int, market: CareerMarket, club: Team,
    ) -> tuple[bool, str]:
        contract = self.contracts.get(role)
        if role not in STAFF_LABELS or self.level(role) <= 0 or contract is None:
            return False, "No hay un contrato activo que puedas renovar."
        if seasons not in STAFF_CONTRACT_TERMS:
            return False, "La renovación debe durar entre una y cuatro temporadas."
        if contract.end_year < int(year):
            return False, "El contrato ya venció y el puesto quedó libre."
        if contract.end_year >= int(year) + 1:
            return False, "Todavía no puedes renovar: el contrato no entra en su último año."
        fee = max(50_000, STAFF_COSTS[self.level(role)][0] // 3)
        if market.balance < fee:
            return False, "No hay presupuesto suficiente para la prima de renovación."
        try:
            market.post(year, 0, f"Renovación de contrato: {STAFF_LABELS[role]}", -fee)
        except ValueError as exc:
            return False, str(exc)
        contract.end_year = int(year) + int(seasons) - 1
        contract.level = self.level(role)
        contract.monthly_wage = STAFF_COSTS[self.level(role)][1]
        contract.renewals += 1
        market.staff_monthly_wages[club_key(club.name)] = self.monthly_wage()
        message = f"Contrato de {STAFF_LABELS[role]} renovado hasta el final de {contract.end_year}."
        self.history.append(message)
        self.history = self.history[-100:]
        return True, message

    def expire_contracts(self, year: int, market: CareerMarket, club: Team) -> list[str]:
        notices = []
        for role, contract in list(self.contracts.items()):
            if self.level(role) <= 0 or contract.end_year >= int(year):
                continue
            old_level = self.level(role)
            self.levels[role] = 0
            del self.contracts[role]
            message = f"Venció el contrato de {STAFF_LABELS[role]} nivel {old_level}; el puesto quedó libre."
            notices.append(message)
            self.history.append(message)
        self.history = self.history[-100:]
        market.staff_monthly_wages[club_key(club.name)] = self.monthly_wage()
        return notices

    def dismiss(self, role: str, market: CareerMarket, club: Team) -> tuple[bool, str]:
        if role not in STAFF_LABELS or self.level(role) == 0:
            return False, "No hay personal contratado en ese puesto."
        previous = self.level(role)
        self.levels[role] = 0
        self.contracts.pop(role, None)
        market.staff_monthly_wages[club_key(club.name)] = self.monthly_wage()
        message = f"Se rescindió el contrato del puesto {STAFF_LABELS[role]} nivel {previous}."
        self.history.append(message)
        self.history = self.history[-100:]
        return True, message

    def evaluate_season(self, year: int) -> list[dict[str, Any]]:
        """Create a transparent yearly performance review for each employed role."""
        reviews: list[dict[str, Any]] = []
        for role, label in STAFF_LABELS.items():
            if self.level(role) <= 0:
                continue
            metrics = dict(self.performance_metrics.get(role, {}))
            if role == "youth":
                score = 55 + min(25, metrics.get("growth_points", 0) * 2) + min(20, metrics.get("promotions", 0) * 5)
            elif role == "medical":
                score = 55 + min(20, metrics.get("injuries", 0) * 4) + min(25, metrics.get("days_saved", 0))
            elif role == "scouting":
                score = 55 + min(45, metrics.get("reports", 0) * 3)
            elif role == "analyst":
                score = 55 + min(45, metrics.get("matches", 0) * 2)
            else:  # physical preparation
                score = 55 + min(45, metrics.get("minutes", 0) // 90)
            score = max(0, min(100, int(score)))
            label_score = "Excelente" if score >= 85 else "Bueno" if score >= 70 else "Aceptable" if score >= 55 else "Necesita mejoras"
            review = {
                "year": int(year), "role": role, "label": label, "level": self.level(role),
                "score": score, "rating": label_score, "metrics": metrics,
            }
            reviews.append(review)
            self.reviews.append(review)
            self.performance_metrics[role] = {}
        self.reviews = self.reviews[-100:]
        return reviews

    def summary(self, year: int | None = None) -> list[str]:
        rows = []
        for role, label in STAFF_LABELS.items():
            level = self.level(role)
            monthly = STAFF_COSTS.get(level, (0, 0))[1]
            contract = self.contract_for(role)
            term = f"Contrato hasta {contract.end_year}." if contract else "Sin contrato vigente."
            if contract and year is not None and contract.end_year <= int(year) + 1:
                term = f"Contrato hasta {contract.end_year}; renovación disponible." if contract.end_year >= int(year) else f"Contrato vencido en {contract.end_year}."
            rows.append(f"{label}: nivel {level} de {STAFF_LEVEL_MAX}; salario mensual {monthly:,}. {term}")
        rows.append(f"Coste mensual total del personal: {self.monthly_wage():,}.")
        if self.reviews:
            last = self.reviews[-1]
            rows.append(f"Última evaluación: {last['label']}, {last['year']}, {last['rating']} ({last['score']}/100).")
        return rows

    def to_dict(self) -> dict[str, Any]:
        return {
            "levels": dict(self.levels), "history": list(self.history[-100:]),
            "contracts": {key: asdict(value) for key, value in self.contracts.items()},
            "performance_metrics": {key: dict(value) for key, value in self.performance_metrics.items()},
            "reviews": [dict(item) for item in self.reviews[-100:]],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> CareerStaff:
        data = data or {}
        contracts = data.get("contracts", {})
        return cls(
            levels=dict(data.get("levels", {})), history=list(data.get("history", [])),
            contracts=dict(contracts) if isinstance(contracts, dict) else {},
            performance_metrics=dict(data.get("performance_metrics", {})),
            reviews=list(data.get("reviews", [])),
        )
