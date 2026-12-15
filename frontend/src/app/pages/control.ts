import { Component, DestroyRef, OnInit, computed, inject, signal } from '@angular/core';
import { tl } from '../core/i18n';
import { locale, t } from '../core/i18n';
import { ControlStore } from '../core/controls';
import { fmtT } from '../core/api';
import { DeviceList } from '../ui/device-list';
import { VacationCard } from '../ui/vacation-card';
import { HeatingCard } from '../ui/heating-card';
import { ScenesCard } from '../ui/scenes-card';
import { RouterLink } from '@angular/router';

import { Session } from '../core/session';
import { modeText } from '../core/modes';
import { pumpNotes, pumpPresets } from '../core/pump';
@Component({
  selector: 'app-control',
  imports: [DeviceList, RouterLink, VacationCard, HeatingCard, ScenesCard],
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
          <section class="card pump">
            <h2>{{ p.name }}</h2>
            @for (n of pumpNotes(p); track n.text) { <p class="note" [class.alarm]="n.alarm" [attr.role]="n.alarm ? 'alert' : null">{{ n.text }}</p> }
            <div class="speed"><span class="num">{{ shown() }}</span><span class="unit">%</span></div>
            <input type="range" [min]="p.min" [max]="p.max" step="1" [value]="shown()" [attr.aria-label]="tr('control.drehzahl_in_prozent')"
                   [disabled]="store.busy().has('pump') || p.speed === null || !session.canEdit()"
                   (input)="drag.set(+$any($event.target).value)" (change)="release(+$any($event.target).value)" />
            <div class="presets">
              @for (v of presets(p.min, p.max, p.floor); track v) {
                <button type="button" [class.on]="shown() === v" [disabled]="store.busy().has('pump') || p.speed === null || !session.canEdit()" (click)="release(v)">{{ v }} %</button>
              }
            </div>
            @if (session.canEdit()) { <p class="muted small">{{ tr('control.der_wert_wird_beim') }}@if (p.floor) { {{ ' ' + tr('pump.floor_hint', { n: p.floor }) }} }</p> } @else { <p class="muted small">{{ tr('auth.nur_ansehen') }}</p> }
            @if (p.hold) { <p class="muted small plan">{{ tr(p.hold === 'waterchange' ? 'modes.pump_hold_waterchange' : 'modes.pump_hold_feeding') }}</p> }
            @if (c.pump_schedule; as ps) {
              <p class="muted small plan">{{ tr('control.pumpenplan', {p0: (ps.next_change ? ': ' + ps.next_percent + ' % ' + planWhen(ps.next_change) : tr('control.aktiv')), p1: (ps.override ? tr('control.manuell_uebersteuert') : '')}) }} <a routerLink="/zeitplaene">{{ tr('control.zeitplaene') }}</a></p>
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
              @if (session.canEdit()) { <button class="btn stop" type="button" [disabled]="store.busy().has('feeding')" (click)="store.feed(false)">{{ tr('control.abbrechen') }}</button> }
            } @else {
              <p class="muted">{{ tr('control.startet_den_fuetterungsmodus_der') }}</p>
              @if (modeText(c, 'feeding'); as m) { <p class="muted small modes">{{ m }}</p> }
              @if (session.canEdit()) { <button class="btn" type="button" [disabled]="store.busy().has('feeding') || f.active === null" (click)="store.feed(true)">{{ tr('control.fuetterung_starten') }}</button> }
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
  `,
})
export class Control implements OnInit {
  protected readonly tr = t;
  protected readonly modeText = modeText;
  protected readonly pumpNotes = pumpNotes;
  protected readonly fmtT = fmtT;
  store = inject(ControlStore);
  session = inject(Session);
  private destroyRef = inject(DestroyRef);
  drag = signal<number | null>(null);
  private now = signal(Date.now());

  shown = computed(() => this.drag() ?? Math.round(this.store.data()?.pump?.speed ?? 0));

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

  planWhen(ms: number) {
    const t = new Date(ms), tm = t.toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit' });
    return t.toDateString() === new Date().toDateString() ? tl('when.today_at', { t: tm }) : tl('when.day_short', { d: t.toLocaleDateString(locale(), { weekday: 'short' }), t: tm });
  }

  presets(min: number, max: number, floor?: number | null) {
    return pumpPresets(min, max, floor);
  }
}
