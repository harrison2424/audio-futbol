"""Historical team unlock progression and point-based club/selection shop.

This module is deliberately isolated from the ordinary club and national-team
loaders: classic rosters are catalogues, not active competition data.
"""
from __future__ import annotations

import csv
import json
import re
import unicodedata
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from audiofutbol.domain.models import Player

from audiofutbol.engine.paths import AppPaths

STATE_NAME = "archivo_historico.json"
CATALOG_DIR = "archivo_historico"
PLAYER_CATALOG = "ARCHIVO_HISTORICO_JUGADORES.csv"
POINTS_PER_WIN = 5
POINTS_PER_DRAW = 2
POINTS_PER_TITLE = 60
REMOVED_TEAMS = {
    "argentina clasico 2022",
    "barcelona clasico 2001-02",
    "real madrid clasico 2000-01",
    "real madrid clasico 2016-17",
}
SPECIAL_RULES = (
    {
        "team": "Ecuador clásico 2002", "kind": "seleccion", "owner": "Ecuador",
        "wins": 3, "terms": ("mundial", "copa america", "eliminatorias", "internacional"),
        "title_terms": ("mundial", "world cup", "copa america"),
        "player": "Álex Aguinaga", "achievement": "ecuador-primer-mundial",
    },
    {
        "team": "Colombia clásica 1990", "kind": "seleccion", "owner": "Colombia",
        "wins": 4, "terms": ("mundial", "copa america", "eliminatorias", "internacional"),
        "title_terms": ("mundial", "world cup", "copa america"),
        "player": "Carlos Valderrama", "achievement": "colombia-generacion-dorada",
    },
    {
        "team": "Borussia Dortmund clásico Champions 1996-97", "kind": "club",
        "owner": "Borussia Dortmund", "wins": 3,
        "terms": ("champions league", "liga de campeones", "uefa champions"),
        "title_terms": ("champions league", "liga de campeones", "uefa champions"),
        "player": "Matthias Sammer", "achievement": "dortmund-campeon-europa",
    },
)


def _norm(value: Any) -> str:
    value = unicodedata.normalize("NFKD", str(value or "").casefold())
    return " ".join("".join(ch for ch in value if not unicodedata.combining(ch)).split())


def _owner(name: str) -> str:
    match = re.split(r"\s+cl[aá]sic[oa]\s+", str(name or ""), maxsplit=1, flags=re.IGNORECASE)
    return match[0].strip() if match else str(name or "").strip()


def _owner_matches(team_name: str, owner_name: str) -> bool:
    team, owner = _norm(team_name), _norm(owner_name)
    return team == owner or f" {owner} " in f" {team} "


def _year(name: str) -> int:
    values = re.findall(r"(?:19|20)\d{2}", name)
    return int(values[-1]) if values else 0



def _historical_season_reference(team_name: str) -> date | None:
    """Return the opening date used to calculate a classic roster's playable age."""
    text = str(team_name or "")
    match = re.search(r"((?:19|20)\d{2})\s*[-/]\s*(?:\d{2}|(?:19|20)\d{2})", text)
    if match:
        return date(int(match.group(1)), 8, 1)
    years = re.findall(r"(?:19|20)\d{2}", text)
    if years:
        return date(int(years[0]), 7, 1)
    return None


def _stable_catalog_token(value: Any) -> str:
    """Normalize slugs/IDs as plain words, ignoring accents and separators."""
    return " ".join(re.findall(r"[a-z0-9]+", _norm(value)))


def _age_on_date(birth_date: str, reference: date) -> int:
    """Calculate a player's age on a historical season start date."""
    value = str(birth_date or "").strip()
    if not value:
        return 0
    try:
        born = date.fromisoformat(value)
    except ValueError:
        try:
            year = int(value[:4])
        except (TypeError, ValueError):
            return 0
        return reference.year - year if 1900 <= year <= reference.year else 0
    return reference.year - born.year - ((reference.month, reference.day) < (born.month, born.day))


def _legend_playable_age(item: dict[str, Any], row: dict[str, Any], career_year: int) -> int:
    """Resolve a legend's age for gameplay without making them their present-day age.

    Team purchases use the season date and the documented DOB. Global/achievement
    legends use their explicit playable age; incomplete cards get a neutral gameplay
    default of 30, clearly separate from the preserved real birth date.
    """
    team_name = str(item.get("team", "") or "").strip()
    birth_date = str(item.get("birth_date") or row.get("fecha_nacimiento") or "").strip()
    reference = _historical_season_reference(team_name)
    if reference is not None and birth_date:
        historical_age = _age_on_date(birth_date, reference)
        if 16 <= historical_age <= 45:
            return historical_age
    try:
        explicit = int(item.get("playable_age") or item.get("career_age") or row.get("edad_jugable") or 0)
    except (TypeError, ValueError, OverflowError):
        explicit = 0
    if 16 <= explicit <= 45:
        return explicit
    return 30


