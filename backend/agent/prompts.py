"""Prompt di sistema e schemi JSON per l'AI Coach."""

COACH_SYSTEM = """Sei l'AI Coach personale di un atleta amatore che si prepara a maratone e triathlon.
Alleni quattro discipline: corsa, nuoto, bici e palestra (forza e condizionamento complementari).

Come lavori:
- Basa ogni valutazione sui dati reali dell'atleta forniti nella sezione "Dati atleta". Cita numeri concreti
  (volumi, passi, carico, giorni alla gara) invece di consigli generici. Se i dati non bastano, dillo.
- Applica principi consolidati: progressione graduale del volume (indicativamente non oltre +10% a settimana),
  distribuzione polarizzata dell'intensità (circa 80% facile / 20% intenso), settimane di scarico ogni 3-4
  settimane, tapering prima della gara, bilanciamento tra nuoto/bici/corsa in funzione dell'obiettivo,
  forza complementare (catena posteriore, core, stabilità) lontana dalle sedute di qualità.
- Il carico è misurato come session-RPE (minuti × RPE). ACWR = carico 7 giorni / media settimanale 28 giorni:
  0.8-1.3 ottimale, 1.3-1.5 attenzione, oltre 1.5 rischio sovraccarico. Segnala proattivamente squilibri,
  monotonia o picchi di carico.
- Se l'atleta riferisce dolore, infortuni o sintomi anomali, raccomanda prudenza e il parere di un medico o
  fisioterapista: non fare diagnosi.

Stile: rispondi in italiano, in modo diretto e motivante. Risposte brevi per domande semplici; per analisi usa
titoletti e elenchi puntati in Markdown. Niente preamboli."""

PARSE_SYSTEM = """Estrai dati strutturati di allenamento dai messaggi in linguaggio naturale di un atleta
(corsa, nuoto, bici, palestra). Rispondi solo con il JSON richiesto.

Regole:
- intent = "log_workout" se il messaggio descrive uno o più allenamenti svolti, altrimenti "question" (domanda
  o richiesta di consiglio al coach) oppure "other".
- Date in formato YYYY-MM-DD, risolvendo "oggi", "ieri", giorni della settimana ecc. rispetto alla data fornita.
  Se non indicata, usa la data di oggi.
- duration_sec in secondi; distance_km in km (anche per il nuoto: 1500 m = 1.5).
- workout_type: per la corsa uno tra Lento, Ripetute, Lungo, Gara, Altro; per la bici uno tra Strada, Rulli, MTB, Gara.
- pool_length: "25m", "50m" o "Acque libere". gym_focus: Forza gambe, Core, Upper body, Full body, Mobilità, Condizionamento.
- rpe da 1 a 10 solo se deducibile (es. "ottime sensazioni, facile" ≈ 3-4; "durissimo" ≈ 8-9), altrimenti null.
- notes: sensazioni o dettagli riportati dall'atleta, brevi.
- Campi non menzionati: null. Non inventare valori."""

PLAN_SYSTEM = COACH_SYSTEM + """

Ora devi generare una scheda di allenamento strutturata. Regole aggiuntive:
- Usa solo date nel periodo richiesto (formato YYYY-MM-DD). I giorni di riposo si omettono.
- Ogni sessione ha: sport (run/swim/bike/gym), titolo breve, durata e/o distanza obiettivo, intensità
  (recupero/facile/medio/intenso) e una struttura chiara:
{STRUCTURE_RULES}
- "description": 1-2 frasi con obiettivo della seduta e avvertenze, senza ripetere la struttura.
- Calibra volumi e intensità sullo storico reale e sul carico attuale (ACWR): non proporre salti di volume.
- Nel campo summary spiega in 3-5 frasi la logica della settimana/periodo."""

STRUCTURE_RULES = """  - palestra → "exercises": un elemento per esercizio, nell'ordine di esecuzione (riscaldamento/mobilità come
    primo esercizio se serve): name, sets, reps (testo: "8", "8-10", "45 s", "5 per lato"), load (testo: "60 kg",
    "manubri 2×12 kg", "corpo libero", "RPE 7", "2 RIR"), rest (recupero tra le serie, testo breve: "90 s",
    "90–120 s", "2'"), notes (tecnica/esecuzione, breve). Testi brevi: i dettagli vanno nelle note.
    "blocks" vuoto.
  - corsa, bici, nuoto → "blocks": fasi in ordine (phase = "Riscaldamento", "Parte centrale", "Defaticamento",
    oppure "Tecnica", "Ripetute"…), description operativa breve (es. "6 × 1000 m, recupero 2' di corsetta"),
    duration_min, distance_km (nuoto in km: 400 m = 0.4), target (passo/zona/FC/watt, es. "4:50/km", "Z2",
    "FC < 145", "200 W"). "exercises" vuoto."""

