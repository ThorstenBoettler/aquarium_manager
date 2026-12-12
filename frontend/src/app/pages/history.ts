import { ExportButton } from '../ui/export-button';
import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { t, tl } from '../core/i18n';
import { FormsModule } from '@angular/forms';
import { AlarmMarker, ApiService, History, JournalMarker, WcMarkers, fmt, fmtT } from '../core/api';
import { JournalMarkers } from '../core/journal';
import { WaterChangeMarkers } from '../core/wc-markers';
import { AlarmMarkers, alarmCounts } from '../core/alarm-markers';
import { MarkerToggle } from '../ui/marker-toggle';
import { uSym } from '../core/units';
import { TempChart } from '../ui/temp-chart';

const RANGES = [
  { key: '6h', label: 'range.6h' },
  { key: '24h', label: 'range.24h' },
  { key: '7d', label: 'range.7d' },
  { key: '30d', label: 'range.30d' },
  { key: '90d', label: 'range.90d' },
];

const toLocalInput = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);

@Component({
  selector: 'app-history',
  imports: [ExportButton, FormsModule, TempChart, MarkerToggle],
  template: `
    <h1>{{ tr('history.temperaturverlauf') }}</h1>

    <div class="chips" role="group" [attr.aria-label]="tr('costs.zeitraum')">
      @for (r of ranges; track r.key) {
        <button type="button" [class.on]="range() === r.key" (click)="select(r.key)">{{ tr(r.label) }}</button>
      }
      <button type="button" [class.on]="range() === 'custom'" (click)="range.set('custom')">{{ tr('costs.eigener_zeitraum') }}</button>
      <app-marker-toggle class="push-right" />
      <app-marker-toggle kind="wc" />
      <app-marker-toggle kind="alarm" />
      @if (data(); as d) { <app-export-button path="temperature" [params]="exportParams(d)" /> }
    </div>

    @if (range() === 'custom') {
      <div class="custom">
        <label>{{ tr('costs.von') }} <input type="datetime-local" [(ngModel)]="from" /></label>
        <label>{{ tr('costs.bis') }} <input type="datetime-local" [(ngModel)]="to" /></label>
        <button class="btn" type="button" (click)="loadCustom()">{{ tr('history.anzeigen') }}</button>
      </div>
    }

    @if (error()) { <p class="alert" role="alert">{{ error() }}</p> }

    <section class="card chart-card">
      <div class="chart-box">
        @if (data(); as d) {
          @if (d.points.length) {
            <app-temp-chart [points]="d.points" [limits]="d.limits" [heating]="heating()" [markers]="shownMarkers()" (markerClick)="openEntry($event)"
              [wcChanges]="shownWc().changes" [wcPeriods]="shownWc().periods" (wcClick)="openChange($event)" [alarms]="shownAlarms()" />
          } @else {
            <p class="muted empty">{{ tr('history.fuer_diesen_zeitraum_gibt') }}</p>
          }
        }
      </div>
      @if (data(); as d) {
        <p class="muted small">{{ tr('history.jeder_punkt_ist_der', {p0: (windowText(d.window_s))}) }}
          @if (heating().length) { <span class="legend"><span class="sw"></span>{{ tr('heat.legend') }}</span> }
          @if (alarmCount().alarms) { <span class="legend"><span class="sw alm"></span>{{ tr('alm.legend', { n: alarmCount().alarms }) }}</span> }
          @if (alarmCount().faults) { <span class="legend"><span class="sw flt"></span>{{ tr('alm.legend_faults', { n: alarmCount().faults }) }}</span> }
          @if (shownWc().changes.length) { <span class="legend"><span class="sw wc"></span>{{ tr('wcm.legend', { n: shownWc().changes.length }) }}</span> }
          @if (shownWc().periods.length) { <span class="legend"><span class="sw wcb"></span>{{ tr('wcm.mode') }}</span> }
          @if (shownMarkers().length) { <span class="legend"><span class="sw jr"></span>{{ tr('jr.legend', { n: shownMarkers().length }) }}</span> }</p>
      }
    </section>

    @if (data()?.stats; as s) {
      <section class="stats">
        <div class="card"><span class="muted">{{ tr('dashboard.tiefstwert') }}</span><strong>{{ fmtT(s.min) }} {{ uSym() }}</strong></div>
        <div class="card"><span class="muted">{{ tr('dashboard.mittelwert') }}</span><strong>{{ fmtT(s.avg) }} {{ uSym() }}</strong></div>
        <div class="card"><span class="muted">{{ tr('dashboard.hoechstwert') }}</span><strong>{{ fmtT(s.max) }} {{ uSym() }}</strong></div>
      </section>
    }
  `,
  styles: `
    h1 { font-size: 1.9rem; margin-bottom: 18px; }
    .chips { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 16px; }
    .chips button { background: var(--card); border: 1px solid var(--card-edge); border-radius: 999px; padding: 8px 16px; min-height: 40px; color: var(--muted); }
    .chips button.on { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); font-weight: 700; }
    .custom { display: flex; flex-wrap: wrap; gap: 12px; align-items: end; margin-bottom: 16px; }
    .custom label { display: grid; gap: 4px; font-size: 0.9rem; color: var(--muted); }
    .custom input { background: transparent; border: 1px solid var(--card-edge); border-radius: 12px; padding: 10px 12px; min-height: 44px; }
    .alert { padding: 12px 16px; border-radius: 14px; background: var(--card); border: 1px solid var(--alarm); }
    .chart-box { height: min(52vh, 440px); min-height: 260px; }
    .legend { display: inline-flex; align-items: center; gap: 6px; margin-left: 10px; }
    .sw { display: inline-block; width: 14px; height: 6px; border-radius: 2px; background: var(--warn); }
    .sw.jr { width: 0; height: 12px; border-left: 2px dashed var(--muted); background: none; border-radius: 0; }
    .sw.wc { width: 0; height: 12px; border-left: 2px solid var(--water); background: none; border-radius: 0; }
    .sw.wcb { width: 12px; height: 12px; background: var(--water-band); border: 1px solid color-mix(in srgb, var(--water) 40%, transparent); }
    .sw.alm { width: 12px; height: 12px; background: var(--alarm-band-strong); border: 1px solid color-mix(in srgb, var(--alarm) 45%, transparent); }
    .sw.flt { width: 12px; height: 12px; background: var(--fault-band); border: 1px solid color-mix(in srgb, var(--muted) 45%, transparent); }
    .empty { display: grid; place-items: center; height: 100%; margin: 0; }
    .small { font-size: 0.85rem; margin: 10px 0 0; }
    .stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-top: 16px; }
    .stats .card { display: grid; gap: 2px; padding: 16px; }
    .stats strong { font-family: var(--font-display); font-size: 1.5rem; }
    @media (max-width: 560px) { .stats strong { font-size: 1.15rem; } .stats .card { padding: 12px; } }
  `,
})
export class HistoryPage implements OnInit {
  protected readonly tr = t;
  private api = inject(ApiService);
  ranges = RANGES;
  range = signal('24h');
  data = signal<History | null>(null);
  heating = signal<[number, number][]>([]);
  private jm = inject(JournalMarkers);
  private router = inject(Router);
  markers = signal<JournalMarker[]>([]);
  shownMarkers = computed(() => (this.jm.show() ? this.markers() : []));
  private wm = inject(WaterChangeMarkers);
  wc = signal<WcMarkers>({ changes: [], periods: [], mode: false });
  shownWc = computed(() => (this.wm.show() ? this.wc() : { changes: [], periods: [], mode: false }));
  private am = inject(AlarmMarkers);
  alarms = signal<AlarmMarker[]>([]);
  shownAlarms = computed(() => (this.am.show() ? this.alarms() : []));
  alarmCount = computed(() => alarmCounts(this.shownAlarms()));
  error = signal('');
  fmtN = fmt;
  fmtT = fmtT;
  uSym = uSym;
  from = toLocalInput(new Date(Date.now() - 3 * 86400_000));
  to = toLocalInput(new Date());