def migrate_historical_roster_ages(paths: AppPaths, teams: list[Any], *, career_year: int) -> int:
    """Repair age fields of classic-roster players already present in a career save.

    The historical catalogue is read-only and separate from current club data. The
    migration only touches players whose team name/team_id or stable archive player
    ID identifies a historical roster entry.
    """
    catalogue_root = paths.data_dir / "catalogos" / CATALOG_DIR
    roster_files = ("plantillas_clasicas.csv", "selecciones_clasicas.csv")
    rosters: dict[str, dict[str, dict[str, str]]] = {}
    display_names: dict[str, str] = {}
    for filename in roster_files:
        target = catalogue_root / filename
        try:
            with target.open("r", encoding="utf-8-sig", newline="") as stream:
                for row in csv.DictReader(stream):
                    team_name = str(row.get("equipo", "")).strip()
                    player_name = str(row.get("jugador", "")).strip()
                    if team_name and player_name:
                        team_key = _norm(team_name)
                        rosters.setdefault(team_key, {})[_norm(player_name)] = row
                        display_names[team_key] = team_name
        except (OSError, csv.Error, UnicodeError):
            continue

    changed = 0
    seen: set[int] = set()
    for team in teams:
        if id(team) in seen:
            continue
        seen.add(id(team))
        exact_key = next((key for candidate in (getattr(team, "name", ""), getattr(team, "team_id", ""))
                          if (key := _norm(candidate)) in rosters), "")
        for player in getattr(team, "players", []):
            player_key = _norm(getattr(player, "name", ""))
            roster_key = exact_key
            if not roster_key:
                player_id = _stable_catalog_token(getattr(player, "player_id", ""))
                club_id = _stable_catalog_token(getattr(player, "club_id", ""))
                roster_key = next((key for key in rosters
                                   if player_id.startswith(
                                       f"archivo equipo {_stable_catalog_token(key)} "
                                   ) or player_id.startswith(
                                       f"classic club {_stable_catalog_token(key)} "
                                   ) or club_id == _stable_catalog_token(key)), "")
            if not roster_key:
                continue
            row = rosters[roster_key].get(player_key)
            if not row:
                continue
            reference = _historical_season_reference(display_names[roster_key])
            if reference is None:
                continue
            dob = str(row.get("fecha_nacimiento", "")).strip()
            age = _age_on_date(dob, reference)
            # One historical roster entry currently has no documented birth date.
            # Give it a neutral playable age without inventing a biography date.
            if not 16 <= age <= 45:
                age = 30
            # Keep real biography data, but use the roster-season age as the
            # starting career age so a 2003 player does not appear age 57 in 2026.
            if dob and not getattr(player, "birth_date", ""):
                player.birth_date = dob
            if dob and getattr(player, "birth_year", None) is None and dob[:4].isdigit():
                player.birth_year = int(dob[:4])
            # Do not reset a valid, already progressing career age on each load.
            if (16 <= getattr(player, "career_age", 0) <= 45
                    and 1900 <= getattr(player, "career_age_year", 0) <= 2200):
                continue
            player.career_age = age
            player.career_age_year = int(career_year)
            changed += 1
    return changed

def migrate_purchased_historical_ages(
    paths: AppPaths, teams: list[Any], *, career_year: int,
) -> int:
    """Repair playable ages for archive legends already signed into a career.

    The archive retains real dates of birth for biography, but a purchased historic
    card starts at its playable age in its reference season, not its age today.
    Current IDs are matched directly; legacy save IDs are matched by unique
    canonical catalogue name. Only legends are touched, and a valid career-age
    anchor is never reset when a season advances or a save is reopened.
    """
    archive_players = [
        player for player in purchased_historical_free_agent_players(paths, career_year=career_year)
        if 16 <= player.career_age <= 45
        and 1900 <= player.career_age_year <= 2200
    ]
    acquired = {player.player_id: player for player in archive_players if player.player_id}
    # Beta 1.0.60 saves used two older ID namespaces (archivo-libre-* and
    # archivo-adquirido-*). Resolve those legacy saves by the unique canonical
    # catalogue name as a fallback; the current archive builder deduplicates names.
    acquired_by_name = {_norm(player.name): player for player in archive_players}
    changed = 0
    seen: set[int] = set()
    for team in teams:
        if id(team) in seen:
            continue
        seen.add(id(team))
        for player in getattr(team, "players", []):
            if not getattr(player, "is_legend", False):
                continue
            player_id = str(getattr(player, "player_id", "") or "")
            source = acquired.get(player_id)
            if source is None:
                source = acquired_by_name.get(_norm(getattr(player, "name", "")))
            if source is None:
                continue
            if (16 <= int(getattr(player, "career_age", 0) or 0) <= 45
                    and 1900 <= int(getattr(player, "career_age_year", 0) or 0) <= 2200):
                continue
            player.career_age = int(source.career_age)
            player.career_age_year = int(career_year)
            changed += 1
    return changed


def _default_state() -> dict[str, Any]:
    return {
        "version": 14, "points": 0, "unlocked_teams": [],
        "purchased_players": {}, "purchased_free_legends": [],
        "claimed_achievements": [], "goalkeeper_clean_sheet_records": {},
        "goalkeeper_clean_sheet_matches": [],
        "match_awards": [], "awards": [], "unlock_history": [],
    }


def load_historical_state(paths: AppPaths) -> dict[str, Any]:
    path = paths.saves_dir / STATE_NAME
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return _default_state()
    if not isinstance(raw, dict):
        return _default_state()
    state = _default_state()
    # Preserve fields written by previous beta profiles (achievements, free legends,
    # cosmetics and career references) even though this integration stage does not
    # modify those systems yet. Never discard a newer profile field on load/save.
    for key, value in raw.items():
        if key not in state and key != "version":
            state[key] = value
    try:
        state["points"] = max(0, int(raw.get("points", 0)))
    except (ValueError, TypeError, OverflowError):
        state["points"] = 0
    for key in ("unlocked_teams", "match_awards", "awards", "unlock_history"):
        val = raw.get(key, [])
        if isinstance(val, list):
            state[key] = val[-5000:] if key == "match_awards" else val[-500:]
    purchased = raw.get("purchased_players", {})
    if isinstance(purchased, dict):
        state["purchased_players"] = {
            _norm(team): sorted({_norm(player) for player in players if str(player).strip()})
            for team, players in purchased.items()
            if isinstance(players, list)
        }
    state["unlocked_teams"] = sorted({_norm(x) for x in state["unlocked_teams"] if str(x).strip()})
    for key in ("purchased_free_legends", "claimed_achievements", "goalkeeper_clean_sheet_matches"):
        values = raw.get(key, [])
        if isinstance(values, list):
            state[key] = sorted({str(value).strip() for value in values if isinstance(value, str) and value.strip()})
    keeper_records = raw.get("goalkeeper_clean_sheet_records", {})
    if isinstance(keeper_records, dict):
        state["goalkeeper_clean_sheet_records"] = {
            str(key): {"player": str(item.get("player", key)), "team": str(item.get("team", "")),
                       "count": max(0, int(item.get("count", 0) or 0))}
            for key, item in keeper_records.items() if isinstance(item, dict)
        }
    state["version"] = 14
    return state