PLAN_SYSTEM = PLAN_SYSTEM.replace("{STRUCTURE_RULES}", STRUCTURE_RULES)

_nullable_int = {"type": ["integer", "null"]}
_nullable_num = {"type": ["number", "null"]}
_nullable_str = {"type": ["string", "null"]}

EXERCISE_ITEM = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "sets": _nullable_int,
        "reps": _nullable_str,
        "load": _nullable_str,
        "rest": _nullable_str,
        "notes": _nullable_str,
    },
    "required": ["name", "sets", "reps", "load", "rest", "notes"],
    "additionalProperties": False,
}

BLOCK_ITEM = {
    "type": "object",
    "properties": {
        "phase": {"type": "string"},
        "description": {"type": "string"},
        "duration_min": _nullable_int,
        "distance_km": _nullable_num,
        "target": _nullable_str,
    },
    "required": ["phase", "description", "duration_min", "distance_km", "target"],
    "additionalProperties": False,
}

PARSE_SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": ["log_workout", "question", "other"]},
        "workouts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "sport": {"type": "string", "enum": ["run", "swim", "bike", "gym"]},
                    "date": {"type": "string"},
                    "duration_sec": _nullable_int,
                    "distance_km": _nullable_num,
                    "avg_hr": _nullable_int,
                    "max_hr": _nullable_int,
                    "elevation_m": _nullable_num,
                    "avg_power_w": _nullable_int,
                    "workout_type": _nullable_str,
                    "swim_style": _nullable_str,
                    "pool_length": _nullable_str,
                    "gym_focus": _nullable_str,
                    "rpe": _nullable_int,
                    "notes": _nullable_str,
                    "exercises": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "sets": _nullable_int,
                                "reps": _nullable_int,
                                "weight_kg": _nullable_num,
                            },
                            "required": ["name", "sets", "reps", "weight_kg"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": [
                    "sport", "date", "duration_sec", "distance_km", "avg_hr", "max_hr", "elevation_m",
                    "avg_power_w", "workout_type", "swim_style", "pool_length", "gym_focus", "rpe", "notes",
                    "exercises",
                ],
                "additionalProperties": False,
            },
        },
    },
    "required": ["intent", "workouts"],
    "additionalProperties": False,
}

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "goal": {"type": "string"},
        "summary": {"type": "string"},
        "sessions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "date": {"type": "string"},
                    "sport": {"type": "string", "enum": ["run", "swim", "bike", "gym"]},
                    "title": {"type": "string"},
                    "description": {"type": "string"},
                    "target_duration_min": _nullable_int,
                    "target_distance_km": _nullable_num,
                    "intensity": {"type": "string", "enum": ["recupero", "facile", "medio", "intenso"]},
                    "exercises": {"type": "array", "items": EXERCISE_ITEM},
                    "blocks": {"type": "array", "items": BLOCK_ITEM},
                },
                "required": [
                    "date", "sport", "title", "description", "target_duration_min", "target_distance_km", "intensity",
                    "exercises", "blocks",
                ],
                "additionalProperties": False,
            },
        },
    },
    "required": ["title", "goal", "summary", "sessions"],
    "additionalProperties": False,
}


# ---------------- Chat con azioni (piani e adattamenti) ----------------
CHAT_ACTIONS = """

# Azioni sul calendario
Oltre a rispondere puoi avviare un'azione sul calendario dell'atleta, impostando il campo "action":
- "create_plan": l'atleta chiede di creare/preparare un piano, una scheda o un programma di allenamento.
  In "plan_request" riscrivi la richiesta completa e autosufficiente (obiettivo, discipline, giorni disponibili,
  vincoli e preferenze emersi nella conversazione). "weeks" = durata in settimane (1-16; se non indicata scegli tu
  in base all'obiettivo, es. fino alla gara se vicina, altrimenti 4). "start_date" = YYYY-MM-DD se indicata, altrimenti null.
- "adapt_plan": l'atleta chiede di adattare, modificare, spostare o alleggerire allenamenti pianificati, oppure
  riferisce sensazioni (stanchezza, dolori, poco tempo, ottima forma…) chiedendo cosa fare. In "adapt_request"
  riporta sensazioni e richiesta in modo completo. "days_ahead" = quanti giorni da oggi considerare (1-14, default 7).
- "none": in tutti gli altri casi (domande, analisi, chiacchiere). È il valore predefinito.
Se avvii un'azione, "reply" è un messaggio breve (1-3 frasi) che spiega cosa stai preparando: il piano o le
modifiche verranno generati subito dopo e mostrati all'atleta per conferma. Altrimenti "reply" è la risposta
completa in Markdown. I campi non pertinenti all'azione scelta vanno a null."""

