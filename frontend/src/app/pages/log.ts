import { Component, OnInit, inject, signal } from '@angular/core';
import { ApiService, LogEvent, Timeline } from '../core/api';

const RANGES = [{ key: '24h', label: '24 Std.' }, { key: '7d', label: '7 Tage' }, { key: '30d', label: '30 Tage' }];
const SOURCES: Record<string, { label: string; hint: string }> = {
  app: { label: 'App', hint: 'In dieser App geschaltet' },
  zeitplan: { label: 'Zeitplan', hint: 'Durch einen Zeitplan geschaltet' },
  extern: { label: 'Extern', hint: 'Von außen geschaltet, z. B. Shelly-App, ioBroker oder Taster' },
  failsafe: { label: 'Sicherheit', hint: 'Durch die Sicherheitsabschaltung' },
  iobroker: { label: 'ioBroker-Log', hint: 'Aus dem ioBroker-Log nachgetragen; wer geschaltet hat, ist nicht bekannt' },
  unbekannt: { label: 'Unbekannt', hint: 'Die Änderung geschah, während die App nicht lief' },
};
const dt = new Intl.DateTimeFormat('de-DE', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
const dtShort = new Intl.DateTimeFormat('de-DE', { day: '2-digit', month: '2-digit' });
const tm = new Intl.DateTimeFormat('de-DE', { hour: '2-digit', minute: '2-digit' });

@Component({
  selector: 'app-log',
  template: `
    <h1>Schaltprotokoll</h1>

    <div class="chips" role="group" aria-label="Zeitraum">
      @for (r of ranges; track r.key) {
        <button type="button" [class.on]="range() === r.key" (click)="setRange(r.key)">{{ r.label }}</button>
      }
    </div>
    @if (error()) { <p class="alert" role="alert">{{ error() }}</p> }

    @if (tl(); as t) {
      <section class="card">
        <h2>Wann war was an?</h2>
        <div class="axis"><span>{{ edge(t.start) }}</span><span>{{ edge(t.end) }}</span></div>
        @for (row of t.devices; track row.key) {
          <div class="row">
            <span class="name">{{ row.name }}</span>
            <div class="track" role="img" [attr.aria-label]="row.name + ' ' + hours(row.on_s) + ' an'">
              @for (iv of row.intervals; track iv[0]) {
                <i [class.warm]="row.key === 'heater'" [style.left.%]="pos(iv[0], t)" [style.width.%]="w(iv, t)"
                   [title]="tm(iv[0]) + ' – ' + tm(iv[1])"></i>
              }
            </div>
          </div>
        }
      </section>

      <section class="card">
        <h2>Laufzeiten</h2>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Gerät</th><th>An-Zeit</th><th>Anteil</th><th>Einschaltungen</th>@if (t.devices[0].daily.length) { <th>Pro Tag</th> }</tr></thead>
            <tbody>
              @for (row of t.devices; track row.key) {
                <tr>
                  <td>{{ row.name }}</td>
                  <td>{{ hours(row.on_s) }}</td>
                  <td>{{ share(row.on_s, t) }}</td>
                  <td>{{ row.cycles }}</td>
                  @if (row.daily.length) {
                    <td><div class="bars">@for (d of row.daily; track d.date) { <i [style.height.%]="d.hours / 24 * 100 + 4" [title]="dayFmt(d.date) + ': ' + d.hours.toString().replace('.', ',') + ' Std.'"></i> }</div></td>
                  }
                </tr>
              }
            </tbody>
          </table>
        </div>
      </section>
    }

    <section class="card">
      <div class="head">
        <h2>Ereignisse</h2>
        <select [value]="device()" (change)="setDevice($any($event.target).value)" aria-label="Gerät filtern">
          <option value="">Alle Geräte</option>
          @for (row of tl()?.devices ?? []; track row.key) { <option [value]="row.key">{{ row.name }}</option> }
        </select>
      </div>
      @if (events().length === 0) { <p class="muted">Keine Ereignisse in diesem Zeitraum.</p> }
      <ul>
        @for (e of events(); track e.t + e.device) {
          <li>
            <span class="when muted">{{ dt(e.t) }}</span>
            <span class="what"><b>{{ e.name }}</b> {{ verb(e) }}</span>
            <span class="src" [title]="src(e.source).hint">{{ src(e.source).label }}</span>
          </li>
        }
      </ul>
    </section>
  `,
  styles: `
    h1 { font-size: 1.9rem; margin-bottom: 18px; }
    h2 { font-size: 1.1rem; margin-bottom: 14px; }
    .card { margin-bottom: 18px; }
    .chips { display: flex; gap: 8px; margin-bottom: 16px; }
    .chips button { background: var(--card); border: 1px solid var(--card-edge); border-radius: 999px; padding: 8px 16px; min-height: 40px; color: var(--muted); }
    .chips button.on { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); font-weight: 700; }
    .alert { padding: 12px 16px; border-radius: 14px; background: var(--card); border: 1px solid var(--alarm); }
    .axis { display: flex; justify-content: space-between; margin-left: 96px; font-size: 0.8rem; color: var(--muted); margin-bottom: 6px; }
    .row { display: flex; align-items: center; gap: 12px; margin: 8px 0; }
    .name { width: 84px; flex: none; font-size: 0.9rem; }
    .track { position: relative; flex: 1; height: 22px; border-radius: 8px; background: rgba(127, 160, 170, 0.16); overflow: hidden; }
    .track i { position: absolute; top: 0; bottom: 0; min-width: 2px; background: var(--accent); border-radius: 3px; }
    .track i.warm { background: var(--warn); }
    .table-wrap { overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; font-size: 0.95rem; }
    th { text-align: left; font-weight: 500; color: var(--muted); padding: 6px 12px 10px 0; white-space: nowrap; }
    td { padding: 10px 12px 10px 0; border-top: 1px solid var(--card-edge); white-space: nowrap; }
    .bars { display: flex; align-items: flex-end; gap: 2px; height: 28px; }
    .bars i { width: 6px; background: var(--accent); border-radius: 2px 2px 0 0; opacity: 0.8; }
    .head { display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 8px; }
    .head h2 { margin: 0; }
    select { background: transparent; border: 1px solid var(--card-edge); border-radius: 12px; padding: 8px 12px; min-height: 44px; }
    select option { background: var(--deep); color: var(--text); }
    ul { list-style: none; margin: 0; padding: 0; }
    li { display: grid; grid-template-columns: 110px 1fr auto; gap: 10px; align-items: center; padding: 10px 0; border-top: 1px solid var(--card-edge); }
    .when { font-size: 0.9rem; }
    .src { font-size: 0.8rem; padding: 3px 10px; border-radius: 999px; border: 1px solid var(--card-edge); color: var(--muted); }
    @media (max-width: 560px) { li { grid-template-columns: 1fr auto; } .when { grid-column: 1 / -1; } .name { width: 64px; } .axis { margin-left: 76px; } }
  `,
})
export class LogPage implements OnInit {
  private api = inject(ApiService);
  ranges = RANGES;
  range = signal('24h');
  device = signal('');
  tl = signal<Timeline | null>(null);
  events = signal<LogEvent[]>([]);
  error = signal('');
  dt = (t: number) => dt.format(t);
  tm = (t: number) => tm.format(t);
  dayFmt = (d: string) => dtShort.format(new Date(d + 'T12:00:00'));
  src = (s: string) => SOURCES[s] ?? { label: s, hint: '' };

  ngOnInit() { this.load(); }

  setRange(r: string) { this.range.set(r); this.load(); }
  setDevice(d: string) { this.device.set(d); this.loadEvents(); }

  private load() {
    this.error.set('');
    this.api.timeline(this.range()).subscribe({
      next: (t) => this.tl.set(t),
      error: (e) => this.error.set(e.error?.detail ?? 'Das Schaltprotokoll konnte nicht geladen werden.'),
    });
    this.loadEvents();
  }

  private loadEvents() {
    this.api.events(this.range(), this.device()).subscribe({ next: (e) => this.events.set(e), error: () => this.events.set([]) });
  }

  pos(t: number, tl: Timeline) { return Math.max(0, ((t - tl.start) / (tl.end - tl.start)) * 100); }
  w(iv: [number, number], tl: Timeline) { return Math.max(0.3, ((iv[1] - Math.max(iv[0], tl.start)) / (tl.end - tl.start)) * 100); }
  edge(t: number) { return this.range() === '24h' ? tm.format(t) + ' Uhr' : dtShort.format(t); }
  hours(s: number) { return `${Math.floor(s / 3600)}:${String(Math.floor((s % 3600) / 60)).padStart(2, '0')} Std.`; }
  share(s: number, tl: Timeline) { return `${Math.round((s * 1000 / (tl.end - tl.start)) * 100)} %`; }
  verb(e: LogEvent) {
    if (e.device === 'feeding' || e.device === 'waterchange') return e.on ? 'gestartet' : 'beendet';
    return e.on ? 'eingeschaltet' : 'ausgeschaltet';
  }
}
