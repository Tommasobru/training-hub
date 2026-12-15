# 16 — Progressi nei fondamentali di palestra

## Cosa è stato fatto
- Nuova sezione **Esercizi fondamentali** nella dashboard: una scheda per squat, panca piana, stacchi, military press, trazioni e dip, ciascuna con valore attuale, variazione nel periodo, record e grafico per sessione.
- Nella pagina **Allenamenti** la colonna *Distanza* resta vuota per la palestra (prima mostrava il tonnellaggio).

## Uso
Registra gli esercizi come sempre (web, Telegram, diario). La sezione usa il periodo scelto in alto nella dashboard (8/12/26/52 settimane). Passando sul grafico si vede la serie migliore di ogni sessione.

## Come funziona
- `stats.lift_key(nome)` riconosce il fondamentale dal nome (italiano o inglese, senza accenti; gli stacchi rumeni e a gambe tese contano come stacchi) ed esclude le varianti: ad esempio *Panca inclinata*, *Squat bulgaro*, *Front squat*, versioni con manubri o alla macchina, *Lat machine*, *Dip alla panca*.
- `stats.main_lifts()` raggruppa le serie per giorno e sceglie la migliore:
  - **bilanciere** (squat, panca, stacchi, military): massimale stimato con la formula di Epley `peso × (1 + rip/30)`, con le ripetizioni limitate a 12;
  - **corpo libero** (trazioni, dip): il peso registrato è la zavorra, quindi il valore è la zavorra massima (a parità, più ripetizioni). Se non c'è mai zavorra, il valore sono le ripetizioni massime in una serie.
- Il risultato è in `GET /api/stats/summary` sotto `lifts`, con `sessions`, `last`, `best` e `delta` (ultima sessione meno prima del periodo).

## File toccati
- `backend/services/stats.py`: `MAIN_LIFTS`, `lift_key`, `e1rm`, `main_lifts`; `lifts` nel riepilogo.
- `frontend/index.html`, `frontend/js/app.js`, `frontend/css/app.css`: schede e grafici; colonna Distanza vuota per la palestra.
- `tests/test_app.py`: `test_main_lifts_progress`.
- `README.md`.