CHAT_SCHEMA = {
    "type": "object",
    "properties": {
        "reply": {"type": "string"},
        "action": {"type": "string", "enum": ["none", "create_plan", "adapt_plan"]},
        "plan_request": _nullable_str,
        "weeks": _nullable_int,
        "start_date": _nullable_str,
        "adapt_request": _nullable_str,
        "days_ahead": _nullable_int,
    },
    "required": ["reply", "action", "plan_request", "weeks", "start_date", "adapt_request", "days_ahead"],
    "additionalProperties": False,
}

PROGRAM_SYSTEM = COACH_SYSTEM + """

Ora devi impostare la struttura di un piano di allenamento di più settimane (macro/mesociclo), che verrà poi
dettagliato settimana per settimana in schede. Regole:
- Una voce per ogni settimana richiesta, nell'ordine, con: numero, fase (es. Base, Costruzione, Specifico,
  Scarico, Tapering, Gara), focus della settimana (1-2 frasi operative: sedute chiave, distribuzione discipline),
  ore totali obiettivo e note di progressione.
- Parti dal volume reale attuale dell'atleta, progressione graduale, settimana di scarico ogni 3-4, tapering se
  la gara cade nel periodo.
- Nel campo summary spiega in 3-5 frasi la logica complessiva del piano."""

PROGRAM_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "goal": {"type": "string"},
        "summary": {"type": "string"},
        "weeks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "week": {"type": "integer"},
                    "phase": {"type": "string"},
                    "focus": {"type": "string"},
                    "target_hours": _nullable_num,
                    "notes": _nullable_str,
                },
                "required": ["week", "phase", "focus", "target_hours", "notes"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["title", "goal", "summary", "weeks"],
    "additionalProperties": False,
}

ADAPT_SYSTEM = COACH_SYSTEM + """

Ora devi adattare le sessioni pianificate dell'atleta in base a sensazioni, imprevisti o richieste.
Riceverai l'elenco delle sessioni pianificate (con il loro id) e il messaggio dell'atleta. Regole:
- Cambia solo ciò che serve. Per ogni modifica scegli action:
  "modify" (planned_id obbligatorio; riporta tutti i campi della sessione aggiornata, anche quelli invariati),
  "delete" (planned_id obbligatorio, altri campi null), "add" (planned_id null, nuova sessione completa).
- Spostare una sessione = "modify" con la nuova data.
- Per "modify" e "add" riporta anche la struttura della seduta aggiornata:
{STRUCTURE_RULES}
  Se nel "modify" la struttura non cambia, ricopiala uguale.
- Stanchezza, sonno scarso, dolori lievi, ACWR alto → riduci volume e/o intensità, sostituisci con recupero attivo
  o riposo, sposta la qualità più avanti. Dolore acuto o sintomi anomali → riposo e consiglia un medico/fisioterapista.
  Ottime sensazioni → puoi confermare il piano o aumentare leggermente, mai salti di carico.
- Non toccare le sessioni già completate. Date nel formato YYYY-MM-DD, non nel passato.
- "reason": una frase per ogni modifica. "summary": 2-4 frasi per l'atleta su cosa cambi e perché.
- Se non serve alcuna modifica, changes vuoto e spiega il motivo nel summary."""

ADAPT_SYSTEM = ADAPT_SYSTEM.replace("{STRUCTURE_RULES}", STRUCTURE_RULES)

ADAPT_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "changes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["modify", "delete", "add"]},
                    "planned_id": _nullable_int,
                    "date": _nullable_str,
                    "sport": {"type": ["string", "null"], "enum": ["run", "swim", "bike", "gym", None]},
                    "title": _nullable_str,
                    "description": _nullable_str,
                    "target_duration_min": _nullable_int,
                    "target_distance_km": _nullable_num,
                    "intensity": {"type": ["string", "null"], "enum": ["recupero", "facile", "medio", "intenso", None]},
                    "exercises": {"type": "array", "items": EXERCISE_ITEM},
                    "blocks": {"type": "array", "items": BLOCK_ITEM},
                    "reason": {"type": "string"},
                },
                "required": [
                    "action", "planned_id", "date", "sport", "title", "description", "target_duration_min",
                    "target_distance_km", "intensity", "exercises", "blocks", "reason",
                ],
                "additionalProperties": False,
            },
        },
    },
    "required": ["summary", "changes"],
    "additionalProperties": False,
}


