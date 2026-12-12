# Step 2 — Backend API REST e Frontend Dashboard

**Data:** 2026-12-12

## Cosa è stato fatto
- App FastAPI (`backend/main.py`) che serve sia le API REST sia il frontend statico su `http://localhost:8000`.
- API per allenamenti, statistiche, obiettivi gara, piani e sessioni pianificate.
- Servizio di analytics (`backend/services/stats.py`): volumi settimanali/mensili, trend, carico ACWR, prontezza per la gara.
- Interfaccia web single-page (Tailwind + Alpine.js + Chart.js, nessuna build) con 5 sezioni: Dashboard, Allenamenti, Piano, AI Coach, Obiettivi.
- Test automatici (`tests/test_app.py`, 12 test) su DB temporaneo.

## Endpoint principali
| Metodo | Percorso | Descrizione |
|---|---|---|
| GET/POST | `/api/workouts` | Elenco (filtri `sport`, `from`, `to`, `limit`) / creazione |
| GET/PUT/DELETE | `/api/workouts/{id}` | Dettaglio / modifica / eliminazione |
| GET | `/api/stats/summary?weeks=12` | Tutti i dati della dashboard |
| GET | `/api/goal-types` | Tipi di gara supportati |
| GET/POST/PUT/DELETE | `/api/goals[/{id}]` | Obiettivi (uno solo attivo alla volta) |
| GET/POST/PUT/DELETE | `/api/planned[/{id}]` | Sessioni del calendario (filtri `from`, `to`) |
| GET/POST/DELETE | `/api/plans[/{id}]` | Schede (con le loro sessioni) |
| GET | `/api/system/status` | Stato AI coach / bot / notifiche |
| POST | `/api/system/shutdown` | Spegnimento sicuro (Step 5) |

Documentazione interattiva automatica: `http://localhost:8000/docs`.

## Come funziona la dashboard
- **KPI settimana corrente** per disciplina (distanza, sessioni, ore) e **carico ACWR** con zona (scarico / ottimale / attenzione / rischio sovraccarico).
- **Obiettivo**: countdown e "prontezza distanza", cioè la sessione più lunga delle ultime 8 settimane rispetto alla distanza di gara (per il triathlon una barra per disciplina).
- **Grafici**: ore settimanali impilate per disciplina, distanza settimanale (selettore disciplina), passo corsa e nuoto (asse invertito: più in alto = più veloce), velocità bici, tonnellaggio palestra, carico settimanale.
- Colori delle discipline fissi e validati per daltonismo (nuoto blu, bici arancio, corsa verde acqua, palestra giallo), con varianti dedicate per il tema scuro. Il tema segue il sistema; il pulsante ◐ lo forza.

## Inserimento allenamenti
Modale con campi dinamici per disciplina: tempo in `hh:mm:ss` (o `mm:ss`), distanza in km (nuoto in metri), tipologia, FC, dislivello, potenza, stile/vasca, focus ed esercizi per la palestra, RPE e note. Passo/velocità calcolati in tempo reale.
Quando salvi un allenamento, l'eventuale sessione pianificata dello stesso giorno e sport viene segnata come completata.

## File toccati
- `backend/main.py`, `backend/runtime.py`
- `backend/api/__init__.py`, `backend/api/workouts.py`, `backend/api/plans.py`, `backend/api/system.py`
- `backend/services/stats.py`, `backend/services/plans.py`
- `frontend/index.html`, `frontend/css/app.css`, `frontend/js/app.js`
- `tests/__init__.py`, `tests/test_app.py`
