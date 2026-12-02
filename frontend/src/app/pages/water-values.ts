import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ApiService, WaterEntry, WaterParam, WaterSeries, fmt } from '../core/api';
import { ago, parseNum, remText, targetText, toLocalInput } from '../core/format';
import { ReminderStore } from '../core/reminders';
import { ThemeService } from '../core/session';
import { EChart, chartColors } from '../ui/echart';

const RANGES = [{ key: '30d', label: '30 Tage' }, { key: '90d', label: '90 Tage' }, { key: '1y', label: '1 Jahr' }, { key: 'all', label: 'Alles' }];
const dt = new Intl.DateTimeFormat('de-DE', { day: '2-digit', month: '2-digit', year: '2-digit', hour: '2-digit', minute: '2-digit' });
const dayFmt = new Intl.DateTimeFormat('de-DE', { day: '2-digit', month: '2-digit' });

@Component({
  selector: 'app-water-values',
  imports: [FormsModule, EChart],
  template: `
    @if (error()) { <p class="alert" role="alert">{{ error() }}</p> }

    <div class="bar">
      <button class="btn" type="button" (click)="toggleForm()">{{ showForm() ? 'Schließen' : 'Werte eintragen' }}</button>
    </div>

    @if (showForm()) {
      <form class="card form" (ngSubmit)="save()">
        <h2>Messwerte eintragen</h2>
        <label class="when">Zeitpunkt <input type="datetime-local" name="when" [(ngModel)]="formTime" /></label>
        <div class="fields">
          @for (p of active(); track p.key) {
            <label>{{ p.name }}{{ p.unit ? ' (' + p.unit + ')' : '' }}
              <input inputmode="decimal" autocomplete="off" [name]="p.key" [ngModel]="inputs()[p.key] ?? ''" (ngModelChange)="setInput(p.key, $event)"
                     [placeholder]="p.last ? fmtN(p.last.value, p.decimals) : ''" />
            </label>
          }
        </div>
        <p class="muted small">Nur ausgefüllte Felder werden gespeichert. Komma oder Punkt sind beide möglich.</p>
        @if (formError()) { <p class="err" role="alert">{{ formError() }}</p> }
        <button class="btn" type="submit" [disabled]="saving()">Speichern</button>
      </form>
    }

    <section class="tiles">
      @for (p of active(); track p.key) {
        <button type="button" class="card tile" [class.sel]="selected() === p.key" [attr.data-status]="p.status" (click)="select(p.key)">
          <span class="name">{{ p.name }}</span>
          <strong>{{ p.last ? fmtN(p.last.value, p.decimals) : '–' }}<small>{{ p.unit ? ' ' + p.unit : '' }}</small></strong>
          <span class="muted sub">{{ p.last ? ago(p.last.t) : 'noch kein Wert' }}</span>
          @if (target(p); as t) { <span class="muted sub">{{ t }}</span> }
          @if (p.reminder && p.reminder.state !== 'ok') { <span class="badge" [attr.data-state]="p.reminder.state">{{ rem(p) }}</span> }
        </button>
      } @empty {
        @if (loaded()) { <p class="card muted">Keine Parameter aktiv. Unter „Parameter“ lassen sich welche anlegen.</p> }
      }
    </section>

    @if (sel(); as p) {
      <section class="card">
        <div class="head">
          <h2>{{ p.name }}</h2>
          <div class="chips" role="group" aria-label="Zeitraum">
            @for (r of ranges; track r.key) { <button type="button" [class.on]="range() === r.key" (click)="setRange(r.key)">{{ r.label }}</button> }
          </div>
        </div>
        <div class="chart-box">
          @if (chartOption(); as opt) { <app-echart [option]="opt" /> }
        </div>
        @if (series()?.points?.length === 0) { <p class="muted">Für diesen Zeitraum gibt es keine Werte.</p> }
        @if (series()?.stats; as st) {
          <p class="muted small">Tiefstwert {{ fmtN(st.min, p.decimals) }} · Mittelwert {{ fmtN(st.avg, p.decimals) }} · Höchstwert {{ fmtN(st.max, p.decimals) }} {{ p.unit }}</p>
        }
        @if (rem(p)) { <p class="small" [attr.data-state]="p.reminder?.state">{{ rem(p) }} <span class="muted">(alle {{ p.interval_days }} Tage)</span></p> }
      </section>

      <section class="card">
        <h2>Letzte Einträge: {{ p.name }}</h2>
        @if (entries().length === 0) { <p class="muted">Noch keine Einträge.</p> }
        <ul>
          @for (e of entries(); track e.t) {
            <li>
              @if (editing()?.t === e.t) {
                <div class="edit">
                  <input inputmode="decimal" [(ngModel)]="editValue" aria-label="Wert" />
                  <input type="datetime-local" [(ngModel)]="editTime" aria-label="Zeitpunkt" />
                  <button class="btn" type="button" (click)="applyEdit(e)">Speichern</button>
                  <button class="link" type="button" (click)="editing.set(null)">Abbrechen</button>
                </div>
              } @else {
                <span class="muted when">{{ dt(e.t) }}</span>
                <b>{{ fmtN(e.value, p.decimals) }} {{ p.unit }}</b>
                <span class="acts">
                  <button type="button" class="link" (click)="startEdit(e, p)">Ändern</button>
                  @if (deleting() === e.t) {
                    <button type="button" class="link danger" (click)="remove(e)">Wirklich löschen</button>
                  } @else {
                    <button type="button" class="link" (click)="deleting.set(e.t)">Löschen</button>
                  }
                </span>
              }
            </li>
          }
        </ul>
      </section>
    }
  `,
  styles: `
    h2 { font-size: 1.1rem; margin-bottom: 12px; }
    .alert { padding: 12px 16px; border-radius: 14px; background: var(--card); border: 1px solid var(--alarm); }
    .bar { margin-bottom: 14px; }
    .card { margin-bottom: 18px; }
    .form { display: grid; gap: 12px; max-width: 760px; }
    .form h2 { margin: 0; }
    .fields { display: grid; gap: 12px; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); }
    label { display: grid; gap: 4px; font-size: 0.9rem; color: var(--muted); }
    input { background: transparent; border: 1px solid var(--card-edge); border-radius: 12px; padding: 10px 12px; min-height: 46px; color: var(--text); width: 100%; }
    .when { max-width: 260px; }
    .err { margin: 0; color: var(--alarm); }
    .small { font-size: 0.85rem; margin: 8px 0 0; }
    .tiles { display: grid; gap: 14px; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); margin-bottom: 18px; }
    .tile { display: grid; gap: 2px; text-align: left; padding: 14px 16px; margin: 0; cursor: pointer; color: var(--text);
      border-left: 5px solid var(--card-edge); }
    .tile[data-status='ok'] { border-left-color: var(--accent); }
    .tile[data-status='warn'] { border-left-color: var(--warn); }
    .tile[data-status='alarm'] { border-left-color: var(--alarm); }
    .tile.sel { outline: 2px solid var(--accent); outline-offset: 1px; }
    .tile .name { font-weight: 500; }
    .tile strong { font-family: var(--font-display); font-size: 1.8rem; letter-spacing: -0.02em; }
    .tile small { font-size: 0.9rem; color: var(--muted); font-weight: 500; }
    .sub { font-size: 0.82rem; }
    .badge { margin-top: 6px; font-size: 0.78rem; padding: 2px 10px; border-radius: 999px; border: 1px solid var(--warn); color: var(--warn); justify-self: start; }
    .badge[data-state='overdue'] { border-color: var(--alarm); color: var(--alarm); }
    p[data-state='overdue'] { color: var(--alarm); }
    p[data-state='soon'] { color: var(--warn); }
    .head { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 8px; }
    .head h2 { margin: 0; }
    .chips { display: flex; gap: 8px; flex-wrap: wrap; }
    .chips button { background: transparent; border: 1px solid var(--card-edge); border-radius: 999px; padding: 6px 14px; min-height: 40px; color: var(--muted); }
    .chips button.on { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); font-weight: 700; }
    .chart-box { height: 300px; }
    ul { list-style: none; margin: 0; padding: 0; }
    li { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; padding: 10px 0; border-top: 1px solid var(--card-edge); }
    .when { min-width: 130px; font-size: 0.9rem; }
    .acts { margin-left: auto; display: flex; gap: 14px; }
    .link { background: none; border: 0; padding: 8px 0; color: var(--accent); min-height: 40px; }
    .link.danger { color: var(--alarm); }
    .edit { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; width: 100%; }
    .edit input { width: auto; flex: 1 1 130px; }
  `,
})
export class WaterValues implements OnInit {
  private api = inject(ApiService);
  private theme = inject(ThemeService);
  private reminderStore = inject(ReminderStore);
  ranges = RANGES;
  params = signal<WaterParam[]>([]);
  loaded = signal(false);
  selected = signal<string | null>(null);
  range = signal('90d');
  series = signal<WaterSeries | null>(null);
  entries = signal<WaterEntry[]>([]);
  error = signal('');
  showForm = signal(false);
  formTime = toLocalInput(new Date());
  inputs = signal<Record<string, string>>({});
  saving = signal(false);
  formError = signal('');
  editing = signal<WaterEntry | null>(null);
  deleting = signal<number | null>(null);
  editValue = '';
  editTime = '';
  fmtN = fmt;
  ago = ago;
  dt = (t: number) => dt.format(t);
  rem = (p: WaterParam) => remText(p.reminder);