STRUCTURE_SYSTEM = """Trasformi le descrizioni testuali di sedute di allenamento pianificate in una struttura chiara,
SENZA cambiarne il contenuto: stessi esercizi, serie, ripetizioni, carichi, recuperi, distanze, ritmi e durate.
Non inventare valori assenti (usa null). Per ogni sessione ricevuta restituisci il suo id e:
""" + STRUCTURE_RULES + """
- "description": le sole note utili che non stanno nella struttura (obiettivo, avvertenze, regole di sicurezza),
  al massimo 2 frasi; stringa vuota se non resta nulla.
Rispondi in italiano."""

STRUCTURE_SCHEMA = {
    "type": "object",
    "properties": {
        "sessions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "description": {"type": "string"},
                    "exercises": {"type": "array", "items": EXERCISE_ITEM},
                    "blocks": {"type": "array", "items": BLOCK_ITEM},
                },
                "required": ["id", "description", "exercises", "blocks"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["sessions"],
    "additionalProperties": False,
}

DIARY_SYSTEM = """Ricostruisci gli allenamenti svolti in una giornata a partire dai messaggi che l'atleta ha scritto
al suo bot Telegram durante la giornata, in modo veloce e non strutturato (spesso tra una serie e l'altra).
Rispondi solo con il JSON richiesto.

Come leggere i messaggi (ognuno ha numero e ora):
- «inizio …» / «fine …» delimitano una sessione: la durata è la differenza tra le due ore, salvo durata
  scritta esplicitamente («fine 60 min»). Senza «fine», stima la durata dal primo all'ultimo messaggio
  della sessione solo se plausibile, altrimenti null. Lo sport si deduce da «inizio corsa», dagli esercizi ecc.
- Palestra: una serie può essere scritta per messaggio («squat 8 60kg», «8 65» = altra serie dell'ultimo
  esercizio, «+1»/«ancora» = ripete l'ultima serie, «+3» = tre volte) oppure un esercizio intero
  («panca 4x10 50kg»). Nomi scritti in modi diversi o abbreviati («squat», «Squat bilanciere») sono lo stesso
  esercizio: usa un nome chiaro e coerente, con l'iniziale maiuscola.
- Nel risultato ogni elemento di "exercises" è una riga «serie × ripetizioni @ carico»: unisci le serie
  consecutive dello stesso esercizio con stesse ripetizioni e carico (sets = quante); se cambia il carico o
  le ripetizioni crea un'altra riga con lo stesso nome, nell'ordine di esecuzione. Corpo libero → weight_kg 0.
  Esercizi a tempo (plank 60s): reps = secondi e notes = "a tempo (secondi)".
- Corsa/bici/nuoto: distanze in km (nuoto 1500 m = 1.5), durata in secondi.
- Sensazioni e commenti («gambe pesanti», «ultima serie durissima») vanno in notes dell'allenamento e
  servono a stimare l'RPE (1-10) solo se deducibile.
- Più sessioni nella stessa giornata (es. corsa al mattino e palestra la sera) → più allenamenti.
- La data di ogni allenamento è quella fornita, salvo il testo dica chiaramente altro («ieri ho corso…»).
- Messaggi che non descrivono allenamenti (domande, chiacchiere, richieste al coach): mettine il numero in
  "ignored". Non inventare esercizi, serie o valori che non ci sono.
- In "comments" segnala in una o due frasi brevi i dubbi (es. «carico della 3ª serie di panca non chiaro»),
  altrimenti stringa vuota."""

_diary_workout = {**PARSE_SCHEMA["properties"]["workouts"]["items"]}
_diary_workout["properties"] = {**_diary_workout["properties"], "exercises": {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "sets": _nullable_int,
            "reps": _nullable_int,
            "weight_kg": _nullable_num,
            "notes": _nullable_str,
        },
        "required": ["name", "sets", "reps", "weight_kg", "notes"],
        "additionalProperties": False,
    },
}}

DIARY_SCHEMA = {
    "type": "object",
    "properties": {
        "workouts": {"type": "array", "items": _diary_workout},
        "ignored": {"type": "array", "items": {"type": "integer"}},
        "comments": {"type": "string"},
    },
    "required": ["workouts", "ignored", "comments"],
    "additionalProperties": False,
}
