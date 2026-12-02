import { Component, DestroyRef, OnInit, inject, signal } from '@angular/core';
import { ApiService, Dashboard as DashboardData, PowerOverview, fmt, fmtEur } from '../core/api';
import { RouterLink } from '@angular/router';
import { ControlStore } from '../core/controls';
import { remText } from '../core/format';
import { ReminderStore } from '../core/reminders';
import { DeviceList } from '../ui/device-list';
import { TankGauge } from '../ui/tank-gauge';
import { TempChart } from '../ui/temp-chart';

@Component({
  selector: 'app-dashboard',
  imports: [TankGauge, TempChart, DeviceList, RouterLink],
  template: `
    <h1>Übersicht</h1>

    @for (a of data()?.alerts ?? []; track a.text) {
      <p class="alert" [class.alarm]="a.level === 'alarm'" role="alert">{{ a.text }}</p>
    }
    @if (controls.data(); as c) {
      @if (c.failsafe.tripped) {
        <p class="alert alarm" role="alert">Sicherheitsabschaltung aktiv: Der Heizstab ist {{ c.failsafe.reason === 'no_data' ? 'wegen fehlender Temperaturwerte' : 'wegen Übertemperatur (' + fmtN(c.failsafe.temp ?? 0) + ' °C)' }} gesperrt, bis die Temperatur wieder unter {{ fmtN(c.failsafe.release) }} °C liegt.</p>
      }
      @if (c.waterchange?.active) {
        <p class="alert" [class.alarm]="longWc(c.waterchange?.since ?? null)" role="status">Wasserwechsel-Modus ist aktiv{{ longWc(c.waterchange?.since ?? null) ? ' seit über 2 Stunden. Vergessen zu beenden?' : '.' }} <a routerLink="/wasser/wechsel">Zum Wasserwechsel</a></p>
      }
    }
    @for (a of reminders.data()?.alerts ?? []; track a.text) {
      <p class="alert" [class.alarm]="a.level === 'alarm'" role="alert">{{ a.text }}</p>
    }
    @if (failed()) {
      <p class="alert alarm" role="alert">Der Server ist nicht erreichbar. Läuft der Dienst „aquarium“?</p>
    }
    @if (data()?.demo) {
      <p class="alert">Demo-Modus: Die Werte sind simuliert.</p>
    }

    @if (data(); as d) {
      <section class="grid">
        @if (d.temperature; as t) {
          <article class="card tank">
            <app-tank-gauge [value]="t.value" [min]="t.limits.min" [max]="t.limits.max" [state]="t.status" />
            <p class="state" [attr.data-state]="t.status">
              @switch (t.status) {
                @case ('ok') { Im Sollbereich }
                @case ('warn') { Knapp außerhalb des Sollbereichs }
                @case ('alarm') { Weit außerhalb des Sollbereichs }
              }
              <span class="muted">({{ fmtN(t.limits.min, 0) }} bis {{ fmtN(t.limits.max, 0) }} °C@if (t.limits.target != null) {, Ziel {{ fmtN(t.limits.target) }} °C})</span>
            </p>
            <p class="muted small">
              {{ trendText(t.trend, t.trend_delta_per_h) }} · gemessen {{ ageText(t.age_s) }}
            </p>
          </article>

          <article class="card stats">
            <h2>Letzte 24 Stunden</h2>
            @if (t.stats_24h; as s) {
              <dl>
                <div><dt>Tiefstwert</dt><dd>{{ fmtN(s.min) }} °C</dd></div>
                <div><dt>Mittelwert</dt><dd>{{ fmtN(s.avg) }} °C</dd></div>
                <div><dt>Höchstwert</dt><dd>{{ fmtN(s.max) }} °C</dd></div>
              </dl>
            }
          </article>

          <article class="card chart">
            <h2>Temperatur heute</h2>
            <div class="chart-box"><app-temp-chart [points]="d.history_24h" [limits]="t.limits" [compact]="true" /></div>
          </article>
        }

        @if (reminders.data(); as r) {
          @if (r.items.length) {
            <article class="card reminders">
              <h2>Fälligkeiten</h2>
              @if (reminders.open().length) {
                <ul>
                  @for (i of reminders.open(); track i.key) {
                    <li [attr.data-state]="i.state">
                      <a [routerLink]="i.kind === 'water_change' ? '/wasser/wechsel' : '/wasser'"><span>{{ i.name }}</span><span class="when">{{ remText(i) }}</span></a>
                    </li>
                  }
                </ul>
              } @else {
                <p class="muted">Alles erledigt.{{ nextText(r.items) }}</p>
              }
            </article>
          }
        }

        @if (power(); as p) {
          <article class="card power">
            <h2>Strom</h2>
            <div class="pw"><span class="num">{{ p.total_w === null ? '–' : fmtN(p.total_w, 0) }}</span><span class="muted"> W aktuell</span></div>
            <p class="muted small">Heute {{ fmtN(p.periods.today.kwh, 2) }} kWh · {{ eur(p.periods.today.cost) }}
              · <a routerLink="/strom">Details</a></p>
          </article>
        }

        @if (controls.data(); as c) {
          <article class="card devices">
            <h2>Geräte</h2>
            @if (!c.iobroker_ok) { <p class="muted small">ioBroker nicht erreichbar, Zustände evtl. veraltet.</p> }
            <app-device-list />
            @if (c.feeding?.active) { <p class="feeding">Fütterung läuft. <a routerLink="/steuerung">Zur Steuerung</a></p> }
          </article>
        }
      </section>
    } @else if (!failed()) {
      <div class="skeleton tall" aria-label="Lade Messwerte"></div><div class="skeleton"></div>
    }
  `,
  styles: `
    h1 { font-size: 1.9rem; margin-bottom: 18px; }
    h2 { font-size: 1.1rem; margin-bottom: 14px; }
    .alert { margin: 0 0 12px; padding: 12px 16px; border-radius: 14px; background: var(--card);
      border: 1px solid var(--warn); }
    .alert.alarm { border-color: var(--alarm); }
    .alert a { color: var(--accent); }
    .grid { display: grid; gap: 18px; grid-template-columns: minmax(280px, 340px) 1fr; grid-template-areas: 'tank stats' 'tank reminders' 'tank chart' 'tank devices' 'tank power'; align-items: start; }
    .tank { grid-area: tank; text-align: center; }
    .stats { grid-area: stats; }
    .chart { grid-area: chart; }
    .devices { grid-area: devices; }
    .power { grid-area: power; }
    .reminders { grid-area: reminders; }
    .reminders ul { list-style: none; margin: 0; padding: 0; }
    .reminders li a { display: flex; justify-content: space-between; gap: 12px; padding: 10px 0; color: var(--text); text-decoration: none; border-top: 1px solid var(--card-edge); }
    .reminders li:first-child a { border-top: 0; }
    .reminders li[data-state='soon'] .when { color: var(--warn); }
    .reminders li[data-state='overdue'] .when { color: var(--alarm); font-weight: 500; }
    .reminders .when { text-align: right; font-size: 0.92rem; }
    .pw .num { font-family: var(--font-display); font-weight: 700; font-size: 2rem; letter-spacing: -0.02em; color: var(--accent); }
    .power a { color: var(--accent); }
    .feeding { margin: 8px 0 0; color: var(--accent); font-weight: 500; }
    .feeding a { color: inherit; }
    .state { margin: 18px 0 4px; font-weight: 700; font-size: 1.1rem; }
    .state[data-state='ok'] { color: var(--accent); }
    .state[data-state='warn'] { color: var(--warn); }
    .state[data-state='alarm'] { color: var(--alarm); }
    .state .muted { font-weight: 400; }
    .small { margin: 0; font-size: 0.9rem; }
    dl { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin: 0; }
    dt { color: var(--muted); font-size: 0.9rem; }
    dd { margin: 2px 0 0; font-family: var(--font-display); font-weight: 700; font-size: 1.6rem; }
    .chart-box { height: 200px; }
    @media (max-width: 860px) {
      .grid { grid-template-columns: 1fr; grid-template-areas: 'tank' 'stats' 'reminders' 'chart' 'devices' 'power'; }
      dd { font-size: 1.25rem; }
    }
  `,
})
export class Dashboard implements OnInit {
  private api = inject(ApiService);
  private destroyRef = inject(DestroyRef);
  controls = inject(ControlStore);
  reminders = inject(ReminderStore);
  remText = remText;
  data = signal<DashboardData | null>(null);
  failed = signal(false);
  fmtN = fmt;
  eur = fmtEur;
  power = signal<PowerOverview | null>(null);