  active = computed(() => this.params().filter((p) => p.enabled));
  sel = computed(() => this.params().find((p) => p.key === this.selected()) ?? null);

  ngOnInit() { this.load(true); }

  private load(first = false) {
    this.reminderStore.load();
    this.api.waterParams().subscribe({
      next: (ps) => {
        this.params.set(ps);
        this.loaded.set(true);
        if (first || !ps.some((p) => p.key === this.selected())) this.selected.set(ps.find((p) => p.enabled)?.key ?? null);
        this.loadDetail();
      },
      error: () => this.error.set('Die Wasserwerte konnten nicht geladen werden.'),
    });
  }

  private loadDetail() {
    const key = this.selected();
    if (!key) { this.series.set(null); this.entries.set([]); return; }
    this.api.waterSeries(key, this.range()).subscribe({
      next: (s) => { this.series.set(s); this.error.set(''); },
      error: (e) => this.error.set(e.error?.detail ?? 'Der Verlauf konnte nicht geladen werden.'),
    });
    this.api.waterEntries(key, 8).subscribe({ next: (e) => this.entries.set(e), error: () => this.entries.set([]) });
  }

  select(key: string) { this.selected.set(key); this.editing.set(null); this.deleting.set(null); this.loadDetail(); }
  setRange(r: string) { this.range.set(r); this.loadDetail(); }
  toggleForm() { this.showForm.update((v) => !v); this.formTime = toLocalInput(new Date()); this.formError.set(''); }
  setInput(key: string, v: string) { this.inputs.update((i) => ({ ...i, [key]: v })); }