  ngOnInit() { this.select('24h'); }

  select(key: string) {
    this.range.set(key);
    this.run(this.api.history(key));
  }

  loadCustom() {
    const a = new Date(this.from), b = new Date(this.to);
    if (isNaN(+a) || isNaN(+b) || b <= a) { this.error.set(tl('history.bitte_einen_gueltigen_zeitraum')); return; }
    this.run(this.api.historyCustom(a, b));
  }

  private run(req: ReturnType<ApiService['history']>) {
    this.error.set('');
    req.subscribe({
      next: (d) => {
        this.data.set(d);
        this.heating.set([]);
        this.api.heatingPeriods({ start: new Date(d.start).toISOString(), end: new Date(d.end).toISOString() })
          .subscribe({ next: (r) => this.heating.set(r.periods), error: () => {} });
        this.jm.load(d.start, d.end).then((m) => this.markers.set(m));
        this.wc.set({ changes: [], periods: [], mode: false });
        this.wm.load(d.start, d.end).then((w) => this.wc.set(w));
        this.alarms.set([]);
        this.am.load(d.start, d.end).then((a) => this.alarms.set(a));
      },
      error: (e) => this.error.set(e.error?.detail ?? tl('history.der_verlauf_konnte_nicht')),
    });
  }

  openEntry(id: number) { this.router.navigate(['/tagebuch'], { queryParams: { eintrag: id } }); }
  openChange(id: number) { this.router.navigate(['/wasser/wechsel'], { queryParams: { eintrag: id } }); }

  /** Export über genau den angezeigten Zeitraum (feiner aufgelöst als das Diagramm). */
  exportParams(d: History) {
    return { start: new Date(d.start).toISOString(), end: new Date(d.end).toISOString() };
  }

  windowText(s: number) {
    if (s < 3600) return tl('hist.minutes', { n: s / 60 });
    if (s < 86400) return tl('hist.hours', { n: s / 3600 });
    return tl('hist.days', { n: s / 86400 });
  }
}
