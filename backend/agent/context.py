"""Costruisce il contesto testuale che il coach legge dal database SQLite."""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import SPORT_LABELS, PlannedWorkout
from backend.services import stats
from backend.services.workouts import list_workouts

WEEKDAYS = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]


def fmt_duration(sec: int | None) -> str:
    if not sec:
        return "-"
    h, rem = divmod(int(sec), 3600)
    m, s = divmod(rem, 60)
    return f"{h}h{m:02d}'" if h else f"{m}'{s:02d}\""


def fmt_pace(min_per_km: float) -> str:
    m = int(min_per_km)
    s = round((min_per_km - m) * 60)
    if s == 60:
        m, s = m + 1, 0
    return f"{m}:{s:02d}"


def describe_workout(w) -> str:
    parts = [f"{w.date.isoformat()} {SPORT_LABELS[w.sport]}"]
    if w.workout_type:
        parts.append(f"[{w.workout_type}]")
    if w.gym_focus:
        parts.append(f"[{w.gym_focus}]")
    if w.distance_km:
        parts.append(f"{w.distance_km * 1000:.0f} m" if w.sport == "swim" else f"{w.distance_km:.1f} km")
    parts.append(fmt_duration(w.duration_sec))
    if w.pace_min_km:
        parts.append(f"passo {fmt_pace(w.pace_min_km)}/km")
    if w.pace_100m_sec:
        parts.append(f"passo {fmt_pace(w.pace_100m_sec / 60)}/100m")
    if w.sport == "bike" and w.speed_kmh:
        parts.append(f"{w.speed_kmh:.1f} km/h")
    if w.avg_power_w:
        parts.append(f"{w.avg_power_w} W")
    if w.avg_hr:
        parts.append(f"FC {w.avg_hr}" + (f"/{w.max_hr}" if w.max_hr else ""))
    if w.elevation_m:
        parts.append(f"D+ {w.elevation_m:.0f} m")
    if w.swim_style:
        parts.append(w.swim_style)
    if w.pool_length:
        parts.append(f"vasca {w.pool_length}")
    if w.rpe:
        parts.append(f"RPE {w.rpe}")
    if w.exercises:
        ex = ", ".join(
            f"{e.name} {e.sets or '?'}x{e.reps or '?'}" + (f"@{e.weight_kg:g}kg" if e.weight_kg else "")
            for e in w.exercises
        )
        parts.append(f"esercizi: {ex}")
    if w.notes:
        parts.append(f'note: "{w.notes}"')
    return " · ".join(parts)


def build_context(db: Session, n_workouts: int, today: date | None = None) -> str:
    today = today or date.today()
    s = stats.summary(db, weeks=6, today=today)
    lines = [f"Oggi: {WEEKDAYS[today.weekday()]} {today.isoformat()}", ""]

    from backend.services.settings import ATHLETE_PROFILE, get_setting

    profile = (get_setting(ATHLETE_PROFILE) or "").strip()
    if profile:
        lines += ["## Profilo atleta (scritto dall'atleta)", profile, ""]

    g = s["goal"]
    if g:
        lines.append(f"## Obiettivo attivo\n{g['name']} ({g['label']}) il {g['race_date']} — tra {g['days_left']} giorni"
                     + (f", tempo obiettivo {g['target_time']}" if g["target_time"] else ""))
        for d in g["disciplines"]:
            lines.append(f"- {SPORT_LABELS[d['sport']]}: distanza gara {d['race_km']} km, sessione più lunga ultime "
                         f"8 settimane {d['longest_km']} km ({d['pct']}%)")
    else:
        lines.append("## Obiettivo attivo\nNessun obiettivo impostato.")

    ld = s["load"]
    lines += ["", "## Carico (session-RPE)",
              f"Acuto 7gg: {ld['acute']} · Cronico (media sett. 28gg): {ld['chronic']} · ACWR: {ld['acwr']} → {ld['zone']}"]

    lines += ["", "## Volumi settimanali (ultime 6 settimane)"]
    for wk in s["weekly"]:
        per = []
        for sp in ("swim", "bike", "run", "gym"):
            n = wk["sessions"][sp]
            if n:
                dist = wk["distance_km"][sp]
                dist_s = f"{dist * 1000:.0f}m" if sp == "swim" else f"{dist:.1f}km"
                per.append(f"{SPORT_LABELS[sp]} {n}x {dist_s if sp != 'gym' else ''} {wk['duration_h'][sp]:.1f}h".replace("  ", " "))
        lines.append(f"- sett. {wk['week_start']}: " + (", ".join(per) if per else "nessun allenamento")
                     + f" | carico {wk['load']}")

    workouts = list_workouts(db, limit=n_workouts)
    lines += ["", f"## Ultimi {len(workouts)} allenamenti (dal più recente)"]
    lines += [f"- {describe_workout(w)}" for w in workouts] or ["- nessuno"]

    planned = list(db.scalars(
        select(PlannedWorkout)
        .where(PlannedWorkout.date >= today, PlannedWorkout.date <= today + timedelta(days=7))
        .order_by(PlannedWorkout.date)
    ))
    lines += ["", "## Sessioni pianificate prossimi 7 giorni"]
    lines += [
        f"- {p.date.isoformat()} {SPORT_LABELS.get(p.sport, p.sport)}: {p.title}"
        + (f" ({p.intensity})" if p.intensity else "") + (" ✔ completata" if p.completed else "")
        for p in planned
    ] or ["- nessuna"]
    return "\n".join(lines)
