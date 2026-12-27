import { ExportButton } from '../ui/export-button';
import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { dtf, t, tl } from '../core/i18n';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { JournalMarkers, markerSeries, markerTooltip, markersNear } from '../core/journal';
import { MarkerToggle } from '../ui/marker-toggle';
import { ApiService, JournalMarker, LabcomStatus, WaterEntry, WaterParam, WaterSeries, WaterTrend, WcMarker, fmt } from '../core/api';
import { WaterChangeMarkers, wcNear, wcSeries, wcTooltip } from '../core/wc-markers';
import { TREND_ARROW, ago, crossText, parseNum, remText, targetText, toLocalInput, trendLabel, trendRate } from '../core/format';
import { ReminderStore } from '../core/reminders';
import { labIssueText, labSource, labStatusText } from '../core/labcom';
import { ThemeService, Session } from '../core/session';
import { EChart, chartColors } from '../ui/echart';
import { Sparkline } from '../ui/sparkline';

const RANGES = [{ key: '30d', label: 'range.30d' }, { key: '90d', label: 'range.90d' }, { key: '1y', label: 'range.1y' }, { key: 'all', label: 'range.all' }];
const dt: { format(d: Date | number): string } = { format: (d) => dtf({ day: '2-digit', month: '2-digit', year: '2-digit', hour: '2-digit', minute: '2-digit' }).format(d) };
const dayFmt: { format(d: Date | number): string } = { format: (d) => dtf({ day: '2-digit', month: '2-digit' }).format(d) };

