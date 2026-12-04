"""Read-only historical football legend catalogue for AudioFútbol.

The catalogue is kept separate from active club and national-team rosters.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path
from typing import Any

from audiofutbol.domain.formations import ROLES, group_of, role_text
from audiofutbol.engine.paths import AppPaths

ARCHIVE_FILE = "ARCHIVO_HISTORICO_JUGADORES.csv"
ROLE_ALIASES = {"DFC": "CE"}
_REMOVED_TEAM_IDS = {
    "argentina clasico 2022",
    "barcelona clasico 2001-02",
    "real madrid clasico 2000-01",
    "real madrid clasico 2016-17",
}


def _team_key(value: str) -> str:
    import unicodedata

    normalized = unicodedata.normalize("NFKD", str(value or "").casefold())
    return " ".join("".join(ch for ch in normalized if not unicodedata.combining(ch)).split())


def load_legacy_archive(paths: AppPaths) -> list[dict[str, str]]:
    """Load and validate the historical legend catalogue without affecting rosters."""
    source = paths.data_dir / "catalogos" / ARCHIVE_FILE
    if not source.is_file():
        return []
    with source.open("r", encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))

    required = {"tipo_equipo", "equipo", "jugador", "posicion", "puesto"}
    if rows and not required.issubset(rows[0]):
        missing = ", ".join(sorted(required - set(rows[0])))
        raise ValueError(f"Faltan columnas en {ARCHIVE_FILE}: {missing}")

    output: list[dict[str, str]] = []
    for raw in rows:
        row = {str(key): str(value or "").strip() for key, value in raw.items() if key}
        name = row.get("jugador", "")
        if not name:
            continue
        base_position = row.get("posicion", "").upper()
        role = ROLE_ALIASES.get(row.get("puesto", "").upper(), row.get("puesto", "").upper())
        if role not in ROLES:
            raise ValueError(f"Puesto táctico no reconocido para {name}: {role or '(vacío)'}")
        if group_of(role) != base_position:
            raise ValueError(
                f"Puesto incompatible para {name}: {role} pertenece a {group_of(role)}, "
                f"pero el registro declara {base_position}"
            )
        row["puesto"] = role
        row["puesto_detallado"] = role_text(role)
        output.append(row)
    return output


def legacy_archive_categories(paths: AppPaths) -> list[dict[str, Any]]:
    """Return the four archive sections and their team/player counts."""
    rows = load_legacy_archive(paths)
    definitions = (
        ("seleccion", "Selecciones clásicas"),
        ("club", "Clubes clásicos"),
        ("libre", "Leyendas libres"),
        ("logro", "Recompensas de logros"),
    )
    result = []
    for key, label in definitions:
        selected = [row for row in rows if row.get("tipo_equipo", "").casefold() == key]
        if key == "club":
            selected = [row for row in selected if _team_key(row.get("equipo", "")) not in _REMOVED_TEAM_IDS]
        team_names = sorted({row.get("equipo", "") for row in selected if row.get("equipo")})
        result.append({"key": key, "label": label, "players": selected, "teams": team_names})
    return result


def legacy_team_lines(
    rows: list[dict[str, str]],
    achievement_status: dict[str, dict[str, Any]] | None = None,
) -> list[str]:
    """Format historical players and show concrete conditions for achievement rewards."""
    achievement_status = achievement_status or {}
    lines = []
    for row in sorted(rows, key=lambda item: item.get("jugador", "").casefold()):
        detail = row.get("puesto_detallado") or "posición no registrada"
        base = row.get("posicion", "")
        line = f"{row['jugador']}. Puesto: {detail}. Línea: {base}."
        nationality = row.get("nacionalidad", "")
        if nationality:
            line += f" Nacionalidad: {nationality}."
        cost = row.get("coste_puntos", "")
        if cost and cost.isdigit() and int(cost) > 0:
            line += f" Referencia de coste: {cost} puntos."
        explanation = row.get("explicacion_obtencion", "")
        achievement_id = row.get("id_logro", "").strip()
        status = achievement_status.get(achievement_id, {}) if achievement_id else {}
        if row.get("modo_obtencion", "").casefold() == "logro" or achievement_id:
            requirement = str(status.get("description") or explanation).strip()
            if requirement:
                line += f" Requisito para obtenerlo: {requirement}"
            if status:
                line += f" Progreso: {status.get('progress', 0)} de {status.get('target', 1)}."
        elif explanation:
            line += f" Condición registrada: {explanation}"
        lines.append(line)
    return lines or ["No hay futbolistas registrados en esta sección."]


def _club_history_names(value: str, nationalities: set[str] | None = None) -> list[str]:
    """Extract only explicit club names from the catalogue's trajectory text.

    Generic biography placeholders are intentionally excluded; unknown club
    histories must not be guessed and silently assigned to a real club.
    """
    import re

    text = str(value or "").strip()
    if not text or any(marker in _team_key(text) for marker in (
        "figura historica registrada", "datos biograficos", "trayectoria no verificada",
    )):
        return []
    text = text.split(";")[0]
    parts = re.split(r",|\s+y\s+|\s+&\s+|\s+and\s+", text, flags=re.IGNORECASE)
    excluded = {
        "seleccion", "selección", "inglaterra", "españa", "brasil", "alemania",
        "italia", "francia", "argentina", "portugal", "urss", "irlanda del norte",
    }
    excluded.update(_team_key(item) for item in (nationalities or set()))
    result: list[str] = []
    for raw in parts:
        item = raw.strip(" .;:-")
        norm = _team_key(item)
        if not norm or norm in excluded:
            continue
        if any(word in norm for word in (
            "seleccion", "campeon", "campeón", "balon de oro", "balón de oro",
            "capitan", "capitán", "defensor", "defensa central", "extremo",
            "mediapunta", "historico", "histórico", "otros clubes", "mundial",
        )):
            continue
        # Keep entries that look like a named club rather than narrative fragments.
        if len(item) >= 3 and not norm.startswith(("y ", "en ")):
            result.append(item)
    return sorted(set(result), key=str.casefold)


def legend_browse_groups(rows: list[dict[str, str]], by: str) -> list[dict[str, Any]]:
    """Group free/achievement legends by nationality or explicitly recorded clubs."""
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        if by == "pais":
            raw = row.get("nacionalidad", "").strip() or "Nacionalidad no registrada"
            names = [part.strip() for part in raw.split("/") if part.strip()]
        elif by == "club":
            nationality = {part.strip() for part in row.get("nacionalidad", "").split("/") if part.strip()}
            names = _club_history_names(row.get("trayectoria", ""), nationality)
            if not names:
                names = ["Sin trayectoria de clubes registrada"]
        else:
            raise ValueError("La agrupación debe ser 'pais' o 'club'.")
        for name in names:
            grouped.setdefault(name, []).append(row)
    return [
        {"name": name, "players": sorted(players, key=lambda item: item.get("jugador", "").casefold())}
        for name, players in sorted(grouped.items(), key=lambda item: item[0].casefold())
    ]
