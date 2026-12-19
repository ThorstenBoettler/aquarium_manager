import { Component, DestroyRef, OnInit, computed, inject, signal } from '@angular/core';
import { tl } from '../core/i18n';
import { locale, t } from '../core/i18n';
import { ControlStore } from '../core/controls';
import { fmtT } from '../core/api';
import { DeviceList } from '../ui/device-list';
import { VacationCard } from '../ui/vacation-card';
import { HeatingCard } from '../ui/heating-card';
import { ScenesCard } from '../ui/scenes-card';
import { ViewOnly } from '../ui/view-only';
import { RouterLink } from '@angular/router';

import { Session } from '../core/session';
import { modeText } from '../core/modes';
import { FREQ_MIN, FREQ_PRESETS, PUMP_MODES, deviceScheduleOff, endsAtText, programRunning, pumpNotes, pumpPresets, remainingClock, rinseBack, rinseInfo, rinsing } from '../core/pump';
import { entryText } from '../core/device-schedule';
import type { Controls, DeviceScheduleBrief, PumpInfo, PumpMode, SmartDriftInfo } from '../core/api';
@Component({
  selector: 'app-control',
  imports: [DeviceList, RouterLink, VacationCard, HeatingCard, ScenesCard, ViewOnly],
  template: `
    <h1>{{ tr('control.steuerung') }}</h1>

    @if (store.failed()) { <p class="alert alarm" role="alert">{{ tr('control.der_server_ist_nicht') }}</p> }
    @if (store.data(); as c) {
      @if (!c.iobroker_ok) {
        <p class="alert alarm" role="alert">{{ tr('control.iobroker_ist_nicht_erreichbar') }}</p>
      }
      @if (c.failsafe.tripped) { <p class="alert alarm" role="alert">{{ tr('control.sicherheitsabschaltung_aktiv_der_heizstab', {p0: (fmtT(c.failsafe.release))}) }}</p> }
      @if (c.log_error) { <p class="alert">{{ c.log_error }}</p> }
      @if (c.demo) { <p class="alert">{{ tr('control.demo_modus_es_werden') }}</p> }
    }
    @if (store.error()) { <p class="alert alarm" role="alert">{{ store.error() }}</p> }

    @if (store.data(); as c) {
      <div class="grid">
        @if (session.on('scenes')) { <app-scenes-card /> }
        <section class="card">
          <h2>{{ tr('control.geraete') }}</h2>
          <app-device-list />
        </section>

        @if (c.pump; as p) {
          <section class="card pump" [class.rinsing]="rinsing(p.device)">
            <h2>{{ p.name }}</h2>
            @for (n of pumpNotes(p, c.pump_device_schedule); track n.text) { <p class="note" [class.alarm]="n.alarm" [attr.role]="n.alarm ? 'alert' : null">{{ n.text }}</p> }
            @if (p.device; as d) {
              <p class="lbl">{{ tr('pump.mode') }}</p>
              <div class="seg" role="group" [attr.aria-label]="tr('pump.mode')">
                @for (m of modes; track m; let i = $index) {
                  <button type="button" [class.on]="d.mode === m" [attr.aria-pressed]="d.mode === m" [disabled]="waveOff(p)" (click)="setMode(i, d.mode)">{{ tr('pump.mode_' + m) }}</button>
                }
              </div>
              <p class="lbl">{{ tr('pump.flow') }}</p>
            }
            <div class="speed"><span class="num">{{ shown() }}</span><span class="unit">%</span></div>
            <input type="range" [min]="p.min" [max]="p.max" step="1" [value]="shown()" [attr.aria-label]="tr(p.device ? 'pump.flow_aria' : 'control.drehzahl_in_prozent')"
                   [disabled]="store.busy().has('pump') || p.speed === null || !session.canEdit() || programRunning(p.device)"
                   (input)="drag.set(+$any($event.target).value)" (change)="release(+$any($event.target).value)" />
            @if (!programRunning(p.device)) {
              <div class="presets">
                @for (v of presets(p.min, p.max, p.floor); track v) {
                  <button type="button" [class.on]="shown() === v" [disabled]="store.busy().has('pump') || p.speed === null || !session.canEdit()" (click)="release(v)">{{ v === 0 && p.device ? tr('pump.off') : v + ' %' }}</button>
                }
              </div>
              @if (session.canEdit()) { <p class="muted small">{{ tr('control.der_wert_wird_beim') }}@if (p.floor) { {{ ' ' + tr('pump.floor_hint', { n: p.floor }) }} }</p> } @else { <app-view-only /> }
            }
            @if (p.device; as d) {
              @if (!programRunning(d)) {
                <p class="lbl">{{ tr('pump.frequency') }}</p>
                <div class="speed" [class.dim]="d.mode === 'constant'"><span class="num s">{{ shownFreq() }}</span><span class="unit">%</span></div>
                <input type="range" [min]="freqMin" max="100" step="1" [value]="shownFreq()" [attr.aria-label]="tr('pump.frequency_aria')"
                       [disabled]="waveOff(p) || d.mode === 'constant'"
                       (input)="fdrag.set(+$any($event.target).value)" (change)="releaseFreq(+$any($event.target).value)" />
                <div class="presets">
                  @for (v of freqPresets; track v) {
                    <button type="button" [class.on]="shownFreq() === v" [disabled]="waveOff(p) || d.mode === 'constant'" (click)="releaseFreq(v)">{{ v }} %</button>
                  }
                </div>
                <p class="muted small">{{ tr(d.mode === 'constant' ? 'pump.freq_constant' : 'pump.freq_hint') }}</p>
                @if (d.connected && d.power === false && session.canEdit()) { <p class="muted small">{{ tr('pump.off_hint') }}</p> }
              }
              <div class="rinse">
                <div class="rhead">
                  <h3>{{ tr('pump.rinse') }}</h3>
                  @if (session.canEdit()) {
                    @if (rinsing(d)) {
                      <button class="btn stop" type="button" [disabled]="store.busy().has('rinse')" (click)="store.rinse(false)">{{ tr('pump.rinse_stop') }}</button>
                    } @else {
                      <button class="btn" type="button" [disabled]="rinseOff(c, d)" (click)="store.rinse(true)">{{ tr('pump.rinse_start') }}</button>
                    }
                  }
                </div>
                @if (rinsing(d) && d.ends_at) {
                  <div class="speed"><span class="num">{{ rinseClock() }}</span><span class="unit">{{ tr('control.min') }}</span></div>
                  <p class="muted small">{{ tr('pump.rinse_until', { t: endsAtText(d.ends_at) }) }} {{ rinseBack(d) }}</p>
                  @if (c.pump_schedule) { <p class="muted small">{{ tr('pump.rinse_plan') }}</p> }
                } @else {
                  <p class="muted small">{{ rinseInfo(d) }}</p>
                  @if (c.feeding?.active) { <p class="muted small">{{ tr('pump.rinse_blocked_feeding') }}</p> }
                  @else if (c.waterchange?.active) { <p class="muted small">{{ tr('pump.rinse_blocked_waterchange') }}</p> }
                }
              </div>
            }
            @if (p.hold) { <p class="muted small plan">{{ tr(p.hold === 'waterchange' ? 'modes.pump_hold_waterchange' : 'modes.pump_hold_feeding') }}</p> }
            @if (c.pump_device_schedule; as ds) {
              @if (!rinsing(p.device)) {
                @if (ds.override) {
                  <div class="dev-override">
                    <p class="note">{{ tr('pdev.override_until', { t: timeOf(ds.override_until) }) }}</p>
                    @if (session.canEdit()) { <button class="btn ghost resume" type="button" [disabled]="store.busy().has('pump')" (click)="store.resumeSchedule()">{{ tr('pdev.resume') }}</button> }
                  </div>
                } @else if (deviceOff(ds) === 'off') {
                  <div class="dev-override">
                    <p class="note alarm" role="alert">{{ tr('pdev.timer_off') }}</p>
                    @if (session.canEdit()) { <button class="btn ghost resume" type="button" [disabled]="store.busy().has('pump')" (click)="store.resumeSchedule()">{{ tr('pdev.switch_on') }}</button> }
                  </div>
                }
                <p class="muted small plan">{{ deviceLine(ds) }} <a routerLink="/zeitplaene">{{ tr('control.zeitplaene') }}</a></p>
              }
            }
            @if (c.pump_schedule; as ps) {
              @if (!rinsing(p.device)) {
                <p class="muted small plan">{{ tr('control.pumpenplan', {p0: (ps.next_change ? ': ' + ps.next_percent + ' % ' + planWhen(ps.next_change) : tr('control.aktiv')), p1: (ps.override ? tr('control.manuell_uebersteuert') : '')}) }} <a routerLink="/zeitplaene">{{ tr('control.zeitplaene') }}</a></p>
              }
            }
          </section>
        }

        @if (c.heating || c.feeding) {
        <div class="stack">
        @if (c.heating) { <app-heating-card /> }
        @if (c.feeding; as f) {
          <section class="card feed" [class.active]="f.active">
            <h2>{{ tr('control.fuetterung') }}</h2>
            @if (f.active) {
              <div class="speed"><span class="num">{{ clock() }}</span><span class="unit">{{ tr('control.min') }}</span></div>
              <p class="muted">{{ tr('control.fuetterungsmodus_laeuft') }}</p>
              @if (modeText(c, 'feeding'); as m) { <p class="muted small">{{ tr('modes.until_end', { text: m }) }}</p> }
              @if (session.canEdit()) { <button class="btn stop" type="button" [disabled]="store.busy().has('feeding')" (click)="store.feed(false)">{{ tr('control.abbrechen') }}</button> } @else { <app-view-only /> }
            } @else {
              <p class="muted">{{ tr('control.startet_den_fuetterungsmodus_der') }}</p>
              @if (modeText(c, 'feeding'); as m) { <p class="muted small modes">{{ m }}</p> }
              @if (session.canEdit()) { <button class="btn" type="button" [disabled]="store.busy().has('feeding') || f.active === null" (click)="store.feed(true)">{{ tr('control.fuetterung_starten') }}</button> } @else { <app-view-only /> }
            }
          </section>
        }
        </div>
        }

        @if (session.on('vacation')) { <app-vacation-card /> }
      </div>
      <p class="muted"><a routerLink="/zeitplaene">{{ tr('control.zeitplaene') }}</a> · @if (session.on('scenes')) { <a routerLink="/szenen">{{ tr('scn.title') }}</a> · } @if (session.on('maintenance')) { <a routerLink="/wartung">{{ tr('nav.maintenance') }}</a> · } <a routerLink="/protokoll">{{ tr('control.schaltprotokoll') }}</a> · <a routerLink="/einstellungen">{{ tr('control.einstellungen') }}</a></p>
    } @else if (!store.failed()) {
      <p class="muted">{{ tr('control.lade_geraete') }}</p>
    }
  `,
  styles: `
    h1 { font-size: 1.9rem; margin-bottom: 18px; }
    h2 { font-size: 1.1rem; margin-bottom: 6px; }
    .alert { margin: 0 0 12px; padding: 12px 16px; border-radius: 14px; background: var(--card); border: 1px solid var(--warn); }
    .alert.alarm { border-color: var(--alarm); }
    .grid { display: grid; gap: 18px; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); align-items: start; margin-bottom: 18px; }
    .stack { display: grid; gap: 18px; align-content: start; }
    .speed { display: flex; align-items: baseline; gap: 4px; margin: 10px 0 8px; font-family: var(--font-display); }
    .num { font-size: 3rem; font-weight: 700; letter-spacing: -0.03em; }
    .unit { font-size: 1.2rem; color: var(--muted); }
    input[type='range'] { width: 100%; height: 44px; accent-color: var(--accent); }
    .presets { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 6px; }
    .presets button { background: transparent; border: 1px solid var(--card-edge); border-radius: 999px; padding: 8px 16px; min-height: 44px; color: var(--muted); }
    .presets button.on { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); font-weight: 700; }
    .small { font-size: 0.85rem; margin: 10px 0 0; }
    .feed p { margin: 6px 0 14px; }
    .feed.active { border-color: var(--accent); }
    .btn.stop { background: transparent; color: var(--text); border: 1px solid var(--card-edge); }
    a { color: var(--accent); }
    .plan { margin-top: 4px; }
    .note { margin: 6px 0 0; padding: 8px 12px; border-radius: 12px; border: 1px solid var(--card-edge); font-size: 0.9rem; }
    .note.alarm { border-color: var(--alarm); }
    .pump.rinsing { border-color: var(--accent); }
    .lbl { margin: 14px 0 0; color: var(--muted); font-size: 0.9rem; font-weight: 600; }
    .seg { display: grid; grid-template-columns: repeat(4, 1fr); margin-top: 6px; border: 1px solid var(--card-edge); border-radius: 14px; overflow: hidden; }
    .seg button { background: transparent; border: 0; border-right: 1px solid var(--card-edge); min-height: 44px; padding: 8px 2px; color: var(--muted); font-size: 0.92rem; }
    .seg button:last-child { border-right: 0; }
    .seg button.on { background: var(--accent); color: var(--accent-ink); font-weight: 700; }
    .seg button:disabled { cursor: default; }
    .seg button:disabled:not(.on) { opacity: 0.5; }
    .num.s { font-size: 2rem; }
    .dim { opacity: 0.45; }
    .presets button:disabled { opacity: 0.5; cursor: default; }
    .rinse { border-top: 1px solid var(--card-edge); margin-top: 16px; padding-top: 12px; }
    .rhead { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
    .rhead h3 { font-size: 1.05rem; }
    .rinse .small { margin-top: 6px; }
    .dev-override { display: grid; gap: 8px; margin-top: 10px; }
    .dev-override .note { margin: 0; border-color: color-mix(in srgb, var(--water) 55%, transparent); }
    .dev-override .note.alarm { border-color: var(--alarm); }
    .btn.ghost { background: transparent; color: var(--accent); border: 1px solid var(--accent); }
  `,
})
export class Control implements OnInit {
  protected readonly tr = t;
  protected readonly modeText = modeText;
  protected readonly pumpNotes = pumpNotes;
  protected readonly modes = PUMP_MODES;
  protected readonly freqPresets = FREQ_PRESETS;
  protected readonly freqMin = FREQ_MIN;
  protected readonly rinsing = rinsing;
  protected readonly programRunning = programRunning;
  protected readonly rinseInfo = rinseInfo;
  protected readonly rinseBack = rinseBack;
  protected readonly endsAtText = endsAtText;
  protected readonly fmtT = fmtT;
  store = inject(ControlStore);
  session = inject(Session);
  private destroyRef = inject(DestroyRef);
  drag = signal<number | null>(null);
  fdrag = signal<number | null>(null);
  private now = signal(Date.now());