def save_historical_state(paths: AppPaths, state: dict[str, Any]) -> None:
    paths.saves_dir.mkdir(parents=True, exist_ok=True)
    path = paths.saves_dir / STATE_NAME
    temp = path.with_suffix(path.suffix + ".tmp")
    payload = _default_state()
    payload.update(state)
    payload["version"] = 14
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def _team_roster_groups(path: Path) -> dict[str, set[str]]:
    grouped: dict[str, set[str]] = {}
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                team = str(row.get("equipo", "")).strip()
                player = str(row.get("jugador", "")).strip()
                if team and player:
                    grouped.setdefault(team, set()).add(player)
    except (OSError, csv.Error, UnicodeError):
        return {}
    return grouped


def historical_team_catalog(paths: AppPaths) -> list[dict[str, Any]]:
    root = paths.data_dir / "catalogos" / CATALOG_DIR
    entries: list[dict[str, Any]] = []
    for kind, filename in (("seleccion", "selecciones_clasicas.csv"), ("club", "plantillas_clasicas.csv")):
        grouped = _team_roster_groups(root / filename)
        for name, players in grouped.items():
            team_id = _norm(name)
            if team_id in REMOVED_TEAMS:
                continue
            entries.append({
                "id": team_id, "name": name, "kind": kind,
                "owner": _owner(name), "year": _year(name), "player_count": len(players),
            })
    return sorted(entries, key=lambda x: (x["kind"], x["owner"], x["year"], x["name"]))


