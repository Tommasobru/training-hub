# Step 8 — Palestra da Telegram e nuovi comandi del bot

**Data:** 2026-12-12

## Cosa è stato fatto
Da questo step corsa, bici e nuoto arrivano da Strava, mentre la palestra si registra a mano dal bot. Per renderlo veloce:

- `/palestra <esercizi>` registra una sessione di palestra, interpretando sempre il testo come palestra.
- `/palestra` senza testo mostra l'ultima sessione con il pulsante **🔁 Ripeti uguale oggi**.
- Il parser di riserva (usato quando l'AI è disattivata) ora riconosce gli esercizi.
- `/sync` scarica subito le attività da Strava.
- `/ai [anthropic|openai|ollama]` mostra o cambia il modello AI attivo.

## Uso
```
/palestra gambe 55min: squat 4x8 60kg, stacco rumeno 3x10 50kg, affondi 3x12 a 16 kg, plank 3x1
```
Il bot risponde con l'anteprima (focus, durata, esercizi con serie×ripetizioni@kg) e i pulsanti ✅ Salva / ❌ Annulla.
Funziona anche il testo libero senza comando (*«oggi palestra: panca 4x8 50kg…»*), ma con `/palestra` non ci sono ambiguità.

Formato degli esercizi riconosciuto anche senza AI: `nome SERIExRIPETIZIONI [@|a|con] CARICO[kg]`, separati da virgola, punto e virgola o a capo. Il focus (gambe, core, upper body, full body) viene dedotto dal testo.

## Come funziona
- `coach.parse_message(text, force_sport="gym")`: con l'AI attiva aggiunge al prompt un'indicazione specifica per la palestra e forza `sport = gym`; senza AI usa `parse_exercises()`.
- `coach.last_gym_session()` legge l'ultima sessione per il pulsante "Ripeti". La copia viene datata oggi e chiede comunque conferma.
- L'anteprima di Telegram ora elenca anche gli esercizi.

## File toccati
- `backend/telegram_bot/bot.py` (comandi `/palestra`, `/sync`, `/ai`, callback `gym:repeat`, anteprima con esercizi, help aggiornato)
- `backend/agent/coach.py` (`parse_message` con `force_sport`, `parse_exercises`, `heuristic_parse` per la palestra, `last_gym_session`)