  shown = computed(() => this.drag() ?? Math.round(this.store.data()?.pump?.speed ?? 0));
  shownFreq = computed(() => this.fdrag() ?? Math.round(this.store.data()?.pump?.device?.frequency ?? FREQ_MIN));

  /** Restzeit des Spülens; Ende in Serverzeit, damit eine falsch gehende Uhr am Handy nicht stört */
  rinseClock = computed(() => {
    const c = this.store.data(), end = c?.pump?.device?.ends_at;
    if (!c || !end) return '';
    return remainingClock(end, c.server_time + (this.now() - this.store.receivedAt()));
  });

  clock = computed(() => {
    const f = this.store.data()?.feeding;
    const elapsed = (this.now() - this.store.receivedAt()) / 1000;
    const s = Math.max(0, Math.round((f?.remaining_s ?? 0) - elapsed));
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
  });

  ngOnInit() {
    this.store.watch(this.destroyRef);
    const t = setInterval(() => this.now.set(Date.now()), 1000);
    this.destroyRef.onDestroy(() => clearInterval(t));
  }

  release(v: number) {
    this.drag.set(v);
    this.store.setSpeed(v);
    setTimeout(() => this.drag.set(null), 1500);
  }

  /** Modus und Frequenz gesperrt: nur ansehen, Befehl läuft, Pumpe nicht verbunden oder Programm des Adapters läuft */
  waveOff(p: PumpInfo) {
    const d = p.device;
    return !this.session.canEdit() || this.store.busy().has('pump') || !d || !d.connected || programRunning(d);
  }