@Component({
  selector: 'app-water-values',
  imports: [ExportButton, FormsModule, EChart, Sparkline, MarkerToggle],
  template: `
    @if (error()) { <p class="alert" role="alert">{{ error() }}</p> }

    @if (labLine(); as line) {
      <p class="lab" [class.bad]="line.bad" role="status"><span>{{ line.text }}</span>
        @if (session.canEdit()) { <button type="button" class="link" [disabled]="labBusy()" (click)="labRefresh()">{{ tr('lab.refresh') }}</button> }</p>
    }

    @if (session.canEdit()) {
    <div class="bar">
      <button class="btn" type="button" (click)="toggleForm()">{{ showForm() ? tr('water_values.schliessen') : tr('water_values.enter_values') }}</button>
    </div>
    }

    @if (showForm() && session.canEdit()) {
      <form class="card form" (ngSubmit)="save()">
        <h2>{{ tr('water_values.messwerte_eintragen') }}</h2>
        <label class="when">{{ tr('water_changes.zeitpunkt') }} <input type="datetime-local" name="when" [(ngModel)]="formTime" /></label>
        <div class="fields">
          @for (p of active(); track p.key) {
            <label>{{ p.name }}{{ p.unit ? ' (' + p.unit + ')' : '' }}
              <input inputmode="decimal" autocomplete="off" [name]="p.key" [ngModel]="inputs()[p.key] ?? ''" (ngModelChange)="setInput(p.key, $event)"
                     [placeholder]="p.last ? fmtN(p.last.value, p.decimals) : ''" />
            </label>
          }
        </div>
        <p class="muted small">{{ tr('water_values.nur_ausgefuellte_felder_werden') }}</p>
        @if (formError()) { <p class="err" role="alert">{{ formError() }}</p> }
        <button class="btn" type="submit" [disabled]="saving()">{{ tr('schedules.speichern') }}</button>
      </form>
    }

    <section class="tiles">
      @for (p of active(); track p.key) {
        <button type="button" class="card tile" [class.sel]="selected() === p.key" [attr.data-status]="p.status" (click)="select(p.key)">
          <span class="name">{{ p.name }}</span>
          <strong>{{ p.last ? fmtN(p.last.value, p.decimals) : '–' }}<small>{{ p.unit ? ' ' + p.unit : '' }}</small></strong>
          <span class="muted sub">{{ p.last ? ago(p.last.t) : tr('water_values.noch_kein_wert') }}{{ labSource(p.labcom) }}</span>
          @if (labIssue(p); as n) { <span class="sub issue">{{ n }}</span> }
          @if (target(p); as t) { <span class="muted sub">{{ t }}</span> }
          @if (p.trend; as td) {
            <span class="trend" [attr.data-rating]="td.rating"><span class="arrow" aria-hidden="true">{{ arrow(td) }}</span> {{ tLabel(td) }}</span>
          }
          @if ((p.spark?.length ?? 0) > 1) { <app-sparkline class="spark" [points]="p.spark!" [min]="p.target_min" [max]="p.target_max" /> }
          @if (p.reminder && p.reminder.state !== 'ok') { <span class="badge" [attr.data-state]="p.reminder.state">{{ rem(p) }}</span> }
        </button>
      } @empty {
        @if (loaded()) { <p class="card muted">{{ tr('water_values.keine_parameter_aktiv_unter') }}</p> }
      }
    </section>

    @if (sel(); as p) {
      <section class="card">
        <div class="head">
          <h2>{{ p.name }}</h2>
          <div class="chips" role="group" [attr.aria-label]="tr('costs.zeitraum')">
            @for (r of ranges; track r.key) { <button type="button" [class.on]="range() === r.key" (click)="setRange(r.key)">{{ tr(r.label) }}</button> }
            <app-marker-toggle />
            <app-marker-toggle kind="wc" />
          </div>
        </div>
        @if (p.trend; as td) {
          <div class="trendbox" [attr.data-rating]="td.rating">
            <span class="big" aria-hidden="true">{{ arrow(td) }}</span>
            <div>
              <strong>{{ tLabel(td) }}</strong>@if (tRate(td, p); as r) { <span> · {{ r }}</span> }
              @if (td.rating !== 'neutral') { <span class="muted"> · {{ tr('trend.' + td.rating) }}</span> }
              @if (cross(td, p); as c) { <div class="cross">{{ c }}</div> }
              <div class="muted small0">{{ tr('trend.basis', { n: td.n, d: day(td.since) }) }}</div>
            </div>
          </div>
        } @else if (p.last) {
          <p class="muted small0">{{ tr('trend.none') }}</p>
        }
        <div class="chart-box">
          @if (chartOption(); as opt) { <app-echart [option]="opt" (markClick)="openEntry($event)" (wcClick)="openChange($event)" /> }
        </div>
        @if (series()?.points?.length === 0) { <p class="muted">{{ tr('water_values.fuer_diesen_zeitraum_gibt') }}</p> }
        @if (series()?.stats; as st) {
          <p class="muted small">{{ tr('water_values.tiefstwert_mittelwert_hoechstwert', {p0: (fmtN(st.min, p.decimals)), p1: (fmtN(st.avg, p.decimals)), p2: (fmtN(st.max, p.decimals)), p3: (p.unit)}) }}</p>
        }
        @if (rem(p)) { <p class="small" [attr.data-state]="p.reminder?.state">{{ rem(p) }} <span class="muted">{{ tr('water_values.alle_tage', {p0: (p.interval_days)}) }}</span></p> }
      </section>

      <section class="card">
        <div class="export-head"><h2>{{ tr('water_values.letzte_eintraege', {p0: (p.name)}) }}</h2><app-export-button path="water-values" [label]="tr('export.alle_werte')" /></div>
        @if (entries().length === 0) { <p class="muted">{{ tr('water_changes.noch_keine_eintraege') }}</p> }
        <ul>
          @for (e of entries(); track e.t) {
            <li>
              @if (editing()?.t === e.t) {
                <div class="edit">
                  <input inputmode="decimal" [(ngModel)]="editValue" [attr.aria-label]="tr('water_values.wert')" />
                  <input type="datetime-local" [(ngModel)]="editTime" [attr.aria-label]="tr('water_changes.zeitpunkt')" />
                  <button class="btn" type="button" (click)="applyEdit(e)">{{ tr('schedules.speichern') }}</button>
                  <button class="link" type="button" (click)="editing.set(null)">{{ tr('control.abbrechen') }}</button>
                </div>
              } @else {
                <span class="muted when">{{ dt(e.t) }}</span>
                <b>{{ fmtN(e.value, p.decimals) }} {{ p.unit }}</b>
                @if (session.canEdit()) {
                <span class="acts">
                  <button type="button" class="link" (click)="startEdit(e, p)">{{ tr('water_values.aendern') }}</button>
                  @if (deleting() === e.t) {
                    <button type="button" class="link danger" (click)="remove(e)">{{ tr('schedules.wirklich_loeschen') }}</button>
                  } @else {
                    <button type="button" class="link" (click)="deleting.set(e.t)">{{ tr('schedules.loeschen') }}</button>
                  }
                </span>
                }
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
    .lab { display: flex; align-items: center; flex-wrap: wrap; gap: 0 16px; margin: 0 0 10px; color: var(--muted); font-size: 0.9rem; }
    .lab.bad span, .tile .issue { color: var(--warn); }
    .lab .link:disabled { opacity: 0.4; }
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
    .tile { min-width: 0; }
    .tile .name { font-weight: 500; overflow-wrap: anywhere; }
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
    @media (max-width: 600px) { .chart-box { height: 240px; } .tiles { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; } .tile { padding: 12px; } }
    .trend { font-size: 0.85rem; font-weight: 600; color: var(--muted); }
    .trend .arrow { font-size: 1rem; }
    .trend[data-rating='good'] { color: var(--accent); }
    .trend[data-rating='bad'] { color: var(--alarm); }
    .spark { margin-top: 6px; }
    .trendbox { display: flex; gap: 12px; align-items: flex-start; padding: 10px 12px; margin-bottom: 10px; border-radius: 12px;
      border: 1px solid var(--card-edge); }
    .trendbox .big { font-size: 1.8rem; line-height: 1; }
    .trendbox[data-rating='good'] .big { color: var(--accent); }
    .trendbox[data-rating='bad'] { border-color: var(--alarm); }
    .trendbox[data-rating='bad'] .big, .trendbox .cross { color: var(--alarm); }
    .cross { font-weight: 600; margin-top: 2px; }
    .small0 { font-size: 0.82rem; margin: 2px 0 8px; }
    .trendbox .small0 { margin: 2px 0 0; }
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
  protected readonly tr = t;
  private api = inject(ApiService);
  session = inject(Session);
  private theme = inject(ThemeService);
  private reminderStore = inject(ReminderStore);
  private jm = inject(JournalMarkers);
  private router = inject(Router);
  markers = signal<JournalMarker[]>([]);
  private wm = inject(WaterChangeMarkers);
  wcChanges = signal<WcMarker[]>([]);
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
  arrow = (tr: WaterTrend) => TREND_ARROW[tr.direction];
  tLabel = trendLabel;
  tRate = trendRate;
  cross = crossText;
  day = (t: number) => dayFmt.format(t);

  active = computed(() => this.params().filter((p) => p.enabled));
  sel = computed(() => this.params().find((p) => p.key === this.selected()) ?? null);

  // Wasserwerte aus LabCom (2.32.0)
  lab = signal<LabcomStatus | null>(null);
  labBusy = signal(false);
  labLine = computed(() => { const s = this.lab(); return s ? labStatusText(s) : null; });
  labIssue = (p: WaterParam) => labIssueText(p.labcom, ago);
  labSource = labSource;

  ngOnInit() {
    this.load(true);
    this.api.labcomStatus().subscribe({ next: (s) => this.lab.set(s), error: () => this.lab.set(null) });
  }

  labRefresh() {
    this.labBusy.set(true);
    this.api.labcomRefresh().subscribe({
      next: (s) => { this.labBusy.set(false); this.lab.set(s); this.load(); },
      error: () => { this.labBusy.set(false); this.error.set(tl('settings.server_nicht_erreichbar')); },
    });
  }

  private load(first = false) {
    this.reminderStore.load();
    this.api.waterParams().subscribe({
      next: (ps) => {
        this.params.set(ps);
        this.loaded.set(true);
        if (first || !ps.some((p) => p.key === this.selected())) this.selected.set(ps.find((p) => p.enabled)?.key ?? null);
        this.loadDetail();
      },
      error: () => this.error.set(tl('water_values.die_wasserwerte_konnten_nicht')),
    });
  }

  private loadDetail() {
    const key = this.selected();
    if (!key) { this.series.set(null); this.entries.set([]); return; }
    this.api.waterSeries(key, this.range()).subscribe({
      next: (s) => {
        this.series.set(s); this.error.set('');
        const days = { '30d': 30, '90d': 90, '1y': 365 }[this.range()];
        const start = days ? Date.now() - days * 86_400_000 : (s.points[0]?.[0] ?? Date.now() - 365 * 86_400_000);
        this.jm.load(start, Date.now()).then((m) => this.markers.set(m));
        this.wm.load(start, Date.now(), false).then((w) => this.wcChanges.set(w.changes));
      },
      error: (e) => this.error.set(e.error?.detail ?? tl('history.der_verlauf_konnte_nicht')),
    });
    this.api.waterEntries(key, 8).subscribe({ next: (e) => this.entries.set(e), error: () => this.entries.set([]) });
  }

  openEntry(id: number) { this.router.navigate(['/tagebuch'], { queryParams: { eintrag: id } }); }
  openChange(id: number) { this.router.navigate(['/wasser/wechsel'], { queryParams: { eintrag: id } }); }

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
      if (n === null) { this.formError.set(tl('wv.invalid_number', { raw })); return; }
      values[key] = n;
    }
    if (!Object.keys(values).length) { this.formError.set(tl('water_values.bitte_mindestens_einen_wert')); return; }
    const t = new Date(this.formTime).getTime();
    if (isNaN(t)) { this.formError.set(tl('water_changes.bitte_einen_gueltigen_zeitpunkt')); return; }
    this.saving.set(true);
    this.api.addValues(t, values).subscribe({
      next: () => { this.saving.set(false); this.inputs.set({}); this.showForm.set(false); this.load(); },
      error: (e) => { this.saving.set(false); this.formError.set(e.error?.detail ?? tl('schedules.speichern_fehlgeschlagen')); },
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
    if (v === null || isNaN(t)) { this.error.set(tl('water_values.bitte_einen_gueltigen_wert')); return; }
    this.api.editValue(e.key, e.t, v, t).subscribe({
      next: () => { this.editing.set(null); this.error.set(''); this.load(); },
      error: (err) => this.error.set(err.error?.detail ?? tl('water_values.aendern_fehlgeschlagen')),
    });
  }

  remove(e: WaterEntry) {
    this.deleting.set(null);
    this.api.deleteValue(e.key, e.t).subscribe({ next: () => this.load(), error: (err) => this.error.set(err.error?.detail ?? tl('schedules.loeschen_fehlgeschlagen')) });
  }

  chartOption = computed(() => {
    const s = this.series();
    const tr = this.sel()?.trend ?? null;
    this.theme.mode();
    const marks = this.jm.show() ? this.markers() : [];
    if (!s) return null;
    const wcs = this.wm.show() ? wcInRange(this.wcChanges(), s.points) : [];
    const c = chartColors();
    const accent = getComputedStyle(document.documentElement).getPropertyValue('--accent').trim();
    const alarm = getComputedStyle(document.documentElement).getPropertyValue('--alarm').trim();
    const vals = s.points.map((p) => p[1]);
    const trendLine = tr && s.points.length ? clipTrend(tr, s.points[0][0]) : null;
    const forecast = tr?.cross && trendLine ? [trendLine[1], [tr.cross.t, tr.cross.bound]] : null;
    if (forecast) vals.push(tr!.cross!.bound);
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
        formatter: (ps: any) => {
          const m = (ps as any[]).find((x) => x.seriesIndex === 0);
          if (!m) return '';
          const near = markerTooltip(markersNear(marks, m.value[0], 12 * 3_600_000));
          const wc = wcTooltip(wcNear(wcs, m.value[0], 12 * 3_600_000));
          return `${dt.format(m.value[0])}<br/><b>${fmt(m.value[1], d)} ${s.unit}</b>${wc}${near}`;
        } },
      xAxis: { type: 'time', ...xRange(s.points, [...marks, ...wcs].sort((a, b) => a.t - b.t)), axisLine: { lineStyle: { color: c.edge } }, axisTick: { show: false },
        axisLabel: { color: c.muted, hideOverlap: true, formatter: (v: number) => dayFmt.format(v) }, splitLine: { show: false } },
      yAxis: { type: 'value', min: +yMin.toFixed(4), max: +yMax.toFixed(4), axisLabel: { color: c.muted, showMaxLabel: false, showMinLabel: false, formatter: (v: number) => fmt(v, Math.min(d, 2)) },
        splitLine: { lineStyle: { color: c.edge, type: 'dashed' } } },
      series: [{
        type: 'line', data: s.points, symbolSize: 8, lineStyle: { width: 2.5, color: accent }, itemStyle: { color: accent },
        markLine: s.target_value !== null
          ? { silent: true, symbol: 'none', lineStyle: { type: 'dashed', color: c.muted }, data: [{ yAxis: s.target_value }],
              label: { color: c.muted, formatter: tl('format.target', { v: fmt(s.target_value, d) }), position: 'insideEndTop' } }
          : undefined,
        markArea: { silent: true, itemStyle: { color: getComputedStyle(document.documentElement).getPropertyValue('--band').trim() }, data: band },
      },
      ...(trendLine ? [{
        type: 'line', name: tl('trend.line'), data: trendLine, symbol: 'none', silent: true, z: 1,
        lineStyle: { width: 2, type: 'dashed', color: c.muted },
      }] : []),
      ...(forecast ? [{
        type: 'line', name: tl('trend.line'), data: forecast, silent: true, z: 1, symbol: ['none', 'circle'], symbolSize: 7,
        lineStyle: { width: 2, type: 'dotted', color: alarm }, itemStyle: { color: alarm },
      }] : []),
      ...wcSeries(wcs),
      ...markerSeries(marks),
      ],
    };
  });
}

/**
 * Wasserwechsel ab der ersten Messung (danach bis heute): Wechsel lange vor der ersten Messung würden die x-Achse
 * nur strecken, ein Wechsel nach der letzten Messung zeigt dagegen, warum der nächste Wert anders ausfallen dürfte.
 */
export function wcInRange(changes: WcMarker[], points: [number, number][]): WcMarker[] {
  if (!points.length) return [];
  const from = points[0][0] - 86_400_000 / 2;
  return changes.filter((c) => c.t >= from);
}

/** x-Achse so weit, dass auch Markierungen vor der ersten bzw. nach der letzten Messung sichtbar sind. */
function xRange(points: [number, number][], marks: { t: number }[]): object {
  if (!marks.length || !points.length) return {};
  const pad = 86_400_000 / 2;
  return { min: (v: { min: number }) => Math.min(v.min, marks[0].t - pad), max: (v: { max: number }) => Math.max(v.max, marks[marks.length - 1].t + pad) };
}

/** Trendlinie auf den sichtbaren Zeitraum kürzen (sonst verschiebt sie die x-Achse nach links). */
export function clipTrend(tr: WaterTrend, from: number): [number, number][] {
  const [[ta, va], [tb, vb]] = tr.line;
  if (ta >= from || tb <= ta) return [[ta, va], [tb, vb]];
  if (from >= tb) return [[tb, vb], [tb, vb]];
  return [[from, va + ((vb - va) * (from - ta)) / (tb - ta)], [tb, vb]];
}
