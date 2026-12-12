"""Sessione di palestra "live" da Telegram: una serie (o un esercizio) per messaggio, poi "fine allenamento".

Lo stato è salvato nel DB (app_settings), così sopravvive ai riavvii dell'app.

Formati riconosciuti per ogni messaggio (anche più voci separate da virgola o a capo):
- ``squat 8 60kg`` / ``squat 8 @60`` / ``squat 8 rip a 60`` → 1 serie da 8 ripetizioni con 60 kg
- ``squat 8x60kg``                                       → 1 serie da 8 con 60 kg (il "kg" dopo la x indica il carico)
- ``squat 4x8 60kg`` / ``trazioni 3x10``                  → 4 serie da 8 (esercizio intero)
- ``plank 60s`` / ``plank 3x45s``                        → serie a tempo (secondi)
- ``8 65kg`` / ``10``                                    → nuova serie dell'ultimo esercizio
- ``+1`` / ``ancora`` / ``altra serie``                  → ripete l'ultima serie (``+3`` = tre volte)
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta

from backend.schemas import WorkoutCreate
from backend.services.settings import get_setting, set_setting

KEY = "gym_live_session"
MAX_AUTO_DURATION = timedelta(hours=4)  # oltre: probabilmente la sessione è rimasta aperta, durata non calcolata

START_RX = re.compile(r"^\s*/?(inizi[oa]|start|comincio)(\s+(l'|lo |la |)?(allenamento|palestra|sessione|workout))?\s*[.!]*\s*$", re.I)
END_RX = re.compile(r"^\s*/?(fine|finito|ho finito|stop|termina)(\s+(l'|lo |la |)?(allenamento|palestra|sessione|workout))?\b(?P<rest>.*)$", re.I)
UNDO_RX = re.compile(r"^\s*/?(annulla|cancella|togli|elimina)(\s+(l'|la )?(ultima|ultimo|serie|esercizio))*\s*$", re.I)
DISCARD_RX = re.compile(r"^\s*/?(elimina|cancella|annulla)\s+(la\s+|tutta\s+la\s+)?sessione\s*$", re.I)
STATUS_RX = re.compile(r"^\s*/?(riepilogo|stato|sessione|a che punto sono)\s*\??\s*$", re.I)
REPEAT_RX = re.compile(r"^\s*(\+\s*(?P<n>\d+)|ancora|altra( serie)?|idem|uguale|stessa( serie)?|un'altra)\s*$", re.I)

_NUM = r"\d+(?:[.,]\d+)?"
_SEC = r"(?:s|sec|secondi|\")"
_KG = r"(?:kg|chili|kili)"
_LINK = r"(?:@|a|con|da|x|×|\*)"
_SETS_REPS = re.compile(rf"^(?P<sets>\d+)\s*[x×*]\s*(?P<reps>\d+)\s*(?P<sec>{_SEC})?(?:\s*{_LINK}?\s*(?P<kg>{_NUM})\s*{_KG}?)?$", re.I)
_REPS_X_KG = re.compile(rf"^(?P<reps>\d+)\s*[x×*]\s*(?P<kg>{_NUM})\s*{_KG}$", re.I)
_SINGLE = re.compile(rf"^(?P<reps>\d+)\s*(?P<sec>{_SEC}|min|minuti)?\s*(?:rip\w*|reps?|volte)?(?:\s*{_LINK}?\s*(?P<kg>{_NUM})\s*{_KG}?)?$", re.I)


def _f(v: str | None) -> float | None:
    return float(v.replace(",", ".")) if v else None


def _parse_numbers(spec: str) -> list[dict] | None:
    """Parte numerica di una voce → lista di serie {reps, weight_kg, timed}."""
    spec = re.sub(r"\s+", " ", spec.strip().lower())
    if m := _REPS_X_KG.match(spec):
        return [{"reps": int(m["reps"]), "weight_kg": _f(m["kg"]), "timed": False}]
    if m := _SETS_REPS.match(spec):
        one = {"reps": int(m["reps"]), "weight_kg": _f(m["kg"]), "timed": bool(m["sec"])}
        return [dict(one) for _ in range(min(int(m["sets"]), 30))]
    if m := _SINGLE.match(spec):
        reps, timed = int(m["reps"]), bool(m["sec"])
        if m["sec"] and m["sec"].startswith("min"):
            reps *= 60
        return [{"reps": reps, "weight_kg": _f(m["kg"]), "timed": timed}]
    return None


def parse_entry(text: str, last_name: str | None) -> list[dict] | None:
    """Messaggio → lista di serie {name, reps, weight_kg, timed}; None se non riconosciuto."""
    out: list[dict] = []
    name = last_name
    for chunk in re.split(r"(?<!\d),|,(?!\d)|[;\n]+", text):  # la virgola tra cifre è un decimale (62,5)
        chunk = chunk.strip(" .")
        if not chunk:
            continue
        m = re.match(r"^(?P<name>[^\d+@]*?)\s*(?P<spec>\d.*)$", chunk)
        if not m:
            return None
        raw_name = re.sub(r"\b(serie|set)\s*$", "", m["name"], flags=re.I).strip(" :-")
        if raw_name:
            name = raw_name[:80]
        sets = _parse_numbers(m["spec"])
        if sets is None or not name:
            return None
        out += [{"name": name, **s} for s in sets]
    return out or None


def _norm(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip().lower())


# ---------------- Stato ----------------
def get() -> dict | None:
    raw = get_setting(KEY)
    return json.loads(raw) if raw else None


def _save(state: dict | None) -> None:
    set_setting(KEY, json.dumps(state, ensure_ascii=False) if state else None)


def start(now: datetime | None = None) -> dict:
    state = {"started_at": (now or datetime.now()).isoformat(timespec="seconds"), "sets": [], "ended_at": None}
    _save(state)
    return state


def discard() -> None:
    _save(None)


def is_stale(state: dict, now: datetime | None = None) -> bool:
    """Sessione dimenticata aperta: iniziata da più di 8 ore."""
    return (now or datetime.now()) - datetime.fromisoformat(state["started_at"]) > timedelta(hours=8)


def last_name(state: dict) -> str | None:
    return state["sets"][-1]["name"] if state["sets"] else None


def add_sets(state: dict, sets: list[dict]) -> dict:
    known = {_norm(s["name"]): s["name"] for s in state["sets"]}
    for s in sets:
        s["name"] = known.setdefault(_norm(s["name"]), s["name"].strip().capitalize())
    state["sets"] += sets
    state["ended_at"] = None  # se aveva scritto "fine" e poi continua, la sessione riprende
    _save(state)
    return state


def repeat_last(state: dict, n: int = 1) -> list[dict]:
    if not state["sets"]:
        return []
    new = [dict(state["sets"][-1]) for _ in range(max(1, min(n, 20)))]
    add_sets(state, new)
    return new


def undo(state: dict) -> dict | None:
    if not state["sets"]:
        return None
    removed = state["sets"].pop()
    _save(state)
    return removed


def set_number(state: dict) -> int:
    """Numero della serie corrente dell'ultimo esercizio."""
    name = last_name(state)
    return sum(1 for s in state["sets"] if s["name"] == name)