  rinseOff(c: Controls, d: SmartDriftInfo) {
    return this.store.busy().has('rinse') || !d.connected || !!c.feeding?.active || !!c.waterchange?.active;
  }

  setMode(i: number, current: PumpMode | null | undefined) {
    if (PUMP_MODES[i] !== current) this.store.setWave({ mode: i });
  }

  releaseFreq(v: number) {
    this.fdrag.set(v);
    this.store.setWave({ frequency: v });
    setTimeout(() => this.fdrag.set(null), 1500);
  }

  /** Zeile zum Zeitplan der SmartDrift (Betrieb „Pumpe“): was jetzt gilt und was als Nächstes kommt */
  deviceLine(ds: DeviceScheduleBrief) {
    const now = ds.timer && ds.now ? tl('pdev.line_now', { e: entryText(ds.now) }) : '';
    const next = ds.next ? tl('pdev.line_next', { t: this.timeOf(ds.next.at), e: entryText(ds.next) }) : '';
    return tl('pdev.line', { parts: [now, next].filter(Boolean).join(' · ') || tl('control.aktiv') });
  }

  readonly deviceOff = deviceScheduleOff;

  timeOf(ms: number | null | undefined) {
    if (!ms) return '–';
    const t = new Date(ms), tm = t.toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit' });
    return t.toDateString() === new Date().toDateString() ? tm : tl('pdev.tomorrow', { t: tm });
  }

  planWhen(ms: number) {
    const t = new Date(ms), tm = t.toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit' });
    return t.toDateString() === new Date().toDateString() ? tl('when.today_at', { t: tm }) : tl('when.day_short', { d: t.toLocaleDateString(locale(), { weekday: 'short' }), t: tm });
  }

  presets(min: number, max: number, floor?: number | null) {
    return pumpPresets(min, max, floor);
  }
}
