import { Component, DestroyRef, OnInit, computed, inject, signal } from '@angular/core';
import { dtf, t, tl } from '../core/i18n';
import { ApiService, Dashboard as DashboardData, fmt, fmtT } from '../core/api';
import { dU, uSym } from '../core/units';
import { RouterLink } from '@angular/router';
import { ControlStore } from '../core/controls';
import { remText } from '../core/format';
import { supplyStatus } from '../core/supplies';
import { ReminderStore } from '../core/reminders';
import { DeviceList } from '../ui/device-list';
import { PowerNow } from '../ui/power-now';
import { TankGauge } from '../ui/tank-gauge';
import { TempChart } from '../ui/temp-chart';
import { HeatingCard } from '../ui/heating-card';
import { EMPTY, catchError, merge, tap } from 'rxjs';
import { poll } from '../core/poll';
import { sensorCauseText } from '../core/sensor';
import { pumpAlerts } from '../core/pump';

@Component({
  selector: 'app-dashboard',
  imports: [TankGauge, TempChart, DeviceList, PowerNow, RouterLink, HeatingCard],
  template: `
    <h1>{{ tr('dashboard.uebersicht') }}</h1>

    @for (a of data()?.alerts ?? []; track a.text) {
      <p class="alert" [class.alarm]="a.level === 'alarm'" role="alert">{{ a.text }}</p>
    }
    @if (controls.data(); as c) {
      @if (c.failsafe.tripped) {
        <p class="alert alarm" role="alert">{{ tr('dashboard.sicherheitsabschaltung_aktiv_der_heizstab', {p0: (c.failsafe.reason === 'no_data' ? tr('dashboard.wegen_fehlender_temperaturwerte') : c.failsafe.reason === 'sensor' ? tr('sensor.fs_reason') : tr('dashboard.wegen_uebertemperatur') + fmtT(c.failsafe.temp ?? 0) + ' °C)'), p1: (fmtT(c.failsafe.release))}) }}</p>
      }
      @if (c.waterchange?.active) {
        <p class="alert" [class.alarm]="longWc(c.waterchange?.since ?? null)" role="status">{{ tr('dashboard.wasserwechsel_modus_ist_aktiv', {p0: (longWc(c.waterchange?.since ?? null) ? tr('dashboard.seit_ueber_2_stunden') : '.')}) }} <a routerLink="/wasser/wechsel">{{ tr('dashboard.zum_wasserwechsel') }}</a></p>
      }
      @for (a of pumpAlerts(c.pump, c.pump_device_schedule); track a) {
        <p class="alert alarm pump" role="alert">{{ a }} <a routerLink="/steuerung">{{ tr('dashboard.zur_steuerung') }}</a></p>
      }
    }
    @for (a of reminders.data()?.alerts ?? []; track a.text) {
      <p class="alert" [class.alarm]="a.level === 'alarm'" role="alert">{{ a.text }}</p>
    }
    @if (failed()) {
      <p class="alert alarm" role="alert">{{ tr('dashboard.der_server_ist_nicht') }}</p>
    }
    @if (data()?.demo) {
      <p class="alert">{{ tr('costs.demo_modus_die_werte') }}</p>
    }

    @if (data(); as d) {
      <section class="grid" [style.--areas-wide]="areas().wide" [style.--areas-narrow]="areas().narrow">
        @if (d.temperature; as t) {
          <div class="left">
          <article class="card tankcard" [class.faulted]="t.sensor?.state === 'fault'">
            @if (t.sensor?.state === 'fault' && t.sensor; as sn) {
              <app-tank-gauge [value]="sn.last_valid?.[1] ?? t.value" [min]="t.limits.min" [max]="t.limits.max" [state]="t.status" />
              <p class="state" data-state="alarm">
                {{ tr('sensor.tile_fault') }}
                <span class="muted">{{ sensorCause(sn.cause) }}@if (sn.since) {{{ tr('sensor.tile_since', { t: hm(sn.since) }) }}}</span>
              </p>
              <p class="muted small">{{ sn.last_valid ? tr('sensor.tile_last', { v: fmtT(sn.last_valid[1]) + ' ' + uSym(), t: hm(sn.last_valid[0]) }) : tr('sensor.tile_last_unknown') }}</p>
              @if (sn.recovering) { <p class="muted small">{{ tr('sensor.tile_recovering') }}</p> }
              @else if (controls.data()?.heating) { <p class="muted small">{{ tr(sn.on_fault === 'off' ? 'sensor.tile_heater_off' : 'sensor.tile_heater_thermostat') }}</p> }
            } @else {
            <app-tank-gauge [value]="t.value" [min]="t.limits.min" [max]="t.limits.max" [state]="t.status" />
            <p class="state" [attr.data-state]="t.status">
              @switch (t.status) {
                @case ('ok') { {{ tr('dashboard.im_sollbereich') }} }
                @case ('warn') { {{ tr('dashboard.knapp_ausserhalb_des_sollbereichs') }} }
                @case ('alarm') { {{ tr('dashboard.weit_ausserhalb_des_sollbereichs') }} }
              }
              <span class="muted">{{ tr('dashboard.bis_c', {p0: (fmtT(t.limits.min, 0)), p1: (fmtT(t.limits.max, 0))}) }}@if (t.limits.target != null) {{{ tr('dashboard.ziel_c', {p0: (fmtT(t.limits.target))}) }}})</span>
            </p>
            <p class="muted small">
              {{ tr('dashboard.gemessen', {p0: (trendText(t.trend, t.trend_delta_per_h)), p1: (ageText(t.age_s))}) }}
            </p>
            @if (t.alarm_pause; as p) { <p class="muted small pause" role="status">{{ pauseText(p.until) }}</p> }
            }
          </article>
          <app-heating-card />
          <app-power-now />
          </div>

          <article class="card stats">
            <h2>{{ tr('dashboard.letzte_24_stunden') }}</h2>
            @if (t.stats_24h; as s) {
              <dl>
                <div><dt>{{ tr('dashboard.tiefstwert') }}</dt><dd>{{ fmtT(s.min) }} {{ uSym() }}</dd></div>
                <div><dt>{{ tr('dashboard.mittelwert') }}</dt><dd>{{ fmtT(s.avg) }} {{ uSym() }}</dd></div>
                <div><dt>{{ tr('dashboard.hoechstwert') }}</dt><dd>{{ fmtT(s.max) }} {{ uSym() }}</dd></div>
              </dl>
            }
          </article>

          <article class="card chart">
            <h2>{{ tr('dashboard.temperatur_heute') }}</h2>
            @if (heating().length) { <p class="muted small legend"><span class="sw"></span>{{ tr('heat.legend') }}</p> }
            <div class="chart-box"><app-temp-chart [points]="d.history_24h" [limits]="t.limits" [heating]="heating()" [compact]="true" /></div>
          </article>
        }

        @if (reminders.data(); as r) {
          @if (r.items.length) {
            <article class="card reminders">
              <h2>{{ tr('dashboard.faelligkeiten') }}</h2>
              @if (reminders.open().length) {
                <ul>
                  @for (i of reminders.open(); track i.key) {
                    <li [attr.data-state]="i.state">
                      <a [routerLink]="i.kind === 'water_change' ? '/wasser/wechsel' : i.kind === 'maintenance' ? '/wartung' : '/wasser'"><span>{{ i.name }}</span><span class="when">{{ remText(i) }}</span></a>
                    </li>
                  }
                </ul>
              } @else {
                <p class="muted">{{ tr('dashboard.alles_erledigt', {p0: (nextText(r.items))}) }}</p>
              }
            </article>
          }
        }

        @if (reminders.supplies().length) {
          <article class="card supplies">
            <h2>{{ tr('dashboard.vorrat') }}</h2>
            <ul>
              @for (x of reminders.supplies(); track x.id) {
                <li [attr.data-state]="supplyStatus(x).level"><a routerLink="/vorrat"><span>{{ x.name }}</span><span class="when">{{ supplyStatus(x).text }}</span></a></li>
              }
            </ul>
          </article>
        }

        @if (controls.data(); as c) {
          <article class="card devices">
            <h2>{{ tr('control.geraete') }}</h2>
            @if (!c.iobroker_ok) { <p class="muted small">{{ tr('dashboard.iobroker_nicht_erreichbar_zustaende') }}</p> }
            <app-device-list />
            @if (c.feeding?.active) { <p class="feeding">{{ tr('dashboard.fuetterung_laeuft') }} <a routerLink="/steuerung">{{ tr('dashboard.zur_steuerung') }}</a></p> }
          </article>
        }
      </section>
    } @else if (!failed()) {
      <div class="skeleton tall" [attr.aria-label]="tr('dashboard.lade_messwerte')"></div><div class="skeleton"></div>
    }
  `,
  styles: `
    h1 { font-size: 1.9rem; margin-bottom: 18px; }
    h2 { font-size: 1.1rem; margin-bottom: 14px; }
    .alert { margin: 0 0 12px; padding: 12px 16px; border-radius: 14px; background: var(--card);
      border: 1px solid var(--warn); }
    .alert.alarm { border-color: var(--alarm); }
    .alert a { color: var(--accent); }
    .grid { display: grid; gap: 18px; grid-template-columns: minmax(280px, 340px) 1fr; grid-template-areas: var(--areas-wide, 'tank stats' 'tank reminders' 'tank supplies' 'tank chart' 'tank devices'); align-items: start; }
    .left { grid-area: tank; display: grid; gap: 14px; align-content: start; }
    .tankcard { text-align: center; }
    .stats { grid-area: stats; }
    .chart { grid-area: chart; }
    .devices { grid-area: devices; }
    .reminders { grid-area: reminders; }
    .supplies { grid-area: supplies; }
    .reminders ul, .supplies ul { list-style: none; margin: 0; padding: 0; }
    .reminders li a, .supplies li a { display: flex; justify-content: space-between; gap: 12px; padding: 10px 0; color: var(--text); text-decoration: none; border-top: 1px solid var(--card-edge); }
    .reminders li:first-child a, .supplies li:first-child a { border-top: 0; }
    .supplies li[data-state='warn'] .when { color: var(--warn); }
    .supplies li[data-state='alarm'] .when { color: var(--alarm); font-weight: 500; }
    .reminders li[data-state='soon'] .when { color: var(--warn); }
    .reminders li[data-state='overdue'] .when { color: var(--alarm); font-weight: 500; }
    .reminders .when, .supplies .when { text-align: right; font-size: 0.92rem; }
    .feeding { margin: 8px 0 0; color: var(--accent); font-weight: 500; }
    .feeding a { color: inherit; }
    .state { margin: 18px 0 4px; font-weight: 700; font-size: 1.1rem; }
    .state[data-state='ok'] { color: var(--accent); }
    .state[data-state='warn'] { color: var(--warn); }
    .state[data-state='alarm'] { color: var(--alarm); }
    .state .muted { font-weight: 400; display: block; margin-top: 2px; }
    .faulted app-tank-gauge { filter: grayscale(1); opacity: 0.45; }
    .faulted .small + .small { margin-top: 4px; }
    .small { margin: 0; font-size: 0.9rem; }
    dl { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin: 0; }
    dt { color: var(--muted); font-size: 0.9rem; }
    dd { margin: 2px 0 0; font-family: var(--font-display); font-weight: 700; font-size: 1.6rem; }
    .chart-box { height: 200px; }
    .legend { display: flex; align-items: center; gap: 6px; margin: -8px 0 8px; }
    .sw { display: inline-block; width: 14px; height: 6px; border-radius: 2px; background: var(--warn); }
    @media (max-width: 860px) {
      .grid { grid-template-columns: 1fr; grid-template-areas: var(--areas-narrow, 'tank' 'stats' 'reminders' 'supplies' 'chart' 'devices'); }
      dd { font-size: 1.25rem; }
    }
  `,
})
export class Dashboard implements OnInit {
  protected readonly tr = t;
  private api = inject(ApiService);
  private destroyRef = inject(DestroyRef);
  controls = inject(ControlStore);
  reminders = inject(ReminderStore);
  /** Rasterbereiche nur für Kacheln, die gerade da sind (sonst bleibt eine leere Zeile mit doppeltem Abstand). */
  areas = computed(() => {
    const rows = ['stats', ...(this.reminders.data()?.items.length ? ['reminders'] : []),
      ...(this.reminders.supplies().length ? ['supplies'] : []), 'chart', 'devices'];
    return { wide: rows.map((r) => `'tank ${r}'`).join(' '), narrow: ['tank', ...rows].map((r) => `'${r}'`).join(' ') };
  });
  remText = remText;
  supplyStatus = supplyStatus;
  data = signal<DashboardData | null>(null);
  heating = signal<[number, number][]>([]);
  failed = signal(false);
  fmtN = fmt;
  fmtT = fmtT;
  uSym = uSym;

