"""Bridge completed official tournament and career results into the historical profile."""
from __future__ import annotations

import unicodedata
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from audiofutbol.scenes.base import GameContext

from audiofutbol.data.historical_progression import (
    award_championship, award_match_result, award_goalkeeper_clean_sheet, load_historical_state,
)


def _norm(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    return " ".join("".join(ch for ch in text if not unicodedata.combining(ch)).split())


def _profile_paths(ctx: Any) -> Any | None:
    """Return the profile paths when the caller provides a full game context.

    Lightweight UI/test contexts sometimes omit ``paths``. Historical rewards
    require persistent storage, so these contexts should safely skip the bridge
    rather than aborting an otherwise valid calendar simulation.
    """
    return getattr(ctx, "paths", None)


def same_team_identity(left: Any, right: Any) -> bool:
    """Compare team identity across recreated/deserialized competition objects."""
    if left is None or right is None:
        return False
    left_id = _norm(getattr(left, "team_id", ""))
    right_id = _norm(getattr(right, "team_id", ""))
    if left_id and right_id and left_id == right_id:
        return True
    left_name = _norm(getattr(left, "name", left))
    right_name = _norm(getattr(right, "name", right))
    return bool(left_name and left_name == right_name)


def _same_team_name(left: Any, right: Any) -> bool:
    return _norm(left) == _norm(right) and bool(_norm(left))


def award_new_user_matches(
    ctx: GameContext,
    tournament: Any,
    history_start: int,
    *,
    preview: bool = False,
) -> None:
    """Record only newly completed fixtures involving the user's own team."""
    paths = _profile_paths(ctx)
    if preview or paths is None:
        return
    user_team = getattr(tournament, "user_team", None)
    if user_team is None:
        return
    history = getattr(tournament, "history", [])
    campaign_id = str(getattr(tournament, "campaign_id", "") or "")
    unit = str(getattr(tournament, "UNIT_LABEL", "selección")).casefold()
    kind = "club" if unit in ("equipo", "club") else "seleccion"
    competition = str(getattr(tournament, "TITLE", "Competición"))
    prefix = campaign_id or f"free:{kind}:{_norm(competition)}:{_norm(user_team.name)}"
    for index, item in enumerate(history[history_start:], start=history_start):
        if len(item) < 5:
            continue
        _phase, home, away, home_goals, away_goals = item[:5]
        if same_team_identity(home, user_team):
            goals_for, goals_against = int(home_goals), int(away_goals)
        elif same_team_identity(away, user_team):
            goals_for, goals_against = int(away_goals), int(home_goals)
        else:
            continue
        match_key = f"{prefix}:{index}"
        message = award_match_result(
            paths, user_team.name, goals_for, goals_against,
            match_key=match_key, competition=competition, kind=kind,
        )
        if message:
            ctx.ui.speak(message)
        if goals_against == 0:
            lineup = getattr(user_team, "lineup", None)
            players = lineup() if callable(lineup) else getattr(user_team, "players", [])
            goalkeeper = next((player for player in players if getattr(player, "position", "") == "POR"), None)
            if goalkeeper is not None:
                reward = award_goalkeeper_clean_sheet(
                    paths, user_team.name, goalkeeper, match_key=match_key
                )
                if reward:
                    ctx.ui.speak(reward)


def award_user_championship(ctx: GameContext, tournament: Any, champion: Any, *, preview: bool = False) -> None:
    """Award free-mode championship points even if champion is a copied Team instance."""
    paths = _profile_paths(ctx)
    user_team = getattr(tournament, "user_team", None)
    if preview or paths is None or not same_team_identity(champion, user_team):
        return
    unit = str(getattr(tournament, "UNIT_LABEL", "selección")).casefold()
    kind = "club" if unit in ("equipo", "club") else "seleccion"
    competition = str(getattr(tournament, "TITLE", "Campeonato"))
    campaign_id = str(getattr(tournament, "campaign_id", "") or "")
    if not campaign_id:
        campaign_id = f"free:{kind}:{_norm(competition)}:{_norm(champion.name)}"
    message = award_championship(
        paths, champion.name, competition, kind=kind, award_key=campaign_id,
    )
    if message:
        ctx.ui.speak(message)


def award_new_world_career_matches(ctx: GameContext, career: Any, known_keys: set[str]) -> set[str]:
    """Award progression for newly recorded user-managed WorldCareer fixtures."""
    history = getattr(getattr(career, "management", None), "match_history", [])
    updated = set(known_keys)
    paths = _profile_paths(ctx)
    if paths is None:
        return updated
    for row in history:
        key = str(row.get("match_key", "")).strip()
        if not key or key in updated:
            continue
        updated.add(key)
        managed = str(career.managed)
        if _same_team_name(row.get("home_team"), managed):
            goals_for, goals_against = int(row.get("score_home", 0)), int(row.get("score_away", 0))
        elif _same_team_name(row.get("away_team"), managed):
            goals_for, goals_against = int(row.get("score_away", 0)), int(row.get("score_home", 0))
        else:
            continue
        match_key = f"world-career:{key}"
        message = award_match_result(
            paths, managed, goals_for, goals_against,
            match_key=match_key, competition=str(row.get("competition", "Carrera Mundial DT")),
            kind="club",
        )
        if message:
            ctx.ui.speak(message)
        if goals_against == 0:
            team = getattr(career, "clubs", {}).get(managed)
            if team is not None:
                lineup = getattr(team, "lineup", None)
                players = lineup() if callable(lineup) else getattr(team, "players", [])
                goalkeeper = next((player for player in players if getattr(player, "position", "") == "POR"), None)
                if goalkeeper is not None:
                    reward = award_goalkeeper_clean_sheet(
                        paths, managed, goalkeeper, match_key=match_key
                    )
                    if reward:
                        ctx.ui.speak(reward)
    return updated


def _brazil_career_key(career: Any, draw_key: str, index: int) -> str:
    return f"brazil-career:{int(getattr(career, 'year', 0) or 0)}:{draw_key}:{index}"


def career_match_keys(career: Any) -> set[str]:
    """Build stable keys for results already present when a career screen opens."""
    management = getattr(career, "management", None)
    if management is not None and hasattr(management, "match_history"):
        return {str(row.get("match_key", "")).strip() for row in management.match_history
                if str(row.get("match_key", "")).strip()}
    keys: set[str] = set()
    year = int(getattr(career, "year", 0) or 0)
    for key, draw in getattr(career, "draws", {}).items():
        draw_key = str(getattr(draw, "KEY", key))
        keys.update(_brazil_career_key(career, draw_key, index)
                    for index, row in enumerate(getattr(draw, "history", [])) if len(row) >= 5)
    return keys


def award_new_brazil_career_matches(ctx: GameContext, career: Any, known_keys: set[str]) -> set[str]:
    """Award match points for every BrazilianCareer competition involving its managed club."""
    updated = set(known_keys)
    paths = _profile_paths(ctx)
    if paths is None:
        return updated
    managed = str(getattr(career, "managed", ""))
    for map_key, draw in getattr(career, "draws", {}).items():
        draw_key = str(getattr(draw, "KEY", map_key))
        title = str(getattr(draw, "TITLE", draw_key))
        history = getattr(draw, "history", [])
        for index, item in enumerate(history):
            if len(item) < 5:
                continue
            key = _brazil_career_key(career, draw_key, index)
            if key in updated:
                continue
            updated.add(key)
            _phase, home, away, home_goals, away_goals = item[:5]
            if _same_team_name(getattr(home, "name", home), managed):
                goals_for, goals_against = int(home_goals), int(away_goals)
            elif _same_team_name(getattr(away, "name", away), managed):
                goals_for, goals_against = int(away_goals), int(home_goals)
            else:
                continue
            message = award_match_result(
                paths, managed, goals_for, goals_against, match_key=key,
                competition=title, kind="club",
            )
            if message:
                ctx.ui.speak(message)
            if goals_against == 0:
                team = next((value for name, value in getattr(career, "clubs", {}).items()
                             if _same_team_name(name, managed)), None)
                if team is None:
                    team = getattr(draw, "user_team", None)
                if team is not None:
                    lineup = getattr(team, "lineup", None)
                    players = lineup() if callable(lineup) else getattr(team, "players", [])
                    goalkeeper = next((player for player in players if getattr(player, "position", "") == "POR"), None)
                    if goalkeeper is not None:
                        reward = award_goalkeeper_clean_sheet(paths, managed, goalkeeper, match_key=key)
                        if reward:
                            ctx.ui.speak(reward)
    return updated


def award_new_career_matches(ctx: GameContext, career: Any, known_keys: set[str]) -> set[str]:
    """Dispatch newly completed career results to the correct persistence bridge."""
    management = getattr(career, "management", None)
    if management is not None and hasattr(management, "match_history"):
        return award_new_world_career_matches(ctx, career, known_keys)
    return award_new_brazil_career_matches(ctx, career, known_keys)


def award_career_championships(ctx: GameContext, career: Any) -> list[str]:
    """Award every completed competition won by the managed club, once per season."""
    paths = _profile_paths(ctx)
    if paths is None:
        return []
    managed = str(getattr(career, "managed", ""))
    year = int(getattr(career, "year", 0) or 0)
    career_key = str(getattr(career, "KEY", "career"))
    messages: list[str] = []
    if not managed or year <= 0:
        return messages
    existing_awards = {str(row.get("award_key", "")) for row in load_historical_state(paths).get("awards", [])}
    world = career_key == "carrera_dt_mundial"
    for map_key, draw in getattr(career, "draws", {}).items():
        champion = getattr(draw, "champion", None)
        if champion is None or not _same_team_name(getattr(champion, "name", champion), managed):
            continue
        competition = str(getattr(draw, "TITLE", map_key))
        if world:
            # Preserve the key used by earlier WorldCareer versions to avoid
            # awarding the same league title twice after upgrading a save.
            award_key = f"world-career:{year}:{managed}:{competition}"
        else:
            draw_key = str(getattr(draw, "KEY", map_key))
            award_key = f"{career_key}:{year}:{managed}:{draw_key}:{competition}"
        if award_key in existing_awards:
            continue
        message = award_championship(
            paths, managed, competition, kind="club", award_key=award_key,
        )
        if message:
            messages.append(message)
    return messages


def award_existing_career_history(ctx: GameContext, career: Any) -> list[str]:
    """Backfill BrazilianCareer results that older official saves never awarded."""
    messages: list[str] = []
    paths = _profile_paths(ctx)
    if paths is None:
        return messages
    management = getattr(career, "management", None)
    if management is not None and hasattr(management, "match_history"):
        return messages
    # BrazilianCareer did not previously bridge its draw histories into historical
    # progression. Skip keys already present in the profile, then backfill the rest.
    already_awarded = {str(row.get("match_key", "")) for row in
                       load_historical_state(paths).get("match_awards", [])}
    award_new_brazil_career_matches(ctx, career, already_awarded)
    return messages


def award_world_career_championship(ctx: GameContext, record: Any) -> str:
    """Backward-compatible award helper for one WorldCareer season record."""
    paths = _profile_paths(ctx)
    if paths is None or not getattr(record, "champion", False):
        return ""
    club = str(getattr(record, "club", "") or "").strip()
    competition = str(getattr(record, "competition", "Carrera Mundial DT") or "").strip()
    year = int(getattr(record, "year", 0) or 0)
    if not club or not competition or year <= 0:
        return ""
    award_key = f"world-career:{year}:{club}:{competition}"
    return award_championship(paths, club, competition, kind="club", award_key=award_key)
