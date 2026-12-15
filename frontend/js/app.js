/* Training Hub — logica frontend (Alpine.js + Chart.js) */

const SPORTS = {
  swim: { label: 'Nuoto' },
  bike: { label: 'Bici' },
  run: { label: 'Corsa' },
  gym: { label: 'Palestra' },
};
const SPORT_KEYS = ['swim', 'bike', 'run', 'gym']; // ordine fisso = ordine colori categoriali
const RUN_TYPES = ['Lento', 'Ripetute', 'Lungo', 'Gara', 'Altro'];
const BIKE_TYPES = ['Strada', 'Rulli', 'MTB', 'Gara'];
const SWIM_STYLES = ['Stile libero', 'Rana', 'Dorso', 'Farfalla', 'Misti'];
const POOLS = ['25m', '50m', 'Acque libere'];
const GYM_FOCUS = ['Forza gambe', 'Core', 'Upper body', 'Full body', 'Mobilità', 'Condizionamento'];
const DAY_NAMES = ['lunedì', 'martedì', 'mercoledì', 'giovedì', 'venerdì', 'sabato', 'domenica'];

// Istanze Chart.js fuori da Alpine (i proxy reattivi non vanno d'accordo con Chart.js)
const charts = {};

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...opts,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  });
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    let msg = data.detail || res.statusText;
    if (Array.isArray(msg)) msg = msg.map(e => `${e.loc?.slice(-1)[0]}: ${e.msg}`).join('; ');
    throw new Error(msg);
  }
  return data;
}

const isoDate = d => {
  const z = new Date(d.getTime() - d.getTimezoneOffset() * 60000);
  return z.toISOString().slice(0, 10);
};
const numOrNull = v => (v === '' || v === null || v === undefined || isNaN(Number(v)) ? null : Number(v));
const intOrNull = v => (numOrNull(v) === null ? null : Math.round(Number(v)));
const cssVar = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const PHASE_KIND = ph => (/riscald|attiv|mobil/i.test(ph) ? 'warm' : /defat|cool|stretch|recuper/i.test(ph) ? 'cool' : 'main');

function parseDuration(str) {
  if (!str) return null;
  const s = String(str).trim();
  if (/^\d+$/.test(s)) return Number(s) * 60; // solo minuti
  const parts = s.split(':').map(Number);
  if (parts.some(isNaN)) return null;
  if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
  if (parts.length === 2) return parts[0] * 60 + parts[1]; // mm:ss
  return null;
}