  target = (p: WaterParam) => targetText(p);

  save() {
    const values: Record<string, number> = {};
    for (const [key, raw] of Object.entries(this.inputs())) {
      if (raw.trim() === '') continue;
      const n = parseNum(raw);
      if (n === null) { this.formError.set(`„${raw}“ ist keine gültige Zahl.`); return; }
      values[key] = n;
    }
    if (!Object.keys(values).length) { this.formError.set('Bitte mindestens einen Wert eintragen.'); return; }
    const t = new Date(this.formTime).getTime();
    if (isNaN(t)) { this.formError.set('Bitte einen gültigen Zeitpunkt wählen.'); return; }
    this.saving.set(true);
    this.api.addValues(t, values).subscribe({
      next: () => { this.saving.set(false); this.inputs.set({}); this.showForm.set(false); this.load(); },
      error: (e) => { this.saving.set(false); this.formError.set(e.error?.detail ?? 'Speichern fehlgeschlagen.'); },
    });
  }

  startEdit(e: WaterEntry, p: WaterParam) {
    this.deleting.set(null);
    this.editing.set(e);
    this.editValue = fmt(e.value, p.decimals);
    this.editTime = toLocalInput(new Date(e.t));
  }

  applyEdit(e: WaterEntry) {
    const v = parseNum(this.editValue), t = new Date(this.editTime).getTime();
    if (v === null || isNaN(t)) { this.error.set('Bitte einen gültigen Wert und Zeitpunkt eingeben.'); return; }
    this.api.editValue(e.key, e.t, v, t).subscribe({
      next: () => { this.editing.set(null); this.error.set(''); this.load(); },
      error: (err) => this.error.set(err.error?.detail ?? 'Ändern fehlgeschlagen.'),
    });
  }