  ngOnInit() {
    this.controls.watch(this.destroyRef);
    this.reminders.load();
    poll(this.destroyRef, 30_000, () => this.load());
  }

  private load() {
    return merge(
      this.api.dashboard().pipe(
        tap({ next: (d) => { this.data.set(d); this.failed.set(false); }, error: () => this.failed.set(true) }),
        catchError(() => EMPTY)),
      this.api.heatingPeriods({ range: '24h' }).pipe(
        tap({ next: (r) => this.heating.set(r.periods), error: () => this.heating.set([]) }),
        catchError(() => EMPTY)),
    );
  }

  nextText(items: { name: string; state: string; due: number | null; never: boolean }[]) {
    const n = items.find((i) => i.state === 'ok');
    return n ? tl('dash.next', { name: n.name, due: remText(n as never).toLowerCase() }) : '';
  }

  longWc(since: number | null) { return since !== null && Date.now() - since > 2 * 3600_000; }

  trendText(trend: string, perHour: number) {
    if (trend === 'steady') return tl('dashboard.temperatur_stabil');
    const sign = perHour > 0 ? '+' : '−';
    return tl(trend === 'rising' ? 'dash.rising' : 'dash.falling', { sign, v: fmt(dU(Math.abs(perHour))) });
  }

  sensorCause = sensorCauseText;
  pumpAlerts = pumpAlerts;

  hm(ms: number) { return dtf({ hour: '2-digit', minute: '2-digit' }).format(ms); }

  pauseText(until: number | null) {
    if (until === null) return tl('dashboard.alarm_pausiert');
    return tl('dashboard.alarm_pausiert_bis', { t: dtf({ hour: '2-digit', minute: '2-digit' }).format(until) });
  }

  ageText(s: number) {
    if (s < 90) return tl('dash.just_now');
    if (s < 3600) return tl('dash.min_ago', { n: Math.round(s / 60) });
    return tl('dash.h_ago', { n: Math.round(s / 3600) });
  }
}