  ngOnInit() {
    this.controls.watch(this.destroyRef);
    this.reminders.load();
    this.load();
    const timer = setInterval(() => this.load(), 30_000);
    this.destroyRef.onDestroy(() => clearInterval(timer));
  }

  private load() {
    this.api.powerOverview().subscribe({ next: (o) => this.power.set(o.configured ? o : null), error: () => this.power.set(null) });
    this.api.dashboard().subscribe({
      next: (d) => { this.data.set(d); this.failed.set(false); },
      error: () => this.failed.set(true),
    });
  }

  nextText(items: { name: string; state: string; due: number | null; never: boolean }[]) {
    const n = items.find((i) => i.state === 'ok');
    return n ? ` Als Nächstes: ${n.name} (${remText(n as never).toLowerCase()}).` : '';
  }

  longWc(since: number | null) { return since !== null && Date.now() - since > 2 * 3600_000; }

  trendText(trend: string, perHour: number) {
    if (trend === 'steady') return 'Temperatur stabil';
    const sign = perHour > 0 ? '+' : '−';
    return `${trend === 'rising' ? 'Steigend' : 'Fallend'} (${sign}${fmt(Math.abs(perHour))} °C pro Stunde)`;
  }

  ageText(s: number) {
    if (s < 90) return 'gerade eben';
    if (s < 3600) return `vor ${Math.round(s / 60)} Min.`;
    return `vor ${Math.round(s / 3600)} Std.`;
  }
}
