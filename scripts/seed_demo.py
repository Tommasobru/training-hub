"""Popola il database con ~12 settimane di allenamenti di esempio.

Uso:  .venv/bin/python -m scripts.seed_demo [--reset]
"""
import random
import sys
from datetime import date, timedelta

from backend.database import Base, engine, init_db, session_scope
from backend.models import Goal
from backend.schemas import ExerciseIn, WorkoutCreate
from backend.services.workouts import create_workout


def main(reset: bool) -> None:
    if reset:
        Base.metadata.drop_all(bind=engine)
    init_db()
    rnd = random.Random(42)
    today = date.today()
    start = today - timedelta(weeks=12)
    with session_scope() as db:
        db.add(Goal(goal_type="tri_olympic", name="Triathlon Olimpico di Lovere",
                    race_date=today + timedelta(weeks=14), target_time="2:45:00"))
        d = start
        week = 0
        while d <= today:
            wd = d.weekday()
            prog = 1 + week * 0.03
            if wd in (1, 4):  # corsa
                km = round(rnd.uniform(7, 10) * prog, 1)
                pace = rnd.uniform(5.0, 5.6) - week * 0.01
                create_workout(db, WorkoutCreate(sport="run", date=d, distance_km=km, duration_sec=int(km * pace * 60),
                                                 avg_hr=rnd.randint(140, 155), max_hr=rnd.randint(165, 178),
                                                 elevation_m=rnd.randint(20, 120), workout_type=rnd.choice(["Lento", "Ripetute"]),
                                                 rpe=rnd.randint(4, 7), notes="Buone sensazioni"))
            elif wd == 6:  # lungo
                km = round(rnd.uniform(14, 18) * prog, 1)
                create_workout(db, WorkoutCreate(sport="run", date=d, distance_km=km, duration_sec=int(km * 5.9 * 60),
                                                 avg_hr=rnd.randint(138, 148), workout_type="Lungo", rpe=6))
            elif wd in (0, 3):  # nuoto
                m = rnd.choice([1500, 1800, 2000, 2200, 2500])
                create_workout(db, WorkoutCreate(sport="swim", date=d, distance_km=m / 1000,
                                                 duration_sec=int(m / 100 * rnd.uniform(118, 132) - week * 10),
                                                 swim_style="Stile libero", pool_length="25m", rpe=rnd.randint(4, 6)))
            elif wd == 5:  # bici
                km = round(rnd.uniform(45, 70) * prog, 1)
                create_workout(db, WorkoutCreate(sport="bike", date=d, distance_km=km,
                                                 duration_sec=int(km / rnd.uniform(26, 30) * 3600),
                                                 elevation_m=rnd.randint(300, 900), avg_power_w=rnd.randint(170, 200),
                                                 workout_type="Strada", rpe=rnd.randint(5, 7)))
            if wd == 2:  # palestra
                create_workout(db, WorkoutCreate(
                    sport="gym", date=d, duration_sec=55 * 60, gym_focus="Forza gambe", rpe=7,
                    exercises=[
                        ExerciseIn(name="Squat", sets=4, reps=8, weight_kg=60 + week * 1.5),
                        ExerciseIn(name="Stacco rumeno", sets=3, reps=10, weight_kg=50 + week),
                        ExerciseIn(name="Affondi", sets=3, reps=12, weight_kg=16),
                        ExerciseIn(name="Plank", sets=3, reps=1, weight_kg=0, notes="60s"),
                    ]))
            d += timedelta(days=1)
            if d.weekday() == 0:
                week += 1
    print("Dati demo inseriti.")


if __name__ == "__main__":
    main(reset="--reset" in sys.argv)