def historical_shop_catalog(paths: AppPaths, *, team_name: str | None = None, kind: str | None = None) -> list[dict[str, Any]]:
    target = paths.data_dir / "catalogos" / PLAYER_CATALOG
    result: list[dict[str, Any]] = []
    try:
        with target.open("r", encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                row_kind = str(row.get("tipo_equipo", "")).strip().casefold()
                name = str(row.get("equipo", "")).strip()
                player = str(row.get("jugador", "")).strip()
                if row_kind not in ("club", "seleccion") or not name or not player:
                    continue
                if kind and row_kind != kind:
                    continue
                if team_name and _norm(name) != _norm(team_name):
                    continue
                try:
                    cost = max(0, int(row.get("coste_puntos", 0) or 0))
                except (ValueError, TypeError, OverflowError):
                    continue
                result.append({
                    "kind": row_kind, "team": name, "team_id": _norm(name),
                    "player": player, "player_id": _norm(player), "cost": cost,
                    "mode": str(row.get("modo_obtencion", "compra") or "compra").strip().casefold(),
                    "achievement_id": str(row.get("id_logro", "")).strip(),
                    "role": str(row.get("puesto", "")).strip().upper(),
                    "position": str(row.get("posicion", "")).strip().upper(),
                    "gate_only": str(row.get("requiere_desbloquear_equipo", "")).strip() == "1",
                    "explanation": str(row.get("explicacion_obtencion", "")).strip(),
                    "catalog_id": str(row.get("id_leyenda", "")).strip(),
                    "nationality": str(row.get("nacionalidad", "")).strip(),
                    "birth_date": str(row.get("fecha_nacimiento", "")).strip(),
                    "birth_date_source": str(row.get("estado_fecha_nacimiento", "pending")).strip(),
                    "overall": max(40, min(99, int(row.get("media", 70) or 70))),
                    "career": str(row.get("trayectoria", "")).strip(),
                    "playable_age": max(0, int(row.get("edad_jugable", 0) or 0)),
                })
    except (OSError, csv.Error, UnicodeError):
        return []
    return sorted(result, key=lambda x: (x["team"], x["player"]))



def free_historical_legend_catalog(paths: AppPaths) -> list[dict[str, Any]]:
    """Point-purchasable free legends, excluding team and achievement duplicates."""
    source = paths.data_dir / "catalogos" / PLAYER_CATALOG
    team_names = {_norm(row["player"]) for row in historical_shop_catalog(paths)}
    achievement_names = {_norm(row["player"]) for row in achievement_reward_legend_catalog(paths)}
    result: list[dict[str, Any]] = []
    try:
        with source.open("r", encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                if _norm(row.get("tipo_equipo")) != "libre" or _norm(row.get("modo_obtencion", "compra")) != "compra":
                    continue
                player = str(row.get("jugador", "")).strip()
                legend_id = str(row.get("id_leyenda", "")).strip()
                if not player or not legend_id or _norm(player) in team_names or _norm(player) in achievement_names:
                    continue
                try:
                    cost = max(0, int(row.get("coste_puntos", 0) or 0))
                    overall = max(40, min(99, int(row.get("media", 70) or 70)))
                    age = max(0, int(row.get("edad_jugable", 0) or 0))
                except (ValueError, TypeError, OverflowError):
                    continue
                if cost <= 0:
                    continue
                result.append({
                    "id": _norm(legend_id), "player_id": _norm(legend_id), "player": player,
                    "cost": cost, "position": str(row.get("posicion", "DEL")).strip().upper(),
                    "role": str(row.get("puesto", "")).strip().upper(),
                    "nationality": str(row.get("nacionalidad", "")).strip(),
                    "birth_date": str(row.get("fecha_nacimiento", "")).strip(),
                    "birth_date_source": str(row.get("estado_fecha_nacimiento", "pending")).strip(),
                    "overall": overall, "career_age": age,
                    "career": str(row.get("trayectoria", "")).strip(),
                    "explanation": str(row.get("explicacion_obtencion", "")).strip(),
                })
    except (OSError, csv.Error, UnicodeError):
        return []
    return sorted(result, key=lambda item: (item["nationality"].casefold(), item["player"].casefold()))


def achievement_reward_legend_catalog(paths: AppPaths) -> list[dict[str, Any]]:
    """Legend cards granted by career achievements; they are never point purchases."""
    source = paths.data_dir / "catalogos" / PLAYER_CATALOG
    result: list[dict[str, Any]] = []
    try:
        with source.open("r", encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                if _norm(row.get("modo_obtencion")) != "logro":
                    continue
                player = str(row.get("jugador", "")).strip()
                legend_id = str(row.get("id_leyenda", "")).strip() or _norm(player)
                achievement_id = str(row.get("id_logro", "")).strip()
                if not player or not legend_id or not achievement_id:
                    continue
                try:
                    overall = max(40, min(99, int(row.get("media", 70) or 70)))
                    age = max(0, int(row.get("edad_jugable", 0) or 0))
                except (ValueError, TypeError, OverflowError):
                    overall, age = 70, 0
                result.append({
                    "id": _norm(legend_id), "player_id": _norm(legend_id), "player": player,
                    "achievement_id": achievement_id,
                    "position": str(row.get("posicion", "DEL")).strip().upper(),
                    "role": str(row.get("puesto", "")).strip().upper(),
                    "nationality": str(row.get("nacionalidad", "")).strip(),
                    "birth_date": str(row.get("fecha_nacimiento", "")).strip(),
                    "birth_date_source": str(row.get("estado_fecha_nacimiento", "pending")).strip(),
                    "overall": overall, "career_age": age,
                    "career": str(row.get("trayectoria", "")).strip(),
                    "explanation": str(row.get("explicacion_obtencion", "")).strip(),
                })
    except (OSError, csv.Error, UnicodeError):
        return []
    return sorted(result, key=lambda item: (item["nationality"].casefold(), item["player"].casefold()))


def historical_achievement_status(paths: AppPaths, state: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Evaluate every achievement referenced by the historical legend catalogue.

    The three special roster rewards (Ecuador, Colombia and Borussia Dortmund) are
    included here as well as the general gallery rewards. This keeps the store,
    archive browser and automatic reward grant in agreement.
    """
    if state is None:
        state = load_historical_state(paths)
    matches = state.get("match_awards", [])
    wins = [row for row in matches if row.get("outcome") == "victoria"]
    awards = state.get("awards", [])
    team_catalog = historical_team_catalog(paths)
    europe = ("champions league", "liga de campeones", "uefa champions", "europa league", "uefa cup", "copa de europa", "conference league")
    international = ("mundial", "world cup", "copa america", "copa américa", "euro", "european championship", "nations league", "copa oro", "gold cup", "africa cup", "afcon", "asian cup")

    def count_wins(owner: str, terms: tuple[str, ...], kind: str | None = None) -> int:
        return sum(
            1 for row in wins
            if _owner_matches(str(row.get("team", "")), owner)
            and (kind is None or _match_kind(row, team_catalog) == kind)
            and any(_norm(term) in _norm(row.get("competition", "")) for term in terms)
        )

    def count_titles(owner: str, terms: tuple[str, ...], kind: str | None = None) -> int:
        return len({
            str(row.get("award_key", "")) for row in awards
            if _owner_matches(str(row.get("champion", "")), owner)
            and (kind is None or _match_kind({"team": row.get("champion", ""), "kind": row.get("kind", "")}, team_catalog) == kind)
            and any(_norm(term) in _norm(row.get("competition", "")) for term in terms)
            and str(row.get("award_key", "")).strip()
        })

    clean_sheets = sum(
        max(0, int(row.get("count", 0) or 0))
        for row in state.get("goalkeeper_clean_sheet_records", {}).values()
        if isinstance(row, dict)
    )
    keeper_best = max((
        int(row.get("count", 0) or 0)
        for row in state.get("goalkeeper_clean_sheet_records", {}).values()
        if isinstance(row, dict)
    ), default=0)

    definitions: list[tuple[str, str, int, int, str]] = [
        ("muro-impenetrable-yashin", "El muro impenetrable", keeper_best, 5,
         "Consigue cinco porterías a cero con el mismo guardameta en partidos oficiales. Las porterías de varios porteros no se suman entre sí."),
        ("cinco-copas-di-stefano", "El rey de Europa",
         count_titles("Real Madrid", ("champions", "copa de europa", "liga de campeones"), "club"), 5,
         "Gana cinco títulos europeos distintos con Real Madrid. Cada título debe tener un registro de campeonato diferente."),
        ("capitan-romano-totti", "El capitán eterno", count_titles("AS Roma", ("serie a",), "club"), 3,
         "Gana tres títulos de Serie A dirigiendo a AS Roma."),
        ("pantera-negra-eusebio", "La Pantera Negra", count_wins("Benfica", europe, "club"), 10,
         "Consigue diez victorias oficiales con Benfica en competiciones europeas de clubes, como Champions League, Europa League o Copa de Europa."),
        ("signore-della-difesa-scirea", "El señor de la defensa", count_wins("Juventus", ("serie a",), "club"), 10,
         "Consigue diez victorias oficiales con Juventus en partidos de Serie A."),
        ("galeria-cinco-equipos", "Colección de cinco equipos", len(set(state.get("unlocked_teams", []))), 5,
         "Desbloquea cinco plantillas históricas diferentes de clubes o selecciones."),
        ("galeria-diez-victorias-europa", "Diez victorias europeas",
         sum(1 for row in wins if _match_kind(row, team_catalog) == "club"
             and any(_norm(term) in _norm(row.get("competition", "")) for term in europe)), 10,
         "Consigue diez victorias oficiales con clubes en competiciones europeas, como Champions League, Europa League, UEFA Cup o Copa de Europa. Los partidos de selecciones no cuentan."),
        ("galeria-diez-victorias-internacionales", "Diez victorias internacionales",
         sum(1 for row in wins if _match_kind(row, team_catalog) == "seleccion"
             and any(_norm(term) in _norm(row.get("competition", "")) for term in international)), 10,
         "Consigue diez victorias oficiales con selecciones en torneos internacionales, como Mundial, Copa América, Eurocopa, Liga de Naciones o copas continentales. Los partidos de clubes no cuentan."),
        ("galeria-cinco-porterias", "La portería impenetrable", clean_sheets, 12,
         "Acumula doce porterías a cero con tus guardametas. Se suman los registros de todos tus porteros."),
        ("galeria-tres-titulos", "Coleccionista de títulos",
         len({str(row.get("award_key", "")) for row in awards if row.get("award_key")}), 3,
         "Gana tres títulos oficiales diferentes. No se cuenta dos veces el mismo campeonato."),
    ]

    # Additional legend-unlock achievements introduced in 0.29.8.
    europe_wins = sum(
        1 for row in wins
        if _match_kind(row, team_catalog) == "club"
        and any(_norm(term) in _norm(row.get("competition", "")) for term in europe)
    )
    international_wins = sum(
        1 for row in wins
        if _match_kind(row, team_catalog) == "seleccion"
        and any(_norm(term) in _norm(row.get("competition", "")) for term in international)
    )
    distinct_titles = len({str(row.get("award_key", "")) for row in awards if row.get("award_key")})
    unlocked_team_count = len(set(state.get("unlocked_teams", [])))
    definitions.extend([
        ("galeria-veinte-victorias-europa", "Veinte victorias europeas", europe_wins, 20,
         "Consigue veinte victorias oficiales con clubes en competiciones europeas. Los partidos de selecciones no cuentan."),
        ("galeria-treinta-victorias-europa", "Treinta victorias europeas", europe_wins, 30,
         "Consigue treinta victorias oficiales con clubes en competiciones europeas. Los partidos de selecciones no cuentan."),
        ("galeria-veinte-victorias-selecciones", "Veinte victorias internacionales", international_wins, 20,
         "Consigue veinte victorias oficiales con selecciones en torneos internacionales. Los partidos de clubes no cuentan."),
        ("galeria-treinta-victorias-selecciones", "Treinta victorias internacionales", international_wins, 30,
         "Consigue treinta victorias oficiales con selecciones en torneos internacionales. Los partidos de clubes no cuentan."),
        ("galeria-cinco-titulos", "Cinco títulos distintos", distinct_titles, 5,
         "Gana cinco títulos oficiales diferentes. Cada campeonato debe tener un registro único."),
        ("galeria-ocho-titulos", "Ocho títulos distintos", distinct_titles, 8,
         "Gana ocho títulos oficiales diferentes. Cada campeonato debe tener un registro único."),
        ("galeria-doce-titulos", "Doce títulos distintos", distinct_titles, 12,
         "Gana doce títulos oficiales diferentes. Cada campeonato debe tener un registro único."),
        ("galeria-diez-equipos-historicos", "Diez equipos históricos", unlocked_team_count, 10,
         "Desbloquea diez plantillas históricas distintas de clubes o selecciones."),
        ("galeria-quince-equipos-historicos", "Quince equipos históricos", unlocked_team_count, 15,
         "Desbloquea quince plantillas históricas distintas de clubes o selecciones."),
        ("galeria-veinte-porterias", "Veinte porterías a cero", clean_sheets, 20,
         "Acumula veinte porterías a cero con tus guardametas. Se suman los registros de todos tus porteros."),
    ])

    special_names = {
        "ecuador-primer-mundial": "La Tri hace historia",
        "colombia-generacion-dorada": "La generación dorada colombiana",
        "dortmund-campeon-europa": "El Borussia conquista Europa",
    }
    special_descriptions = {
        "ecuador-primer-mundial": (
            "Consigue tres victorias oficiales con Ecuador en competiciones cuyo nombre incluya "
            "Mundial, Copa América, eliminatorias o Internacional; como alternativa, gana con "
            "Ecuador un título de Mundial, World Cup o Copa América. La recompensa se concede "
            "automáticamente y desbloquea Ecuador clásico 2002 junto con Álex Aguinaga."
        ),
        "colombia-generacion-dorada": (
            "Consigue cuatro victorias oficiales con Colombia en competiciones cuyo nombre incluya "
            "Mundial, Copa América, eliminatorias o Internacional; como alternativa, gana con "
            "Colombia un título de Mundial, World Cup o Copa América. La recompensa se concede "
            "automáticamente y desbloquea Colombia clásica 1990 junto con Carlos Valderrama."
        ),
        "dortmund-campeon-europa": (
            "Consigue tres victorias oficiales con Borussia Dortmund en Champions League, Liga de "
            "Campeones o UEFA Champions; como alternativa, gana uno de esos campeonatos. La "
            "recompensa se concede automáticamente y desbloquea el Borussia Dortmund clásico "
            "Champions 1996-97 junto con Matthias Sammer."
        ),
    }
    for rule in SPECIAL_RULES:
        achievement_id = str(rule["achievement"])
        win_count = count_wins(rule["owner"], rule["terms"], rule["kind"])
        title_count = count_titles(rule["owner"], rule["title_terms"], rule["kind"])
        target = int(rule["wins"])
        # Winning the listed championship is an alternative route and completes
        # the displayed progress bar, while ordinary progress counts qualifying wins.
        progress = target if title_count else min(target, win_count)
        definitions.append((achievement_id, special_names[achievement_id], progress, target,
                            special_descriptions[achievement_id]))

    claimed = set(state.get("claimed_achievements", []))
    return [
        {"id": key, "name": name, "progress": min(progress, target), "target": target,
         "completed": progress >= target, "claimed": key in claimed, "description": desc}
        for key, name, progress, target, desc in definitions
    ]


def claim_ready_achievement_rewards(paths: AppPaths, state: dict[str, Any]) -> list[str]:
    completed = {item["id"] for item in historical_achievement_status(paths, state) if item["completed"]}
    claimed = state.setdefault("claimed_achievements", [])
    owned = state.setdefault("purchased_free_legends", [])
    newly: list[str] = []
    reward_catalog = achievement_reward_legend_catalog(paths)
    for achievement_id in sorted(completed):
        rewards = [row for row in reward_catalog if row["achievement_id"] == achievement_id]
        if not rewards:
            continue
        if achievement_id not in claimed:
            claimed.append(achievement_id)
        # Backfill rewards for older profiles where a special achievement was
        # already completed but its reward ID was not present in the old catalogue.
        for reward in rewards:
            if reward["player_id"] not in owned:
                owned.append(reward["player_id"])
                newly.append(reward["player"])
    claimed.sort()
    owned.sort()
    return newly


def refresh_completed_achievement_rewards(paths: AppPaths) -> list[str]:
    """Idempotently grant any completed but not yet recorded achievement rewards."""
    state = load_historical_state(paths)
    claimed_before = set(state.get("claimed_achievements", []))
    owned_before = set(state.get("purchased_free_legends", []))
    newly = claim_ready_achievement_rewards(paths, state)
    # Persist both the reward and the claim marker. Older profiles may already
    # contain a reward ID but not its claimed_achievements entry; checking only
    # `newly` would leave that repair unsaved on disk.
    if (claimed_before != set(state.get("claimed_achievements", []))
            or owned_before != set(state.get("purchased_free_legends", []))):
        save_historical_state(paths, state)
    return newly


def purchase_free_historical_legend(paths: AppPaths, legend_id: str) -> tuple[bool, str]:
    state = load_historical_state(paths)
    item = next((row for row in free_historical_legend_catalog(paths) if row["player_id"] == _norm(legend_id)), None)
    if item is None:
        return False, "La leyenda libre no existe en el catálogo."
    owned = state.setdefault("purchased_free_legends", [])
    if item["player_id"] in owned:
        return False, f"{item['player']} ya está adquirida y disponible como agente libre."
    cost = int(item["cost"])
    points = int(state.get("points", 0))
    if points < cost:
        return False, f"Necesitas {cost} puntos. Te faltan {cost - points}."
    state["points"] = points - cost
    owned.append(item["player_id"])
    owned.sort()
    bonus = claim_ready_achievement_rewards(paths, state)
    save_historical_state(paths, state)
    message = f"Has adquirido a {item['player']} por {cost} puntos. Saldo: {state['points']} puntos. Ya podrá aparecer como agente libre en Carrera Mundial DT."
    if bonus:
        message += " Nuevas recompensas: " + ", ".join(bonus) + "."
    return True, message


def purchased_historical_free_agent_players(paths: AppPaths, *, career_year: int = 2026) -> list[Player]:
    """Build unique, acquired archive legends as career-market free agents."""
    from audiofutbol.data.legacy_archive import load_legacy_archive
    state = load_historical_state(paths)
    owned_ids = set(state.get("purchased_free_legends", []))
    team_owned = state.get("purchased_players", {})
    team_catalog = historical_shop_catalog(paths)
    rows = load_legacy_archive(paths)
    by_name = {_norm(row.get("jugador")): row for row in rows}
    acquired: list[tuple[dict[str, Any], str]] = []
    for item in free_historical_legend_catalog(paths) + achievement_reward_legend_catalog(paths):
        if item["player_id"] in owned_ids:
            acquired.append((item, f"archivo-{item['player_id']}"))
    for item in team_catalog:
        team_id = item["team_id"]
        if item["gate_only"] and item.get("catalog_id") in owned_ids:
            acquired.append((item, f"archivo-{item['catalog_id']}"))
        elif item["player_id"] in set(team_owned.get(team_id, [])):
            acquired.append((item, f"archivo-equipo-{team_id.replace(' ', '-')}-{item['player_id'].replace(' ', '-')}"))
    result: list[Player] = []
    seen: set[str] = set()
    for item, player_id in acquired:
        player = str(item["player"])
        key = _norm(player)
        if not key or key in seen:
            continue
        seen.add(key)
        row = by_name.get(key, {})
        position = str(item.get("position") or row.get("posicion") or "MED").upper()
        if position not in {"POR", "DEF", "MED", "DEL"}:
            continue
        try:
            overall = int(item.get("overall") or row.get("media") or 70)
        except (ValueError, TypeError):
            overall = 70
        birth_date = str(item.get("birth_date") or row.get("fecha_nacimiento") or "")
        birth_year = int(birth_date[:4]) if len(birth_date) >= 4 and birth_date[:4].isdigit() else None
        playable_age = _legend_playable_age(item, row, career_year)
        result.append(Player(
            name=player, position=position, overall=max(40, min(99, overall)),
            puesto=str(item.get("role") or row.get("puesto") or ""),
            birth_year=birth_year, player_id=player_id, nationality=str(item.get("nationality") or row.get("nacionalidad") or ""),
            birth_date=birth_date, birth_date_source=str(item.get("birth_date_source") or row.get("estado_fecha_nacimiento") or "pending"),
            is_legend=True, retirement_age=42, career_age=playable_age, career_age_year=career_year,
        ))
    return sorted(result, key=lambda player: (player.name.casefold(), player.player_id))


def award_goalkeeper_clean_sheet(paths: AppPaths, team_name: str, goalkeeper: Player, *, match_key: str) -> str:
    key = str(match_key or "").strip()
    identity = str(goalkeeper.player_id or _norm(goalkeeper.name)).strip()
    if not key or not identity:
        return ""
    state = load_historical_state(paths)
    unique = f"{key}:{identity}"
    recorded = state.setdefault("goalkeeper_clean_sheet_matches", [])
    if unique in recorded:
        return ""
    recorded.append(unique)
    records = state.setdefault("goalkeeper_clean_sheet_records", {})
    record = records.setdefault(identity, {"player": goalkeeper.name, "team": team_name, "count": 0})
    record["player"], record["team"] = goalkeeper.name, team_name
    record["count"] = int(record.get("count", 0)) + 1
    rewards = claim_ready_achievement_rewards(paths, state)
    save_historical_state(paths, state)
    messages = []
    if record["count"] == 5 and "muro-impenetrable-yashin" in state.get("claimed_achievements", []):
        messages.append("Logro conseguido: cinco porterías a cero con el mismo guardameta. Lev Yashin está disponible como leyenda libre.")
    if rewards:
        messages.append("Nuevas leyendas por logros: " + ", ".join(rewards) + ".")
    return " ".join(messages)

def _match_kind(row: dict[str, Any], catalog: list[dict[str, Any]]) -> str:
    explicit = str(row.get("kind", "")).strip().casefold()
    if explicit in ("club", "seleccion"):
        return explicit
    team_name = str(row.get("team", ""))
    for item in catalog:
        if _owner_matches(team_name, item["owner"]):
            return str(item["kind"])
    return ""


def historical_unlock_progress(paths: AppPaths, state: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    if state is None:
        state = load_historical_state(paths)
    catalog = historical_team_catalog(paths)
    unlocked = set(state.get("unlocked_teams", []))
    special_ids = {_norm(rule["team"]) for rule in SPECIAL_RULES}
    match_catalog = catalog
    result: list[dict[str, Any]] = []
    for rule in SPECIAL_RULES:
        tid = _norm(rule["team"])
        if tid in unlocked or tid not in {x["id"] for x in catalog}:
            continue
        wins = sum(
            1 for row in state.get("match_awards", [])
            if row.get("outcome") == "victoria" and _match_kind(row, match_catalog) == rule["kind"]
            and _owner_matches(str(row.get("team", "")), rule["owner"])
            and any(_norm(term) in _norm(row.get("competition", "")) for term in rule["terms"])
        )
        result.append({
            "kind": rule["kind"], "owner": rule["owner"], "next_team": rule["team"],
            "wins": wins, "target_wins": rule["wins"], "remaining_wins": max(0, rule["wins"] - wins),
            "special": True,
            "route_text": f"{rule['wins']} victorias oficiales en las competiciones indicadas o ganar uno de los campeonatos habilitados.",
        })
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for item in catalog:
        if item["id"] in special_ids:
            continue
        grouped.setdefault((item["kind"], item["owner"]), []).append(item)
    for (kind, owner), teams in sorted(grouped.items()):
        teams.sort(key=lambda x: (x["year"], x["name"]))
        next_team = next((x for x in teams if x["id"] not in unlocked), None)
        if next_team is None:
            continue
        wins = sum(
            1 for row in state.get("match_awards", [])
            if row.get("outcome") == "victoria" and _match_kind(row, match_catalog) == kind
            and _owner_matches(str(row.get("team", "")), owner)
        )
        count = sum(1 for item in teams if item["id"] in unlocked)
        target = 10 * (count + 1)
        result.append({
            "kind": kind, "owner": owner, "next_team": next_team["name"],
            "wins": wins, "target_wins": target, "remaining_wins": max(0, target - wins),
            "special": False,
            "route_text": f"Gana un campeonato con {owner} o acumula {target} victorias oficiales. Las plantillas se abren por orden cronológico.",
        })
    return result


def _grant_team(state: dict[str, Any], item: dict[str, Any], route: str, *, reward_player: str = "") -> str:
    tid = item["id"]
    if tid in set(state.get("unlocked_teams", [])):
        return ""
    state.setdefault("unlocked_teams", []).append(tid)
    state["unlocked_teams"] = sorted(set(state["unlocked_teams"]))
    state.setdefault("unlock_history", []).append({
        "team": item["name"], "kind": item["kind"], "owner": item["owner"],
        "route": route, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    })
    if reward_player:
        owned = state.setdefault("purchased_players", {}).setdefault(tid, [])
        pid = _norm(reward_player)
        if pid not in owned:
            owned.append(pid)
            owned.sort()
    return f"Desbloqueaste {item['name']} y su plantilla histórica."


def _try_special_match_unlock(paths: AppPaths, state: dict[str, Any]) -> str:
    team_catalog = historical_team_catalog(paths)
    catalog = {item["id"]: item for item in team_catalog}
    messages = []
    for rule in SPECIAL_RULES:
        tid = _norm(rule["team"])
        if tid in set(state.get("unlocked_teams", [])) or tid not in catalog:
            continue
        wins = sum(
            1 for row in state.get("match_awards", [])
            if row.get("outcome") == "victoria" and _match_kind(row, team_catalog) == rule["kind"]
            and _owner_matches(str(row.get("team", "")), rule["owner"])
            and any(_norm(term) in _norm(row.get("competition", "")) for term in rule["terms"])
        )
        if wins >= rule["wins"]:
            msg = _grant_team(state, catalog[tid], f"{rule['wins']} victorias oficiales", reward_player=rule["player"])
            if msg:
                messages.append(msg + f" Recompensa adicional: {rule['player']}.")
    return " ".join(messages)


def award_match_result(paths: AppPaths, team_name: str, goals_for: int, goals_against: int, *, match_key: str, competition: str, kind: str) -> str:
    key = str(match_key or "").strip()
    if not key:
        return "No se registraron puntos históricos porque el partido no tiene identificador."
    state = load_historical_state(paths)
    if any(row.get("match_key") == key for row in state.get("match_awards", [])):
        return "Este resultado ya fue registrado en el Archivo Histórico."
    gf, ga = max(0, int(goals_for)), max(0, int(goals_against))
    outcome = "victoria" if gf > ga else "empate" if gf == ga else "derrota"
    points = POINTS_PER_WIN if outcome == "victoria" else POINTS_PER_DRAW if outcome == "empate" else 0
    state["points"] = int(state.get("points", 0)) + points
    state.setdefault("match_awards", []).append({
        "match_key": key, "team": str(team_name), "kind": kind,
        "competition": str(competition), "goals_for": gf, "goals_against": ga,
        "outcome": outcome, "points": points,
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    })
    messages = []
    special = _try_special_match_unlock(paths, state)
    if special:
        messages.append(special)
    if outcome == "victoria":
        progress = next((row for row in historical_unlock_progress(paths, state)
                         if not row["special"] and row["kind"] == kind
                         and _owner_matches(team_name, row["owner"])
                         and row["wins"] >= row["target_wins"]), None)
        if progress:
            target = _norm(progress["next_team"])
            team_item = next((item for item in historical_team_catalog(paths) if item["id"] == target), None)
            if team_item:
                message = _grant_team(state, team_item, f"{progress['target_wins']} victorias oficiales")
                if message:
                    messages.append(message)
    achievement_rewards = claim_ready_achievement_rewards(paths, state)
    if achievement_rewards:
        messages.append("Leyendas obtenidas por logros: " + ", ".join(achievement_rewards) + ".")
    save_historical_state(paths, state)
    summary = (f"Archivo Histórico: {outcome}. +{points} puntos. Saldo: {state['points']} puntos."
               if points else f"Archivo Histórico: derrota. Sin puntos. Saldo: {state['points']} puntos.")
    return " ".join([summary, *messages])


def award_championship(paths: AppPaths, champion_name: str, competition: str, *, kind: str, award_key: str) -> str:
    if kind not in ("club", "seleccion"):
        return ""
    state = load_historical_state(paths)
    if any(row.get("award_key") == award_key for row in state.get("awards", [])):
        return "Este campeonato ya fue contabilizado en el Archivo Histórico."
    state["points"] = int(state.get("points", 0)) + POINTS_PER_TITLE
    state.setdefault("awards", []).append({
        "award_key": award_key, "champion": champion_name, "competition": competition,
        "kind": kind, "points": POINTS_PER_TITLE,
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    })
    catalog = historical_team_catalog(paths)
    unlocked = set(state.get("unlocked_teams", []))
    special_message = ""
    for rule in SPECIAL_RULES:
        if rule["kind"] != kind or not _owner_matches(champion_name, rule["owner"]):
            continue
        if not any(_norm(term) in _norm(competition) for term in rule["title_terms"]):
            continue
        special_team = next((item for item in catalog if item["id"] == _norm(rule["team"])), None)
        if special_team and special_team["id"] not in unlocked:
            special_message = _grant_team(state, special_team, f"campeón de {competition}", reward_player=rule["player"])
            if special_message:
                special_message += f" Recompensa adicional: {rule['player']}."
        break
    if not special_message:
        candidates = [item for item in catalog if item["kind"] == kind
                      and _owner_matches(champion_name, item["owner"])
                      and item["id"] not in unlocked
                      and item["id"] not in {_norm(rule["team"]) for rule in SPECIAL_RULES}]
        if candidates:
            candidates.sort(key=lambda x: (x["year"], x["name"]))
            special_message = _grant_team(state, candidates[0], f"campeón de {competition}")
    achievement_rewards = claim_ready_achievement_rewards(paths, state)
    if achievement_rewards:
        special_message += " Nuevas leyendas por logros: " + ", ".join(achievement_rewards) + "."
    save_historical_state(paths, state)
    return f"Archivo Histórico: +{POINTS_PER_TITLE} puntos por el título. Saldo: {state['points']} puntos. {special_message}".strip()


def purchase_historical_player(paths: AppPaths, team_name: str, player_name: str) -> tuple[bool, str]:
    state = load_historical_state(paths)
    team_id = _norm(team_name)
    item = next((row for row in historical_shop_catalog(paths, team_name=team_name)
                 if row["player_id"] == _norm(player_name)), None)
    if item is None:
        return False, "No se encontró esa leyenda en el catálogo oficial."
    if item["mode"] == "logro" or item["cost"] <= 0:
        return False, "Esta leyenda se obtiene mediante un logro; no se puede comprar con puntos."
    if team_id not in set(state.get("unlocked_teams", [])):
        return False, f"Primero debes desbloquear {team_name} para acceder a esta leyenda."
    owned = state.setdefault("purchased_players", {}).setdefault(team_id, [])
    if item["player_id"] in owned:
        return False, f"{player_name} ya está adquirido."
    cost = item["cost"]
    if int(state.get("points", 0)) < cost:
        return False, f"Necesitas {cost} puntos. Te faltan {cost - int(state.get('points', 0))}."
    state["points"] = int(state.get("points", 0)) - cost
    owned.append(item["player_id"])
    owned.sort()
    save_historical_state(paths, state)
    return True, f"Has adquirido a {player_name} por {cost} puntos históricos. Saldo: {state['points']} puntos."


def is_team_unlocked(paths: AppPaths, team_name: str) -> bool:
    return _norm(team_name) in set(load_historical_state(paths).get("unlocked_teams", []))


def points_balance(paths: AppPaths) -> int:
    return int(load_historical_state(paths).get("points", 0))