  remove(e: WaterEntry) {
    this.deleting.set(null);
    this.api.deleteValue(e.key, e.t).subscribe({ next: () => this.load(), error: (err) => this.error.set(err.error?.detail ?? 'Löschen fehlgeschlagen.') });
  }

  chartOption = computed(() => {
    const s = this.series();
    this.theme.mode();
    if (!s) return null;
    const c = chartColors();
    const accent = getComputedStyle(document.documentElement).getPropertyValue('--accent').trim();
    const vals = s.points.map((p) => p[1]);
    const lo = Math.min(...vals, s.target_min ?? Infinity, s.target_value ?? Infinity), hi = Math.max(...vals, s.target_max ?? -Infinity, s.target_value ?? -Infinity);
    const pad = Math.max((hi - lo) * 0.15, 0.1);
    const yMin = isFinite(lo) ? lo - pad : 0, yMax = isFinite(hi) ? hi + pad : 1;
    const band = s.target_min !== null || s.target_max !== null
      ? [[{ yAxis: s.target_min ?? yMin }, { yAxis: s.target_max ?? yMax }]] : [];
    const d = s.decimals;
    return {
      animationDuration: 400,
      grid: { left: 48, right: 14, top: 14, bottom: 28 },
      tooltip: { trigger: 'axis', backgroundColor: c.deep, borderColor: c.edge, textStyle: { color: c.text },
        formatter: (ps: any) => `${dt.format(ps[0].value[0])}<br/><b>${fmt(ps[0].value[1], d)} ${s.unit}</b>` },
      xAxis: { type: 'time', axisLine: { lineStyle: { color: c.edge } }, axisTick: { show: false },
        axisLabel: { color: c.muted, hideOverlap: true, formatter: (v: number) => dayFmt.format(v) }, splitLine: { show: false } },
      yAxis: { type: 'value', min: +yMin.toFixed(4), max: +yMax.toFixed(4), axisLabel: { color: c.muted, formatter: (v: number) => fmt(v, Math.min(d, 2)) },
        splitLine: { lineStyle: { color: c.edge, type: 'dashed' } } },
      series: [{
        type: 'line', data: s.points, symbolSize: 8, lineStyle: { width: 2.5, color: accent }, itemStyle: { color: accent },
        markLine: s.target_value !== null
          ? { silent: true, symbol: 'none', lineStyle: { type: 'dashed', color: c.muted }, data: [{ yAxis: s.target_value }],
              label: { color: c.muted, formatter: `Ziel ${fmt(s.target_value, d)}`, position: 'insideEndTop' } }
          : undefined,
        markArea: { silent: true, itemStyle: { color: getComputedStyle(document.documentElement).getPropertyValue('--band').trim() }, data: band },
      }],
    };
  });
}
