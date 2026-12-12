# Step 10 — Palestra in diretta da Telegram

**Data:** 2026-12-12

## Cosa è stato fatto
Durante l'allenamento in palestra si può scrivere al bot **una serie per messaggio**. Alla fine si scrive «fine allenamento»: il bot raggruppa le serie in esercizi, mostra l'anteprima e, dopo ✅ Salva, registra la sessione nell'app (con durata, focus e tonnellaggio) e manda il feedback del coach.

## Uso
```
inizio allenamento        (oppure /inizio)
squat 8 60kg              → ✅ Squat · serie 1: 8 × 60 kg
8 60                      → serie 2 dello stesso esercizio
+1                        → ripete l'ultima serie (+3 = tre volte; anche «ancora»)
6 70kg                    → serie 4, carico diverso
panca 4x10 50kg           → esercizio intero (4 serie)
plank 60s                 → serie a tempo
annulla                   → toglie l'ultima serie
riepilogo                 → cosa è stato segnato finora
fine allenamento          (oppure /fine; «fine allenamento 60 min» per indicare la durata)
elimina sessione          → butta via tutto
```
I messaggi che finiscono con «?» vanno al coach anche durante la sessione.

## Come funziona
- `backend/services/gym_session.py`: lo stato (inizio, serie) è salvato in `app_settings` (`gym_live_session`), quindi sopravvive ai riavvii dell'app.
- Il parsing delle serie è a regole (veloce, funziona anche senza AI). Se un messaggio non viene riconosciuto e l'AI è attiva, si usa `coach.parse_message(force_sport="gym")`.
- Il nome dell'esercizio si può omettere: vale l'ultimo usato. Maiuscole e minuscole non contano.
- A «fine»: durata = da «inizio» a «fine» (se supera 4 ore non viene calcolata). Il focus si deduce dai nomi degli esercizi. Le serie consecutive uguali si uniscono (3 × 8 @ 60 kg); se cambiano carico o ripetizioni nasce una nuova riga, così il tonnellaggio è esatto.
- La sessione resta aperta finché non si conferma: con ❌ si può correggere e riscrivere «fine allenamento».
- Se la sessione è aperta da più di 8 ore (dimenticata), i messaggi seguono il flusso normale e il bot ricorda di chiuderla.

## File toccati
- `backend/services/gym_session.py` (nuovo)
- `backend/telegram_bot/bot.py` (`/inizio`, `/fine`, gestione dei messaggi durante la sessione, conferma e annullamento)
- `tests/test_gym_live.py`
