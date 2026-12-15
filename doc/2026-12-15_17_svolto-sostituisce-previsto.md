# 17 — L'allenamento svolto sostituisce quello previsto

## Cosa è stato fatto
- Nel calendario, quando una sessione pianificata ha un allenamento svolto collegato, il riquadro mostra l'allenamento reale (titolo, distanza, tempo, passo, RPE, esercizi con serie e carico massimo) invece del previsto. Il previsto resta visibile con il link «Previsto: …», che apre la scheda originale.
- Il collegamento ora vale in tutte le direzioni, non solo quando l'allenamento viene creato:
  - allenamento registrato dopo il piano (web, Telegram, diario, Strava, FIT);
  - piano salvato, sessione aggiunta o adattamento applicato **dopo** l'allenamento;
  - allenamento spostato in un altro giorno o cambiato di disciplina: la vecchia sessione torna da fare e si cerca quella nuova;
  - allenamento eliminato: la sessione torna da fare;
  - sessione già segnata «Fatto» a mano: se poi arriva l'allenamento, viene collegato.
- Nel messaggio del piano su Telegram le sessioni svolte mostrano i dati reali e, sotto, «(previsto: …)».
- Gli allenamenti svolti fuori piano restano riquadri bordati; ora si aprono con un clic.

## Uso
Non serve fare nulla: registra l'allenamento come sempre. Per staccarlo dalla sessione usa «Riapri» nel riquadro: l'allenamento torna un riquadro a parte e la sessione torna da fare. Il messaggio fissato su Telegram si aggiorna al prossimo invio (salvataggio di un piano, adattamento, «📤 Invia a Telegram» o domenica sera).

## Come funziona
- Regola di abbinamento: stesso giorno e stessa disciplina, una sessione per allenamento; prima le sessioni non ancora fatte.
- `services/workouts.py`: `_link_planned` (abbina), `link_unplanned` (abbina gli allenamenti rimasti scollegati in un intervallo di date), `delete_workout` (riapre la sessione), `update_workout` (riabbina se cambiano giorno o disciplina), `backfill_links` (una sola volta all'avvio, flag `planned_link_backfill_v1` in `app_settings`, per gli allenamenti registrati prima).
- `api/plans.py`: `PUT /api/planned/{id}` con `completed=false` scollega (è il tasto «Riapri»); creazione e spostamento di una sessione cercano un allenamento da collegare. `services/plans.py`: `save_plan` e `apply_changes` fanno lo stesso.
- `services/plan_notify.py`: `done_lines` scrive l'allenamento svolto al posto della sessione.

## File toccati
- `backend/services/workouts.py`, `backend/services/plans.py`, `backend/services/plan_notify.py`
- `backend/api/workouts.py`, `backend/api/plans.py`, `backend/main.py`
- `frontend/index.html`, `frontend/js/app.js`
- `tests/test_app.py`: `test_workout_replaces_planned_session`, `test_plan_saved_after_workout_links_it`
- `README.md`