# ---------------- Riepilogo e conversione ----------------
def fmt_set(s: dict) -> str:
    load = f" × {s['weight_kg']:g} kg" if s.get("weight_kg") else ""
    return f"{s['reps']}{' s' if s.get('timed') else ''}{load}"


def group_exercises(sets: list[dict]) -> list[dict]:
    """Serie → righe esercizio (formato del DB: serie × ripetizioni @ carico).

    Ordine di prima comparsa; serie consecutive uguali dello stesso esercizio si uniscono, se cambia il carico o
    le ripetizioni nasce una nuova riga con lo stesso nome (così il tonnellaggio resta esatto).
    """
    by_name: dict[str, list[dict]] = {}
    for s in sets:
        by_name.setdefault(s["name"], []).append(s)
    rows = []
    for name, ss in by_name.items():
        for s in ss:
            prev = rows[-1] if rows and rows[-1]["name"] == name else None
            if prev and prev["reps"] == s["reps"] and prev["weight_kg"] == s.get("weight_kg") \
                    and prev["notes"] == ("a tempo (secondi)" if s.get("timed") else None):
                prev["sets"] += 1
            else:
                rows.append({"name": name, "sets": 1, "reps": s["reps"], "weight_kg": s.get("weight_kg"),
                             "notes": "a tempo (secondi)" if s.get("timed") else None})
    return rows


def summary(state: dict) -> str:
    started = datetime.fromisoformat(state["started_at"])
    mins = int((datetime.now() - started).total_seconds() // 60)
    lines = [f"🏋️ Sessione iniziata alle {started:%H:%M} ({mins} min) · {len(state['sets'])} serie"]
    by_name: dict[str, list[dict]] = {}
    for s in state["sets"]:
        by_name.setdefault(s["name"], []).append(s)
    for name, ss in by_name.items():
        lines.append(f"• {name}: " + ", ".join(fmt_set(s) for s in ss))
    return "\n".join(lines)


def parse_duration(rest: str) -> int | None:
    """'fine allenamento 55 min' / '1h10' → secondi."""
    t = rest.lower()
    if m := re.search(r"(\d+)\s*h\s*(\d+)?", t):
        return int(m.group(1)) * 3600 + int(m.group(2) or 0) * 60
    if m := re.search(r"(\d+)\s*(?:min|minuti|')", t):
        return int(m.group(1)) * 60
    return None


def finish(state: dict, now: datetime | None = None, duration_sec: int | None = None,
           focus: str | None = None) -> tuple[dict, str | None]:
    """Chiude la sessione (resta salvata finché l'utente non conferma) e ritorna (workout, avviso)."""
    now = now or datetime.now()
    started = datetime.fromisoformat(state["started_at"])
    warning = None
    if duration_sec is None:
        elapsed = now - started
        if elapsed <= MAX_AUTO_DURATION:
            duration_sec = int(elapsed.total_seconds())
        else:
            warning = ("La sessione era aperta da più di 4 ore: durata non calcolata. "
                       "Se vuoi indicarla scrivi ad es. «fine allenamento 60 min».")
    state["ended_at"] = now.isoformat(timespec="seconds")
    _save(state)
    w = WorkoutCreate(sport="gym", date=started.date(), duration_sec=duration_sec, gym_focus=focus,
                      exercises=group_exercises(state["sets"]), source="telegram")
    return w.model_dump(mode="json"), warning