function app() {
  return {
    SPORTS, RUN_TYPES, BIKE_TYPES, SWIM_STYLES, POOLS, GYM_FOCUS,
    sportKeys: SPORT_KEYS,
    tabs: [
      { id: 'dashboard', label: 'Dashboard' },
      { id: 'workouts', label: 'Allenamenti' },
      { id: 'diary', label: 'Diario' },
      { id: 'plan', label: 'Piano' },
      { id: 'coach', label: 'AI Coach' },
      { id: 'settings', label: 'Impostazioni' },
    ],
    tab: 'dashboard',
    status: null,
    isOff: false,
    toast: null,
    // dashboard
    weeks: 12, summary: null, distSport: 'run',
    // allenamenti
    workouts: [], filterSport: '', form: null,
    // diario Telegram
    diary: null, diarySyncing: false, diaryBusy: null,
    // piano
    weekStart: null, planned: [], weekWorkouts: [], plans: [], plannedForm: null, openPlanId: null, sessionView: null, structuring: null,
    adaptForm: null, adaptation: null, adaptLoading: false,
    // coach
    chat: [], chatInput: '', chatLoading: false,
    planReq: { request: '', weeks: 1, start_date: '' }, planDraft: null, planLoading: false,
    planSuggestions: [
      'Piano verso la mezza maratona, 4 uscite di corsa e 1 palestra a settimana',
      'Settimana di scarico',
      'Blocco triathlon bilanciato nelle 3 discipline',
      'Palestra complementare alla corsa 2 volte a settimana',
    ],
    coachSettings: null, coachProvider: 'anthropic', compareMode: false, comparisons: [], planCompare: null,
    athleteProfile: '', compareStats: null,
    // integrazioni
    strava: null, syncing: false,
    // obiettivi
    goals: [], goalTypes: [], goalForm: null,

    async init() {
      try { const t = localStorage.getItem('theme'); if (t) document.documentElement.dataset.theme = t; } catch (e) {}
      this.weekStart = this.monday(new Date());
      const tomorrow = new Date(); tomorrow.setDate(tomorrow.getDate() + 1);
      this.planReq.start_date = isoDate(tomorrow);
      const hash = location.hash.replace('#', '');
      if (this.tabs.some(t => t.id === hash)) this.tab = hash;
      const qs = new URLSearchParams(location.search);
      if (qs.get('strava_ok')) { this.tab = 'settings'; setTimeout(() => this.notify(`Strava collegato (${qs.get('strava_ok')}): importo lo storico in background…`), 300); }
      if (qs.get('strava_error')) { this.tab = 'settings'; setTimeout(() => this.notify('Strava: ' + qs.get('strava_error'), true), 300); }
      if (qs.toString()) history.replaceState(null, '', '/#' + this.tab);
      await Promise.all([this.loadStatus(), this.loadGoalTypes(), this.loadCoachSettings()]);
      this.go(this.tab);
      window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => this.renderCharts());
    },

    go(id) {
      this.tab = id;
      location.hash = id;
      if (id === 'dashboard') this.loadSummary();
      if (id === 'workouts') this.loadWorkouts();
      if (id === 'diary') this.loadDiary();
      if (id === 'plan') { this.loadPlan(); this.loadPlans(); }
      if (id === 'coach') this.loadChat();
      if (id === 'settings') { this.loadGoals(); this.loadStatus(); this.loadStrava(); this.loadCoachSettings(); this.loadCompareStats(); }
    },

    notify(text, error = false) {
      this.toast = { text, error };
      clearTimeout(this._tt);
      this._tt = setTimeout(() => (this.toast = null), error ? 6000 : 3000);
    },

    toggleTheme() {
      const dark = document.documentElement.dataset.theme
        ? document.documentElement.dataset.theme === 'dark'
        : window.matchMedia('(prefers-color-scheme: dark)').matches;
      const next = dark ? 'light' : 'dark';
      document.documentElement.dataset.theme = next;
      try { localStorage.setItem('theme', next); } catch (e) {}
      this.renderCharts();
    },

    async loadStatus() { try { this.status = await api('/api/system/status'); } catch (e) {} },

    async shutdown() {
      if (!confirm("Spegnere Training Hub (server web e bot Telegram)?")) return;
      try { await api('/api/system/shutdown', { method: 'POST' }); this.isOff = true; }
      catch (e) { this.notify('Errore: ' + e.message, true); }
    },

    // ---------------- Formattazione ----------------
    fmtDuration(sec) {
      if (!sec) return '–';
      const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = Math.round(sec % 60);
      return h ? `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}` : `${m}:${String(s).padStart(2, '0')}`;
    },
    fmtHours(h) { const hh = Math.floor(h), mm = Math.round((h - hh) * 60); return `${hh}h${String(mm).padStart(2, '0')}`; },
    fmtPace(minutes) { if (!minutes) return '–'; let m = Math.floor(minutes), s = Math.round((minutes - m) * 60); if (s === 60) { m++; s = 0; } return `${m}:${String(s).padStart(2, '0')}`; },
    fmtNum(n) { return Number(n).toLocaleString('it-IT', { maximumFractionDigits: 1 }); },
    fmtDist(sport, km) { return sport === 'swim' ? `${this.fmtNum(km * 1000)} m` : `${this.fmtNum(km)} km`; },
    fmtDate(iso, withDay = false) {
      if (!iso) return '';
      const d = new Date(iso + 'T00:00:00');
      return d.toLocaleDateString('it-IT', withDay ? { weekday: 'short', day: '2-digit', month: 'short' } : { day: '2-digit', month: 'short', year: 'numeric' });
    },
    todayIso() { return isoDate(new Date()); },
    dayName(i) { return DAY_NAMES[i] ?? ''; },
    paceText(w) {
      if (w.pace_min_km) return this.fmtPace(w.pace_min_km) + ' /km';
      if (w.pace_100m_sec) return this.fmtPace(w.pace_100m_sec / 60) + ' /100m';
      if (w.sport === 'bike' && w.speed_kmh) return w.speed_kmh.toFixed(1) + ' km/h' + (w.avg_power_w ? ` · ${w.avg_power_w} W` : '');
      return '–';
    },
    kpiMain(sp) {
      const tw = this.summary.this_week;
      if (sp === 'gym') return this.fmtHours(tw.duration_h.gym);
      return this.fmtDist(sp, tw.distance_km[sp]);
    },
    loadClass() { const z = this.summary.load.zone; return z === 'ottimale' ? 'status-good' : z === 'rischio sovraccarico' ? 'status-bad' : z === 'attenzione' ? 'status-warn' : 'muted'; },
    loadIcon() { const z = this.summary.load.zone; return z === 'ottimale' ? '✓' : z === 'rischio sovraccarico' ? '✕' : z === 'attenzione' ? '!' : '•'; },
    md(text) { return DOMPurify.sanitize(marked.parse(text || '')); },
    providerLabel(p) { return { anthropic: 'Anthropic', openai: 'OpenAI', ollama: 'Ollama', none: 'Disattivato' }[p] || p; },
    sourceLabel(src) { return { strava: 'Strava', fit: 'FIT', telegram: 'Telegram', web: 'Web' }[src] || src; },
    goalLabel(key) { return this.goalTypes.find(t => t.key === key)?.label || key; },
    planTarget(p) {
      const parts = [];
      if (p.target_distance_km) parts.push(this.fmtDist(p.sport, p.target_distance_km));
      if (p.target_duration_min) parts.push(p.target_duration_min + ' min');
      if (p.intensity && !p.title?.includes(p.intensity)) parts.push(p.intensity);
      return parts.join(' · ');
    },

    // ---------------- Dashboard ----------------
    async loadSummary() {
      try {
        this.summary = await api(`/api/stats/summary?weeks=${this.weeks}`);
        this.$nextTick(() => this.renderCharts());
      } catch (e) { this.notify('Errore caricamento statistiche: ' + e.message, true); }
    },

    liftMetricLabel(l) { return { e1rm: 'massimale stimato', weight: 'zavorra max', reps: 'ripetizioni max' }[l.metric]; },
    liftValue(l, v) { return l.metric === 'reps' ? `${this.fmtNum(v)} rip.` : `${this.fmtNum(v)} kg`; },
    liftSet(p) { return p.top_weight ? `${p.top_reps} × ${this.fmtNum(p.top_weight)} kg` : `${p.top_reps} rip.`; },

    renderCharts() {
      if (!this.summary || this.tab !== 'dashboard') return;
      const s = this.summary;
      const text2 = cssVar('--text-2'), grid = cssVar('--grid'), surface = cssVar('--surface');
      Chart.defaults.color = text2;
      Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
      const color = sp => cssVar('--' + sp);
      const weekLabels = s.weekly.map(w => this.fmtDate(w.week_start).replace(/ \d{4}$/, ''));
      const baseScales = (yTitle, reverse = false, yTick = undefined) => ({
        x: { grid: { display: false }, ticks: { maxRotation: 0, autoSkip: true, maxTicksLimit: 8 } },
        y: { grid: { color: grid }, border: { display: false }, reverse, title: { display: !!yTitle, text: yTitle }, ticks: yTick ? { callback: yTick } : {} },
      });
      const tooltip = { backgroundColor: cssVar('--surface-2'), titleColor: cssVar('--text'), bodyColor: cssVar('--text'), borderColor: cssVar('--border'), borderWidth: 1, padding: 10 };
      const make = (id, cfg) => {
        charts[id]?.destroy();
        const el = document.getElementById(id);
        if (el) charts[id] = new Chart(el, cfg);
      };
      const barStyle = c => ({ backgroundColor: c, borderColor: surface, borderWidth: 2, borderSkipped: false, borderRadius: 4, maxBarThickness: 28 });

      // 1) Ore settimanali impilate per disciplina
      make('chVolume', {
        type: 'bar',
        data: { labels: weekLabels, datasets: SPORT_KEYS.map(sp => ({ label: SPORTS[sp].label, data: s.weekly.map(w => w.duration_h[sp]), ...barStyle(color(sp)), borderRadius: 0 })) },
        options: {
          maintainAspectRatio: false, interaction: { mode: 'index', intersect: false },
          plugins: { legend: { display: false }, tooltip: { ...tooltip, callbacks: { label: c => ` ${c.dataset.label}: ${this.fmtHours(c.raw)}`, footer: items => 'Totale: ' + this.fmtHours(items.reduce((a, i) => a + i.raw, 0)) } } },
          scales: { ...baseScales('ore'), x: { ...baseScales().x, stacked: true }, y: { ...baseScales('ore').y, stacked: true } },
        },
      });

      // 2) Distanza settimanale per la disciplina selezionata
      const ds = this.distSport;
      make('chDistance', {
        type: 'bar',
        data: { labels: weekLabels, datasets: [{ label: SPORTS[ds].label, data: s.weekly.map(w => ds === 'swim' ? Math.round(w.distance_km[ds] * 1000) : w.distance_km[ds]), ...barStyle(color(ds)) }] },
        options: {
          maintainAspectRatio: false,
          plugins: { legend: { display: false }, tooltip: { ...tooltip, callbacks: { label: c => ` ${this.fmtNum(c.raw)} ${ds === 'swim' ? 'm' : 'km'}` } } },
          scales: baseScales(ds === 'swim' ? 'metri' : 'km'),
        },
      });

      // 3-6) Trend per sessione (una serie ciascuno, niente legenda)
      const line = (id, sp, points, opts) => make(id, {
        type: 'line',
        data: { labels: points.map(p => this.fmtDate(p.date).replace(/ \d{4}$/, '')), datasets: [{ data: points.map(p => p.value), borderColor: color(sp), backgroundColor: color(sp), borderWidth: 2, pointRadius: 4, pointHoverRadius: 6, pointBorderColor: surface, pointBorderWidth: 2, cubicInterpolationMode: 'monotone' }] },
        options: {
          maintainAspectRatio: false, interaction: { mode: 'nearest', axis: 'x', intersect: false },
          plugins: { legend: { display: false }, tooltip: { ...tooltip, callbacks: { label: c => ' ' + opts.fmt(c.raw, points[c.dataIndex]) } } },
          scales: baseScales(opts.yTitle, opts.reverse, opts.tick),
        },
      });
      const t = s.trends;
      line('chRunPace', 'run', t.run_pace, { yTitle: 'min/km', reverse: true, tick: v => this.fmtPace(v), fmt: (v, p) => `${this.fmtPace(v)} /km${p.type ? ' · ' + p.type : ''}` });
      line('chSwimPace', 'swim', t.swim_pace.map(p => ({ ...p, value: p.value / 60 })), { yTitle: 'min/100m', reverse: true, tick: v => this.fmtPace(v), fmt: v => `${this.fmtPace(v)} /100m` });
      line('chBike', 'bike', t.bike_speed, { yTitle: 'km/h', fmt: (v, p) => `${v.toFixed(1)} km/h${p.power ? ' · ' + p.power + ' W' : ''}` });
      line('chGym', 'gym', t.gym_tonnage, { yTitle: 'kg', fmt: v => `${this.fmtNum(v)} kg` });

      // Esercizi fondamentali: una linea per esercizio
      for (const l of s.lifts || []) {
        if (!l.sessions.length) { charts['chLift_' + l.key]?.destroy(); continue; }
        line('chLift_' + l.key, 'gym', l.sessions, {
          yTitle: l.metric === 'reps' ? 'rip.' : 'kg',
          fmt: (v, p) => `${this.liftValue(l, v)} · ${this.liftSet(p)}`,
        });
      }

      // 7) Carico settimanale
      make('chLoad', {
        type: 'bar',
        data: { labels: weekLabels, datasets: [{ label: 'Carico', data: s.weekly.map(w => w.load), ...barStyle(cssVar('--accent')) }] },
        options: { maintainAspectRatio: false, plugins: { legend: { display: false }, tooltip: { ...tooltip, callbacks: { label: c => ` Carico: ${this.fmtNum(c.raw)}` } } }, scales: baseScales('sRPE') },
      });
    },

    // ---------------- Allenamenti ----------------
    async loadWorkouts() {
      try { this.workouts = await api('/api/workouts' + (this.filterSport ? `?sport=${this.filterSport}` : '')); }
      catch (e) { this.notify(e.message, true); }
    },

    openWorkoutForm(w = null) {
      if (w) {
        this.form = {
          id: w.id, sport: w.sport, date: w.date,
          duration: w.duration_sec ? this.fmtDuration(w.duration_sec) : '',
          distance: w.distance_km ? (w.sport === 'swim' ? Math.round(w.distance_km * 1000) : w.distance_km) : '',
          avg_hr: w.avg_hr ?? '', max_hr: w.max_hr ?? '', elevation_m: w.elevation_m ?? '', avg_power_w: w.avg_power_w ?? '',
          workout_type: w.workout_type ?? '', swim_style: w.swim_style ?? '', pool_length: w.pool_length ?? '', gym_focus: w.gym_focus ?? '',
          rpe: w.rpe ?? '', notes: w.notes ?? '', title: w.title,
          exercises: (w.exercises || []).map(e => ({ name: e.name, sets: e.sets ?? '', reps: e.reps ?? '', weight_kg: e.weight_kg ?? '', notes: e.notes ?? null })),
          diary: [],
        };
        if (w.source === 'telegram') {
          const form = this.form;
          api(`/api/diary/workout/${w.id}`).then(list => { form.diary = list; }).catch(() => {});
        }
      } else {
        this.form = {
          id: null, sport: 'run', date: this.todayIso(), duration: '', distance: '', avg_hr: '', max_hr: '', elevation_m: '',
          avg_power_w: '', workout_type: '', swim_style: '', pool_length: '', gym_focus: '', rpe: '', notes: '', title: null,
          exercises: [{ name: '', sets: '', reps: '', weight_kg: '' }],
        };
      }
    },

    livePace() {
      const f = this.form; if (!f) return '';
      const sec = parseDuration(f.duration), dist = numOrNull(f.distance);
      if (!sec || !dist) return '';
      if (f.sport === 'run') return `Passo medio: ${this.fmtPace(sec / 60 / dist)} /km · ${(dist / (sec / 3600)).toFixed(1)} km/h`;
      if (f.sport === 'swim') return `Passo medio: ${this.fmtPace(sec / 60 / (dist / 100))} /100m`;
      if (f.sport === 'bike') return `Velocità media: ${(dist / (sec / 3600)).toFixed(1)} km/h`;
      return '';
    },

    // Modulo → corpo API (null se il tempo non è valido)
    workoutBody(f) {
      const duration_sec = parseDuration(f.duration);
      if (f.duration && duration_sec === null) return null;
      const dist = numOrNull(f.distance);
      const sp = f.sport;
      return {
        sport: sp, date: f.date, title: f.title || null, duration_sec,
        distance_km: sp === 'gym' ? null : dist === null ? null : sp === 'swim' ? dist / 1000 : dist,
        avg_hr: sp === 'gym' ? null : intOrNull(f.avg_hr), max_hr: sp === 'gym' ? null : intOrNull(f.max_hr),
        elevation_m: ['run', 'bike'].includes(sp) ? numOrNull(f.elevation_m) : null,
        avg_power_w: sp === 'bike' ? intOrNull(f.avg_power_w) : null,
        workout_type: ['run', 'bike'].includes(sp) ? f.workout_type || null : null,
        swim_style: sp === 'swim' ? f.swim_style || null : null,
        pool_length: sp === 'swim' ? f.pool_length || null : null,
        gym_focus: sp === 'gym' ? f.gym_focus || null : null,
        rpe: intOrNull(f.rpe), notes: f.notes || null,
        exercises: sp === 'gym' ? f.exercises.filter(e => e.name.trim()).map(e => ({ name: e.name.trim(), sets: intOrNull(e.sets), reps: intOrNull(e.reps), weight_kg: numOrNull(e.weight_kg), notes: e.notes || null })) : [],
      };
    },

    async saveWorkout() {
      const f = this.form;
      const body = this.workoutBody(f);
      if (!body) return this.notify('Formato tempo non valido (usa hh:mm:ss o mm:ss)', true);
      try {
        if (f.id) await api(`/api/workouts/${f.id}`, { method: 'PUT', body });
        else await api('/api/workouts', { method: 'POST', body });
        this.form = null;
        this.notify('Allenamento salvato ✓');
        this.go(this.tab);
      } catch (e) { this.notify('Errore: ' + e.message, true); }
    },

    async deleteWorkout(w) {
      if (!confirm(`Eliminare l'allenamento del ${this.fmtDate(w.date)}?`)) return;
      await api(`/api/workouts/${w.id}`, { method: 'DELETE' });
      this.form = null;
      this.go(this.tab);
    },

    // ---------------- Diario Telegram ----------------
    diaryPending() { return this.diary?.days?.length ?? this.status?.diary?.pending_days ?? 0; },
    draftForm(w) {
      return {
        sport: w.sport, date: w.date, title: w.title ?? null,
        duration: w.duration_sec ? this.fmtDuration(w.duration_sec) : '',
        distance: w.distance_km ? (w.sport === 'swim' ? Math.round(w.distance_km * 1000) : w.distance_km) : '',
        avg_hr: w.avg_hr ?? '', max_hr: w.max_hr ?? '', elevation_m: w.elevation_m ?? '', avg_power_w: w.avg_power_w ?? '',
        workout_type: w.workout_type ?? '', swim_style: w.swim_style ?? '', pool_length: w.pool_length ?? '', gym_focus: w.gym_focus ?? '',
        rpe: w.rpe ?? '', notes: w.notes ?? '',
        exercises: (w.exercises || []).map(e => ({ name: e.name, sets: e.sets ?? '', reps: e.reps ?? '', weight_kg: e.weight_kg ?? '', notes: e.notes ?? null })),
      };
    },
    blankDraftWorkout(day, sport) {
      return this.draftForm({ sport, date: day, exercises: sport === 'gym' ? [{ name: '' }] : [] });
    },
    draftTonnage(f) { return f.exercises.reduce((t, e) => t + (numOrNull(e.sets) || 0) * (numOrNull(e.reps) || 0) * (numOrNull(e.weight_kg) || 0), 0); },
    setDiary(res) {
      const same = (a, b) => JSON.stringify(a?.draft?.workouts ?? null) === JSON.stringify(b?.draft?.workouts ?? null);
      const days = (res.days || []).map(d => {
        const prev = this.diary?.days?.find(x => x.day === d.day);  // correzioni in corso: non le perdo
        return { ...d, edit: prev && same(prev, d) ? prev.edit : (d.draft?.workouts || []).map(w => this.draftForm(w)) };
      });
      this.diary = { status: res.status || this.diary?.status || { configured: true }, days };
    },
    async loadDiary() {
      try { this.setDiary(await api('/api/diary')); } catch (e) { this.notify(e.message, true); }
    },
    async syncDiary() {
      this.diarySyncing = true;
      try {
        const res = await api('/api/diary/sync', { method: 'POST' });
        this.setDiary(res);
        const r = res.result;
        this.notify(r.drafted ? `Diario: ${r.drafted} giorni elaborati` : 'Diario: nessun messaggio nuovo da elaborare');
      } catch (e) { this.notify(e.message, true); }
      finally { this.diarySyncing = false; }
    },
    async _diaryAction(d, fn) {
      this.diaryBusy = d.day;
      try { const res = await fn(); this.setDiary(res); return res; }
      catch (e) { this.notify(e.message, true); return null; }
      finally { this.diaryBusy = null; }
    },
    async rebuildDay(d) {
      const dirty = d.edit.length && !confirm('Rielaborare il giorno? Le correzioni non salvate andranno perse.');
      if (dirty) return;
      d.draft = null;  // così la nuova proposta sostituisce le correzioni
      await this._diaryAction(d, () => api(`/api/diary/days/${d.day}/rebuild`, { method: 'POST' }));
    },
    async discardDay(d) {
      if (!confirm(`Scartare i messaggi di ${d.weekday} ${this.fmtDate(d.day)} senza salvare allenamenti?`)) return;
      await this._diaryAction(d, () => api(`/api/diary/days/${d.day}/discard`, { method: 'POST' }));
    },
    async confirmDay(d) {
      const workouts = [];
      for (const f of d.edit) {
        const body = this.workoutBody(f);
        if (!body) return this.notify('Formato tempo non valido (usa hh:mm:ss o mm:ss)', true);
        workouts.push(body);
      }
      if (!workouts.length && !confirm('Nessun allenamento da salvare: chiudere comunque il giorno?')) return;
      const res = await this._diaryAction(d, () => api(`/api/diary/days/${d.day}/confirm`, { method: 'POST', body: { workouts, hash: d.hash } }));
      if (res) this.notify(`Salvati ${res.created.length} allenamenti` + (res.merged.length ? `, ${res.merged.length} uniti a quelli già presenti` : '') + ' ✓');
    },
    async skipMsg(m, skipped) {
      const d = this.diary.days.find(x => x.messages.includes(m));
      await this._diaryAction(d, () => api(`/api/diary/messages/${m.id}/skip?skipped=${skipped}`, { method: 'POST' }));
    },

    // ---------------- Piano ----------------
    monday(d) { const x = new Date(d); x.setHours(0, 0, 0, 0); const day = (x.getDay() + 6) % 7; x.setDate(x.getDate() - day); return x; },
    weekDays() {
      return Array.from({ length: 7 }, (_, i) => {
        const d = new Date(this.weekStart); d.setDate(d.getDate() + i);
        return { iso: isoDate(d), label: d.toLocaleDateString('it-IT', { weekday: 'short', day: '2-digit', month: 'short' }) };
      });
    },
    weekLabel() { const days = this.weekDays(); return `${this.fmtDate(days[0].iso)} – ${this.fmtDate(days[6].iso)}`; },
    shiftWeek(n) { const d = new Date(this.weekStart); d.setDate(d.getDate() + 7 * n); this.weekStart = d; this.loadPlan(); },

    async loadPlan() {
      const days = this.weekDays();
      const q = `from=${days[0].iso}&to=${days[6].iso}`;
      try {
        [this.planned, this.weekWorkouts] = await Promise.all([api(`/api/planned?${q}`), api(`/api/workouts?${q}`)]);
      } catch (e) { this.notify(e.message, true); }
    },
    async loadPlans() { this.plans = await api('/api/plans'); },

    openPlannedForm(p = null) {
      const nul = v => v ?? '';
      this.plannedForm = p ? { ...p, target_duration_min: nul(p.target_duration_min), target_distance_km: nul(p.target_distance_km), intensity: nul(p.intensity), description: nul(p.description),
          exercises: (p.exercises || []).map(e => ({ name: e.name, sets: nul(e.sets), reps: nul(e.reps), load: nul(e.load), rest: nul(e.rest), notes: nul(e.notes) })),
          blocks: (p.blocks || []).map(b => ({ phase: b.phase, description: b.description, duration_min: nul(b.duration_min), distance_km: nul(b.distance_km), target: nul(b.target) })) }
        : { id: null, date: this.todayIso(), sport: 'run', title: '', description: '', target_duration_min: '', target_distance_km: '', intensity: '', completed: false, exercises: [], blocks: [] };
    },
    plannedBody(p) {
      const exercises = (p.exercises || []).filter(e => e.name?.trim()).map(e => ({ name: e.name.trim(), sets: intOrNull(e.sets), reps: e.reps ? String(e.reps) : null, load: e.load || null, rest: e.rest || null, notes: e.notes || null }));
      const blocks = (p.blocks || []).filter(b => b.description?.trim()).map(b => ({ phase: b.phase || 'Parte centrale', description: b.description.trim(), duration_min: intOrNull(b.duration_min), distance_km: numOrNull(b.distance_km), target: b.target || null }));
      return { date: p.date, sport: p.sport, title: p.title, description: p.description || null, target_duration_min: intOrNull(p.target_duration_min), target_distance_km: numOrNull(p.target_distance_km), intensity: p.intensity || null, completed: !!p.completed, workout_id: p.workout_id ?? null,
        exercises: p.sport === 'gym' ? exercises : [], blocks: p.sport === 'gym' ? [] : blocks };
    },
    async savePlanned() {
      const p = this.plannedForm;
      try {
        if (p.id) await api(`/api/planned/${p.id}`, { method: 'PUT', body: this.plannedBody(p) });
        else await api('/api/planned', { method: 'POST', body: this.plannedBody(p) });
        this.plannedForm = null; this.loadPlan();
      } catch (e) { this.notify(e.message, true); }
    },
    // Allenamento svolto collegato alla sessione pianificata (lo mostra al suo posto nel calendario)
    doneFor(p) { return p.workout_id ? this.weekWorkouts.find(w => w.id === p.workout_id) || null : null; },
    workoutLabel(w) { return w.title || [SPORTS[w.sport].label, w.workout_type || w.gym_focus].filter(Boolean).join(' · '); },
    workoutFacts(w) {
      const pace = this.paceText(w);
      return [w.sport !== 'gym' && w.distance_km ? this.fmtDist(w.sport, w.distance_km) : '', w.duration_sec ? this.fmtDuration(w.duration_sec) : '',
        pace !== '–' ? pace : '', w.rpe ? 'RPE ' + w.rpe : ''].filter(Boolean).join(' · ');
    },
    exerciseSummary(w) {
      const g = {};
      for (const e of w.exercises || []) {
        const x = g[e.name] ||= { sets: 0, top: 0 };
        x.sets += e.sets || 1; x.top = Math.max(x.top, e.weight_kg || 0);
      }
      return Object.entries(g).map(([n, x]) => `${n} · ${x.sets} serie` + (x.top ? ` · max ${this.fmtNum(x.top)} kg` : ''));
    },
    async togglePlanned(p) { await api(`/api/planned/${p.id}`, { method: 'PUT', body: { ...this.plannedBody(p), completed: !p.completed } }); this.loadPlan(); },
    async deletePlanned(p) { if (!confirm('Eliminare la sessione?')) return; await api(`/api/planned/${p.id}`, { method: 'DELETE' }); this.loadPlan(); },
    // ---------------- Visualizzazione strutturata delle sedute ----------------
    sessionStats(s) {
      if (s.exercises?.length) {
        const sets = s.exercises.reduce((t, e) => t + (e.sets || 0), 0);
        return `${s.exercises.length} esercizi` + (sets ? ` · ${sets} serie` : '');
      }
      if (s.blocks?.length) {
        const main = s.blocks.find(b => PHASE_KIND(b.phase) === 'main') || s.blocks[0];
        return main.description;
      }
      return '';
    },
    sessionHtml(s) {
      let html = '';
      if (s.exercises?.length) {
        const rows = s.exercises.map((e, i) => `<tr>
          <td class="sx-n">${i + 1}</td>
          <td><div class="font-semibold">${esc(e.name)}</div>${e.notes ? `<div class="sx-note">${esc(e.notes)}</div>` : ''}</td>
          <td class="sx-num">${e.sets && e.reps ? `${e.sets} × ${esc(e.reps)}` : esc(e.reps || (e.sets ? e.sets + ' serie' : '–'))}</td>
          <td>${esc(e.load || '–')}</td>
          <td class="sx-num">${esc(e.rest || '–')}</td></tr>`).join('');
        html += `<div class="overflow-x-auto"><table class="sx-table"><thead><tr><th>#</th><th>Esercizio</th><th>Serie × rip.</th><th>Carico</th><th>Recupero</th></tr></thead>
          <tbody>${rows}</tbody></table></div><div class="sx-foot">${esc(this.sessionStats(s))}</div>`;
      } else if (s.blocks?.length) {
        const items = s.blocks.map(b => {
          const chips = [b.duration_min ? b.duration_min + ' min' : '', b.distance_km ? this.fmtDist(s.sport, b.distance_km) : '', b.target ? '🎯 ' + b.target : '']
            .filter(Boolean).map(c => `<span class="chip">${esc(c)}</span>`).join('');
          return `<li class="sx-step sx-${PHASE_KIND(b.phase)}" style="--c: var(--${esc(s.sport)})">
            <div class="sx-phase">${esc(b.phase)}</div><div>${esc(b.description)}</div>${chips ? `<div class="sx-chips">${chips}</div>` : ''}</li>`;
        }).join('');
        html += `<ol class="sx-steps">${items}</ol>`;
      }
      if (s.description) html += `<div class="sx-desc${html ? '' : ' sx-desc-only'}">${html ? '💡 ' : ''}${esc(s.description)}</div>`;
      return html;
    },
    intensityClass(i) { return { recupero: 'int-easy', facile: 'int-easy', medio: 'int-mid', intenso: 'int-hard' }[i] || ''; },
    needsStructure(pl) { return pl.sessions.some(s => s.description && !s.exercises?.length && !s.blocks?.length); },
    async structurePlan(pl) {
      this.structuring = pl.id;
      try {
        const r = await api(`/api/coach/structure-sessions?plan_id=${pl.id}&provider=${this.coachProvider}`, { method: 'POST' });
        this.notify(`Schede riorganizzate: ${r.structured} sessioni` + (r.errors.length ? ` · errori: ${r.errors[0]}` : ''), r.errors.length > 0);
        await this.loadPlans(); this.loadPlan();
      } catch (e) { this.notify(e.message, true); }
      finally { this.structuring = null; }
    },
    openSession(s) { this.sessionView = s; },
    async sessionAction(kind) {
      const s = this.sessionView; this.sessionView = null;
      if (kind === 'toggle') { await this.togglePlanned(s); this.loadPlans(); }
      if (kind === 'adapt') this.openAdapt(s);
      if (kind === 'edit') this.openPlannedForm(s);
      if (kind === 'delete') { await this.deletePlanned(s); this.loadPlans(); }
    },
    addFormExercise() { this.plannedForm.exercises.push({ name: '', sets: '', reps: '', load: '', rest: '', notes: '' }); },
    addFormBlock() { this.plannedForm.blocks.push({ phase: this.plannedForm.blocks.length ? 'Parte centrale' : 'Riscaldamento', description: '', duration_min: '', distance_km: '', target: '' }); },

    togglePlanOpen(pl) { this.openPlanId = this.openPlanId === pl.id ? null : pl.id; },
    // Raggruppa le sessioni di un piano (salvato o proposto) per settimana/scheda
    planWeeks(pl) {
      const ss = [...(pl.sessions || [])].sort((a, b) => a.date.localeCompare(b.date));
      if (!pl.weeks?.length) return [{ w: null, sessions: ss }];
      return pl.weeks.map(w => ({ w, sessions: ss.filter(s => s.date >= w.start_date && s.date <= w.end_date) }));
    },
    weekHours(sessions) { const m = sessions.reduce((t, s) => t + (s.target_duration_min || 0), 0); return m ? this.fmtHours(m / 60) : ''; },
    planProgress(pl) { const n = pl.sessions.length; return n ? Math.round(100 * pl.sessions.filter(s => s.completed).length / n) : 0; },

    // ---------------- Adattamento con il coach ----------------
    openAdapt(session = null) { this.adaptForm = { request: '', session, days_ahead: 7 }; },
    async requestAdapt() {
      const f = this.adaptForm; if (!f.request.trim()) return;
      this.adaptLoading = true;
      try {
        const res = await api('/api/coach/adapt', { method: 'POST', body: { request: f.request, session_id: f.session?.id ?? null, days_ahead: f.days_ahead, provider: this.coachProvider } });
        this.adaptForm = null;
        this.showAdaptation(res);
      } catch (e) { this.notify(e.message, true); }
      finally { this.adaptLoading = false; }
    },
    showAdaptation(ad) {
      if (!ad.changes.length) { this.notify(ad.summary || 'Il coach non propone modifiche.'); return; }
      ad.changes.forEach(c => (c.selected = true));
      this.adaptation = ad;
    },
    async applyAdaptation() {
      const changes = this.adaptation.changes.filter(c => c.selected).map(({ selected, before, ...c }) => c);
      try {
        const r = await api('/api/coach/apply-adaptation', { method: 'POST', body: { summary: this.adaptation.summary, changes } });
        this.adaptation = null;
        this.notify(`Calendario aggiornato: ${r.modified} modificate, ${r.added} aggiunte, ${r.deleted} eliminate ✓`);
        if (this.tab === 'plan') { this.loadPlan(); this.loadPlans(); }
        if (this.tab === 'coach') this.loadChat();
      } catch (e) { this.notify(e.message, true); }
    },
    changeAfter(c) { return { ...(c.before || {}), ...Object.fromEntries(Object.entries(c).filter(([k, v]) => v !== null && !(Array.isArray(v) && !v.length) && !['before', 'selected', 'action', 'planned_id', 'reason'].includes(k))) }; },

    async sendPlanTelegram() {
      try { await api('/api/plans/send-telegram', { method: 'POST' }); this.notify('Settimana in corso e successiva inviate su Telegram ✓'); }
      catch (e) { this.notify(e.message, true); }
    },
    async deletePlan(pl) { if (!confirm(`Eliminare la scheda "${pl.title}" e tutte le sue sessioni?`)) return; await api(`/api/plans/${pl.id}`, { method: 'DELETE' }); this.loadPlans(); this.loadPlan(); },

    // ---------------- Coach ----------------
    async loadChat() { try { this.chat = await api('/api/coach/history'); this.scrollChat(); } catch (e) {} },
    scrollChat() { this.$nextTick(() => { const el = document.getElementById('chatScroll'); if (el) el.scrollTop = el.scrollHeight; }); },
    async sendChat() {
      const msg = this.chatInput.trim(); if (!msg || this.chatLoading) return;
      this.chatInput = '';
      if (this.compareMode) {
        this.chatLoading = true; this.scrollChat();
        try { this.comparisons.push(await api('/api/coach/compare', { method: 'POST', body: { message: msg, providers: ['anthropic', 'openai'] } })); }
        catch (e) { this.notify(e.message, true); }
        finally { this.chatLoading = false; this.scrollChat(); }
        return;
      }
      this.chat.push({ id: 'tmp' + Date.now(), role: 'user', content: msg, channel: 'web' });
      await this._ask(async () => {
        const res = await api('/api/coach/chat', { method: 'POST', body: { message: msg, provider: this.coachProvider } });
        if (res.plan_draft) this.openPlanDraft(res.plan_draft);
        if (res.adaptation?.changes?.length) this.showAdaptation(res.adaptation);
      });
    },
    async quick(action) { await this._ask(() => api('/api/coach/quick', { method: 'POST', body: { action, provider: this.coachProvider } }), true); },
    async voteCompare(c, winner) {
      try { await api(`/api/coach/compare/${c.id}/vote`, { method: 'POST', body: { winner } }); c.winner = winner; this.notify('Voto registrato ✓'); }
      catch (e) { this.notify(e.message, true); }
    },
    async comparePlans() {
      this.planLoading = true;
      try {
        this.planCompare = await api('/api/coach/compare-plan', { method: 'POST', body: { request: this.planReq.request, start_date: this.planReq.start_date || null, days: this.planReq.weeks * 7, providers: ['anthropic', 'openai'] } });
      } catch (e) { this.notify(e.message, true); }
      finally { this.planLoading = false; }
    },
    async loadCoachSettings() {
      try {
        this.coachSettings = await api('/api/coach/settings');
        this.coachProvider = this.coachSettings.provider;
        this.athleteProfile = this.coachSettings.athlete_profile || '';
      } catch (e) {}
    },
    async setProvider(p) {
      try { this.coachSettings = await api('/api/coach/settings', { method: 'PUT', body: { provider: p } }); this.coachProvider = p; this.notify('Modello attivo: ' + this.providerLabel(p)); }
      catch (e) { this.notify(e.message, true); }
    },
    async saveProfile() {
      try { await api('/api/coach/settings', { method: 'PUT', body: { athlete_profile: this.athleteProfile } }); this.notify('Profilo atleta salvato ✓'); }
      catch (e) { this.notify(e.message, true); }
    },
    async loadCompareStats() { try { this.compareStats = await api('/api/coach/compare/stats'); } catch (e) {} },
    async _ask(fn, reload = false) {
      this.chatLoading = true; this.scrollChat();
      try { await fn(); await this.loadChat(); }
      catch (e) { this.notify(e.message, true); if (reload) this.loadChat(); }
      finally { this.chatLoading = false; this.scrollChat(); }
    },
    async clearChat() { if (!confirm('Svuotare la conversazione (anche quella Telegram)?')) return; await api('/api/coach/history', { method: 'DELETE' }); this.chat = []; },

    async generatePlan() {
      this.planLoading = true;
      try {
        const plan = await api('/api/coach/generate-program', { method: 'POST', body: { request: this.planReq.request, start_date: this.planReq.start_date || null, weeks: this.planReq.weeks, provider: this.coachProvider } });
        if (!plan.sessions?.length) this.notify('Il coach non ha prodotto sessioni valide, riprova.', true);
        else this.openPlanDraft(plan);
      } catch (e) { this.notify(e.message, true); }
      finally { this.planLoading = false; }
    },
    openPlanDraft(plan) {
      if (plan.warnings?.length) this.notify('Alcune settimane non sono state generate: ' + plan.warnings.join('; '), true);
      this.planDraft = plan;
    },
    removeDraftSession(s) { this.planDraft.sessions = this.planDraft.sessions.filter(x => x !== s); },
    async savePlanDraft() {
      const d = this.planDraft;
      try {
        const saved = await api('/api/plans', { method: 'POST', body: { title: d.title, goal: d.goal, summary: d.summary, created_by: 'ai', weeks: d.weeks || [], sessions: d.sessions } });
        this.openPlanId = saved.id;
        this.planDraft = null;
        this.notify('Piano salvato nel calendario ✓');
        this.weekStart = this.monday(new Date(d.sessions[0]?.date || new Date()));
        this.go('plan');
      } catch (e) { this.notify(e.message, true); }
    },

    // ---------------- Strava / FIT ----------------
    async loadStrava() { try { this.strava = await api('/api/strava/status'); } catch (e) {} },
    async stravaSync(full) {
      this.syncing = true;
      try {
        const r = await api('/api/strava/sync' + (full ? '?full=true' : ''), { method: 'POST' });
        this.notify(`Strava: ${r.created} nuove, ${r.merged} unite, ${r.updated} aggiornate, ${r.skipped} ignorate (non corsa/bici/nuoto)`);
      } catch (e) { this.notify(e.message, true); }
      finally { this.syncing = false; this.loadStrava(); }
    },
    async stravaDisconnect() {
      if (!confirm('Scollegare Strava? Gli allenamenti già importati restano.')) return;
      await api('/api/strava/disconnect', { method: 'POST' }); this.loadStrava();
    },
    async importFit(ev) {
      const files = [...ev.target.files]; if (!files.length) return;
      const fd = new FormData(); files.forEach(f => fd.append('files', f));
      try {
        const res = await fetch('/api/import/fit', { method: 'POST', body: fd });
        const r = await res.json();
        if (!res.ok) throw new Error(r.detail || res.statusText);
        this.notify(`FIT: ${r.created} nuovi, ${r.merged} uniti, ${r.updated} già presenti` + (r.errors.length ? ` · errori: ${r.errors.join('; ')}` : ''), r.errors.length > 0);
      } catch (e) { this.notify('Import FIT fallito: ' + e.message, true); }
      ev.target.value = '';
    },

    // ---------------- Obiettivi ----------------
    async loadGoalTypes() { try { this.goalTypes = await api('/api/goal-types'); } catch (e) {} },
    async loadGoals() { this.goals = await api('/api/goals'); },
    openGoalForm(g = null) {
      this.goalForm = g ? { ...g, target_time: g.target_time ?? '', notes: g.notes ?? '' }
        : { id: null, goal_type: 'marathon', name: '', race_date: '', target_time: '', notes: '', active: true };
    },
    async saveGoal() {
      const g = this.goalForm;
      const body = { goal_type: g.goal_type, name: g.name, race_date: g.race_date, target_time: g.target_time || null, notes: g.notes || null, active: !!g.active };
      try {
        if (g.id) await api(`/api/goals/${g.id}`, { method: 'PUT', body });
        else await api('/api/goals', { method: 'POST', body });
        this.goalForm = null; this.loadGoals();
      } catch (e) { this.notify(e.message, true); }
    },
    async deleteGoal(g) { if (!confirm(`Eliminare l'obiettivo "${g.name}"?`)) return; await api(`/api/goals/${g.id}`, { method: 'DELETE' }); this.loadGoals(); },
  };
}
