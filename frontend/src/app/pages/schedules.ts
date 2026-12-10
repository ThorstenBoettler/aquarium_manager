import { NgTemplateOutlet } from '@angular/common';
import { dtf, locale, t, tl } from '../core/i18n';
import { Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { PumpSchedulesCard } from '../ui/pump-schedules';
import { ApiService, Scene, Schedule, ScheduleDevice, ScheduleDraft, Slot, SunInfo, TimeMode } from '../core/api';
import { sceneIcon, timerText } from '../core/scenes';
import { UiSlot, durText, fromUiSlot, intervalStarts, toUiSlot } from '../core/schedules';

const DAYS = ['Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So'];
const tm: { format(d: Date | number): string } = { format: (d) => dtf({ hour: '2-digit', minute: '2-digit' }).format(d) };
const hhmm = (m: number) => `${String(Math.floor(m / 60) % 24).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;

interface Draft extends Omit<ScheduleDraft, 'slots'> { id?: number; slots: UiSlot[] }

import { Session } from '../core/session';
@Component({
  selector: 'app-schedules',
  imports: [FormsModule, NgTemplateOutlet, RouterLink, PumpSchedulesCard],
  template: `
    <h1>{{ tr('control.zeitplaene') }}</h1>
    @if (error()) { <p class="alert" role="alert">{{ error() }}</p> }

    @if (loaded()) {
      @if (sun(); as su) {
        <p class="muted sun">{{ tr('schedules.heute_sonnenaufgang_uhr_sonnenuntergang', {p0: (su.sunrise), p1: (su.sunset)}) }}</p>
      } @else {
        <p class="muted sun">{{ tr('schedules.fuer_zeiten_nach_sonnenauf') }} <a routerLink="/einstellungen">{{ tr('control.einstellungen') }}</a> {{ tr('schedules.gt_allgemein') }}</p>
      }
    }

    @for (dev of devices(); track dev.key) {
      <section class="card">
        <div class="head">
          <h2>{{ dev.name }}</h2>
          <span class="status" [class.on]="dev.on">{{ dev.on === null ? tr('schedules.unbekannt') : dev.on ? tr('scn.on') : tr('scn.off') }}</span>
        </div>

        <div class="band" role="img" [attr.aria-label]="tr('schedules.heute', {p0: todayText(dev)})">
          @for (iv of dev.today; track iv[0]) {
            <i [style.left.%]="iv[0] / 14.4" [style.width.%]="(iv[1] - iv[0]) / 14.4"></i>
          }
          <b class="now" [style.left.%]="dev.now_min / 14.4"></b>
        </div>
        <div class="ticks"><span>0</span><span>6</span><span>12</span><span>18</span><span>{{ tr('schedules.24_uhr') }}</span></div>

        <p class="muted info">
          @if (!dev.has_active) { {{ tr('schedules.kein_aktiver_zeitplan_das') }} }
          @else {
            {{ tr('schedules.heute', {p0: (todayText(dev))}) }}
            @if (dev.next_change) { {{ tr('schedules.naechster_schaltpunkt', {p0: (dev.next_state ? 'ein' : 'aus'), p1: (when(dev.next_change))}) }} }
            @if (dev.override) { <b>{{ tr('schedules.manuell_uebersteuert') }}</b> {{ tr('schedules.bis_zum_naechsten_schaltpunkt') }} }
          }
        </p>

        <ul>
          @for (s of dev.schedules; track s.id) {
            <li [class.off]="!s.enabled">
              @if (draft()?.id === s.id) {
                <ng-container *ngTemplateOutlet="editor" />
              } @else {
                <div class="line">
                  <div class="txt">
                    <strong>{{ s.name }}</strong>
                    <span class="muted">{{ daysText(s.days) }} · {{ slotsText(s) }}</span>
                  </div>
                  <button type="button" role="switch" class="switch" [attr.aria-checked]="s.enabled" [attr.aria-label]="tr('schedules.aktiv', {p0: s.name})"
                          [disabled]="!session.canEdit()" (click)="toggle(s)"><span class="knob"></span></button>
                </div>
                @if (session.canEdit()) {
                <div class="actions">
                  <button type="button" class="link" (click)="edit(s)">{{ tr('schedules.bearbeiten') }}</button>
                  @if (deleting() === s.id) {
                    <button type="button" class="link danger" (click)="remove(s)">{{ tr('schedules.wirklich_loeschen') }}</button>
                    <button type="button" class="link" (click)="deleting.set(null)">{{ tr('control.abbrechen') }}</button>
                  } @else {
                    <button type="button" class="link" (click)="deleting.set(s.id)">{{ tr('schedules.loeschen') }}</button>
                  }
                </div>
                }
              }
            </li>
          }
        </ul>

        @if (!session.canEdit()) {
        } @else if (!draft()) {
          <button type="button" class="btn add" (click)="create(dev.key)">{{ tr('schedules.zeitplan_hinzufuegen') }}</button>
        } @else if (draft()?.id === undefined && draft()?.device === dev.key) {
          <ng-container *ngTemplateOutlet="editor" />
        }
      </section>
    } @empty {
      @if (loaded()) { <p class="card muted">{{ tr('schedules.kein_geraet_ist_fuer') }} <code>{{ tr('schedules.schedulable_true') }}</code> {{ tr('schedules.setzen') }}</p> }
    }

    <app-pump-schedules />

    @if (scenes().length && session.on('scenes')) {
      <section class="card scenes">
        <div class="head">
          <h2>{{ tr('scn.title') }}</h2>
          <a routerLink="/szenen">{{ tr(session.canEdit() ? 'scn.manage' : 'scn.show') }}</a>
        </div>
        <ul>
          @for (s of scenes(); track s.id) {
            <li class="line">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path [attr.d]="sceneIcon(s.icon)" /></svg>
              <div class="txt">
                <strong>{{ s.name }}</strong>
                <span class="muted">
                  @for (tmr of s.timers; track $index) { @if ($index) { · } <span [class.struck]="!tmr.enabled">{{ timerText(tmr) }}</span> }
                  @empty { {{ tr('scn.no_timer') }} }
                </span>
              </div>
              @if (s.next_run) { <span class="muted next">{{ when(s.next_run) }}</span> }
            </li>
          }
        </ul>
      </section>
    }

    <ng-template #editor>
      @if (draft(); as d) {
        <form class="editor" (ngSubmit)="save()">
          <label>{{ tr('schedules.name') }} <input name="name" [(ngModel)]="d.name" maxlength="80" required /></label>

          <div class="days" role="group" [attr.aria-label]="tr('schedules.wochentage')">
            @for (n of dayNames; track n; let i = $index) {
              <button type="button" [class.on]="d.days.includes(i)" (click)="toggleDay(d, i)">{{ n }}</button>
            }
          </div>
          <div class="presets">
            <button type="button" class="link" (click)="d.days = [0,1,2,3,4,5,6]">{{ tr('schedules.taeglich') }}</button>
            <button type="button" class="link" (click)="d.days = [0,1,2,3,4]">{{ tr('schedules.mo_fr') }}</button>
            <button type="button" class="link" (click)="d.days = [5,6]">{{ tr('schedules.wochenende') }}</button>
          </div>

          @for (sl of d.slots; track $index; let i = $index) {
            <div class="slot">
              @let sunS = locationSet() || sl.start_mode !== 'fixed';
              @let sunE = locationSet() || sl.end_mode !== 'fixed';
              @let lblS = sl.ivl ? tr('schedules.von') : tr('schedules.ein');
              @let lblE = sl.ivl ? tr('schedules.bis') : tr('schedules.aus');
              @let fixedBoth = sl.start_mode === 'fixed' && sl.end_mode === 'fixed' && !!sl.start && !!sl.end;
              <label class="wide">{{ tr('schedules.schaltart') }}
                <select [name]="'iv' + i" [(ngModel)]="sl.ivl">
                  <option [ngValue]="false">{{ tr('schedules.durchgehend_an') }}</option>
                  <option [ngValue]="true">{{ tr('schedules.intervall') }}</option>
                </select>
              </label>
              <div class="tfield">
                @if (sunS) {
                  <label>{{ lblS }}
                    <select [name]="'sm' + i" [(ngModel)]="sl.start_mode" [attr.aria-label]="tr('schedules.einschaltzeit_art')">
                      <option value="fixed">{{ tr('schedules.uhrzeit') }}</option>
                      @if (locationSet() || sl.start_mode === 'sunrise') { <option value="sunrise">{{ tr('schedules.sonnenaufgang') }}</option> }
                      @if (locationSet() || sl.start_mode === 'sunset') { <option value="sunset">{{ tr('schedules.sonnenuntergang') }}</option> }
                    </select>
                  </label>
                }
                @if (sl.start_mode === 'fixed') {
                  <label>{{ sunS ? tr('schedules.uhrzeit') : lblS }} <input type="time" [name]="'s' + i" [(ngModel)]="sl.start" required /></label>
                } @else {
                  <label class="off">{{ tr('schedules.versatz_in_minuten') }} <input type="number" step="5" inputmode="numeric" [name]="'so' + i" [(ngModel)]="sl.start_offset" /></label>
                }
              </div>
              <div class="tfield">
                @if (sunE) {
                  <label>{{ lblE }}
                    <select [name]="'em' + i" [(ngModel)]="sl.end_mode" [attr.aria-label]="tr('schedules.ausschaltzeit_art')">
                      <option value="fixed">{{ tr('schedules.uhrzeit') }}</option>
                      @if (locationSet() || sl.end_mode === 'sunrise') { <option value="sunrise">{{ tr('schedules.sonnenaufgang') }}</option> }
                      @if (locationSet() || sl.end_mode === 'sunset') { <option value="sunset">{{ tr('schedules.sonnenuntergang') }}</option> }
                    </select>
                  </label>
                }
                @if (sl.end_mode === 'fixed') {
                  <label>{{ sunE ? tr('schedules.uhrzeit') : lblE }} <input type="time" [name]="'e' + i" [(ngModel)]="sl.end" required /></label>
                } @else {
                  <label class="off">{{ tr('schedules.versatz_in_minuten') }} <input type="number" step="5" inputmode="numeric" [name]="'eo' + i" [(ngModel)]="sl.end_offset" /></label>
                }
              </div>
              @if (sl.ivl) {
                <div class="tfield">
                  <label [attr.for]="'ev' + i">{{ tr('schedules.alle') }}</label>
                  <div class="num">
                    <input type="number" min="1" inputmode="numeric" [id]="'ev' + i" [name]="'ev' + i" [(ngModel)]="sl.evN" required />
                    <select [name]="'evu' + i" [(ngModel)]="sl.evU" [attr.aria-label]="tr('schedules.einheit')">
                      <option [ngValue]="1">{{ tr('schedules.minuten') }}</option>
                      <option [ngValue]="60">{{ tr('schedules.stunden') }}</option>
                    </select>
                  </div>
                </div>
                <div class="tfield">
                  <label [attr.for]="'on' + i">{{ tr('schedules.jeweils_an_fuer') }}</label>
                  <div class="num">
                    <input type="number" min="1" inputmode="numeric" [id]="'on' + i" [name]="'on' + i" [(ngModel)]="sl.onN" required />
                    <select [name]="'onu' + i" [(ngModel)]="sl.onU" [attr.aria-label]="tr('schedules.einheit')">
                      <option [ngValue]="1">{{ tr('schedules.minuten') }}</option>
                      <option [ngValue]="60">{{ tr('schedules.stunden') }}</option>
                    </select>
                  </div>
                </div>
                @if (ivlPreview(sl); as pv) { <p class="muted tiny wide pv">{{ pv }}</p> }
              }
              @if (d.slots.length > 1 || sl.ivl || (fixedBoth && sl.end <= sl.start)) {
                <div class="slotfoot">
                  @if (fixedBoth && sl.ivl && sl.end === sl.start) { <span class="muted tiny">{{ tr('schedules.ganzer_tag') }}</span> }
                  @else if (fixedBoth && sl.end <= sl.start) { <span class="muted tiny">{{ tr('schedules.ueber_mitternacht') }}</span> }
                  @else if (sl.ivl) { <button type="button" class="link" (click)="wholeDay(sl)">{{ tr('schedules.ganzen_tag_setzen') }}</button> }
                  @else { <span></span> }
                  @if (d.slots.length > 1) { <button type="button" class="link danger" (click)="d.slots.splice(i, 1)" [attr.aria-label]="tr('schedules.zeitfenster_entfernen')">{{ tr('schedules.entfernen') }}</button> }
                </div>
              }
            </div>
          }
          @if (d.slots.length < 6) {
            <button type="button" class="link" (click)="d.slots.push(newSlot('16:00', '21:00'))">{{ tr('schedules.zeitfenster_hinzufuegen') }}</button>
          }

          @if (formError()) { <p class="err" role="alert">{{ formError() }}</p> }
          <div class="buttons">
            <button class="btn" type="submit" [disabled]="saving()">{{ tr('schedules.speichern') }}</button>
            <button class="btn ghost" type="button" (click)="draft.set(null)">{{ tr('control.abbrechen') }}</button>
          </div>
        </form>
      }
    </ng-template>
  `,
  styles: `
    h1 { font-size: 1.9rem; margin-bottom: 18px; }
    h2 { font-size: 1.15rem; }
    .card { margin-bottom: 18px; max-width: 760px; }
    .alert { padding: 12px 16px; border-radius: 14px; background: var(--card); border: 1px solid var(--alarm); }
    .head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 14px; }
    .status { font-size: 0.85rem; padding: 3px 12px; border-radius: 999px; border: 1px solid var(--card-edge); color: var(--muted); }
    .status.on { color: var(--accent); border-color: var(--accent); }
    .band { position: relative; height: 26px; border-radius: 9px; background: rgba(127, 160, 170, 0.16); overflow: hidden; }
    .band i { position: absolute; top: 0; bottom: 0; background: var(--accent); opacity: 0.85; }
    .band .now { position: absolute; top: -2px; bottom: -2px; width: 2px; background: var(--text); }
    .ticks { display: flex; justify-content: space-between; font-size: 0.75rem; color: var(--muted); margin-top: 4px; }
    .info { margin: 12px 0 8px; font-size: 0.92rem; }
    ul { list-style: none; margin: 0 0 12px; padding: 0; }
    li { padding: 12px 0; border-top: 1px solid var(--card-edge); }
    li.off .txt { opacity: 0.55; }
    .line { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
    .txt { display: grid; line-height: 1.3; }
    .txt .muted { font-size: 0.9rem; }
    .actions { display: flex; gap: 16px; margin-top: 4px; }
    .link { background: none; border: 0; padding: 8px 0; color: var(--accent); min-height: 40px; }
    .link.danger { color: var(--alarm); }
    .switch { position: relative; width: 62px; height: 36px; border-radius: 999px; border: 1px solid var(--card-edge); background: rgba(127, 160, 170, 0.25); flex: none; padding: 0; transition: background .2s; }
    .knob { position: absolute; top: 3px; left: 3px; width: 28px; height: 28px; border-radius: 50%; background: #fff; transition: transform .2s; box-shadow: 0 1px 4px rgba(0, 0, 0, .35); }
    .switch[aria-checked='true'] { background: var(--accent); border-color: var(--accent); }
    .switch[aria-checked='true'] .knob { transform: translateX(26px); }
    .editor { display: grid; gap: 12px; padding: 4px 0; }
    label { display: grid; gap: 4px; font-size: 0.9rem; color: var(--muted); }
    input { background: transparent; border: 1px solid var(--card-edge); border-radius: 12px; padding: 10px 12px; min-height: 46px; color: var(--text); }
    .days { display: flex; gap: 6px; flex-wrap: wrap; }
    .days button { appearance: none; -webkit-appearance: none; box-sizing: border-box; flex: none; width: clamp(38px, 11.5vw, 46px); aspect-ratio: 1; padding: 0;
      display: inline-flex; align-items: center; justify-content: center; text-align: center; line-height: 1; border-radius: 50%;
      border: 1px solid var(--card-edge); background: transparent; color: var(--muted); }
    .days button.on { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); font-weight: 700; }
    .presets { display: flex; gap: 16px; }
    /* Zwei gleich breite Spalten; minmax(0, 1fr) verhindert, dass die Zeitfelder auf dem Handy überlappen */
    .slot { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; align-items: start; padding: 12px 0; border-top: 1px solid var(--card-edge); }
    .slot:first-of-type { border-top: 0; }
    .slotfoot { grid-column: 1 / -1; display: flex; align-items: center; justify-content: space-between; gap: 12px; }
    .tfield { display: grid; gap: 6px; min-width: 0; }
    .tfield label { min-width: 0; }
    .tfield input, .tfield select { width: 100%; min-width: 0; max-width: 100%; -webkit-appearance: none; appearance: none; }
    .tfield input[type='time'] { display: block; text-align: left; }
    .tfield .off { font-size: 0.8rem; }
    .tiny { font-size: 0.8rem; }
    .wide { grid-column: 1 / -1; }
    .pv { margin: 0; }
    .num { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 6px; }
    .tfield .num select { padding-left: 10px; padding-right: 26px; background-position: right 8px center; }
    select { background: transparent; border: 1px solid var(--card-edge); border-radius: 12px; padding: 10px 12px; min-height: 46px; color: var(--text); }
    select option { background: var(--deep); color: var(--text); }
    .sun { margin: 0 0 14px; }
    .sun a { color: var(--accent); }
    .err { margin: 0; color: var(--alarm); }
    .buttons { display: flex; gap: 10px; }
    .btn.ghost { background: transparent; color: var(--text); border: 1px solid var(--card-edge); }
    .add { background: transparent; color: var(--accent); border: 1px solid var(--accent); }
    code { font-size: 0.9em; }
    .scenes .head a { color: var(--accent); font-size: 0.9rem; }
    .scenes ul { margin: 0; }
    .scenes li { justify-content: flex-start; }
    .scenes .txt { flex: 1; min-width: 0; }
    .scenes svg { width: 24px; height: 24px; flex: none; fill: none; stroke: var(--accent); stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
    .scenes .next { font-size: 0.85rem; text-align: right; }
    .struck { text-decoration: line-through; }
  `,
})
export class SchedulesPage implements OnInit {
  protected readonly tr = t;
  private api = inject(ApiService);
  session = inject(Session);
  devices = signal<ScheduleDevice[]>([]);
  loaded = signal(false);
  error = signal('');
  formError = signal('');
  saving = signal(false);
  draft = signal<Draft | null>(null);
  deleting = signal<number | null>(null);
  dayNames = DAYS;
  locationSet = signal(false);
  sun = signal<SunInfo | null>(null);
  scenes = signal<Scene[]>([]);
  protected readonly sceneIcon = sceneIcon;
  protected readonly timerText = timerText;

  ngOnInit() {
    this.load();
    if (this.session.on('scenes')) this.api.scenes().subscribe({ next: (o) => this.scenes.set(o.scenes), error: () => this.scenes.set([]) });
  }

  load() {
    this.api.schedules().subscribe({
      next: (r) => { this.devices.set(r.devices); this.locationSet.set(r.location_set); this.sun.set(r.sun); this.loaded.set(true); this.error.set(''); },
      error: () => this.error.set(tl('schedules.die_zeitplaene_konnten_nicht')),
    });
  }

  newSlot(start: string, end: string): UiSlot {
    return toUiSlot({ start, end, start_mode: 'fixed', start_offset: 0, end_mode: 'fixed', end_offset: 0 });
  }

  wholeDay(sl: UiSlot) {
    Object.assign(sl, { start_mode: 'fixed', end_mode: 'fixed', start: '00:00', end: '00:00' });
  }

  /** „Ein um 08:00, 11:00, 14:00 … je 15 min“ für Fenster mit festen Uhrzeiten */
  ivlPreview(sl: UiSlot): string {
    const s = fromUiSlot(sl);
    if (!s?.interval_every || !s.interval_on || sl.start_mode !== 'fixed' || sl.end_mode !== 'fixed' || !sl.start || !sl.end) return '';
    const starts = intervalStarts(sl.start, sl.end, s.interval_every);
    const shown = starts.slice(0, 6).map(hhmm).join(', ') + (starts.length > 6 ? ' …' : '');
    return tl('schedules.vorschau', { n: starts.length, t: shown, d: durText(s.interval_on) });
  }

  create(device: string) {
    this.formError.set('');
    this.draft.set({ device, name: tl('schedules.neuer_zeitplan'), enabled: true, days: [0, 1, 2, 3, 4, 5, 6], slots: [this.newSlot('08:00', '12:00')] });
  }

  edit(s: Schedule) {
    this.formError.set('');
    this.draft.set({ ...s, days: [...s.days], slots: s.slots.map(toUiSlot) });
  }

  toggleDay(d: Draft, i: number) {
    d.days = d.days.includes(i) ? d.days.filter((x) => x !== i) : [...d.days, i];
  }

  save() {
    const d = this.draft();
    if (!d) return;
    if (!d.name.trim()) { this.formError.set(tl('schedules.bitte_einen_namen_eingeben')); return; }
    if (!d.days.length) { this.formError.set(tl('schedules.bitte_mindestens_einen_wochentag')); return; }
    const bad = d.slots.some((s) => (s.start_mode === 'fixed' && !s.start) || (s.end_mode === 'fixed' && !s.end)
      || (!s.ivl && s.start_mode === 'fixed' && s.end_mode === 'fixed' && s.start === s.end));
    if (bad) { this.formError.set(tl('schedules.jedes_zeitfenster_braucht_eine')); return; }
    const slots = d.slots.map(fromUiSlot);
    if (slots.some((s) => s === null)) { this.formError.set(tl('schedules.intervall_ungueltig')); return; }
    const { id, ...rest } = d;
    const body: ScheduleDraft = { ...rest, slots: slots as Slot[] };
    this.saving.set(true);
    const req = id === undefined ? this.api.createSchedule(body) : this.api.updateSchedule(id, body);
    req.subscribe({
      next: () => { this.saving.set(false); this.draft.set(null); this.load(); },
      error: (e) => { this.saving.set(false); this.formError.set(e.error?.detail?.[0]?.msg ?? e.error?.detail ?? tl('schedules.speichern_fehlgeschlagen')); },
    });
  }

  toggle(s: Schedule) {
    const { id, ...body } = s;
    this.api.updateSchedule(id, { ...body, enabled: !s.enabled }).subscribe({ next: () => this.load(), error: () => this.error.set(tl('schedules.aenderung_fehlgeschlagen')) });
  }

  remove(s: Schedule) {
    this.deleting.set(null);
    this.api.deleteSchedule(s.id).subscribe({ next: () => this.load(), error: () => this.error.set(tl('schedules.loeschen_fehlgeschlagen')) });
  }

  daysText(days: number[]) {
    const d = [...days].sort();
    if (d.length === 7) return tl('schedules.taeglich');
    if (d.join() === '0,1,2,3,4') return tl('schedules.mo_fr');
    if (d.join() === '5,6') return tl('schedules.wochenende');
    return d.map((i) => DAYS[i]).join(', ');
  }
  private timeText(mode: TimeMode, t: string, off: number) {
    if (mode === 'fixed') return t;
    const base = mode === 'sunrise' ? tl('schedules.sonnenaufgang') : tl('schedules.sonnenuntergang');
    return off ? `${base} ${off > 0 ? '+' : '−'}${Math.abs(off)} min` : base;
  }
  slotsText(s: Schedule) {
    return s.slots.map((x) => {
      const allDay = x.start_mode === 'fixed' && x.end_mode === 'fixed' && x.start === x.end;
      const win = allDay ? tl('schedules.ganztags') : `${this.timeText(x.start_mode, x.start, x.start_offset)} – ${this.timeText(x.end_mode, x.end, x.end_offset)}`;
      if (!x.interval_on || !x.interval_every) return win;
      return tl('schedules.intervall_text', { every: durText(x.interval_every), on: durText(x.interval_on), win });
    }).join(' · ');
  }
  todayText(dev: ScheduleDevice) {
    const iv = dev.today;
    if (!iv.length) return tl('schedules.nicht_eingeschaltet');
    // Viele kurze Intervalle: zusammenfassen statt einer langen Liste
    if (iv.length > 6) return tl('schedules.heute_n_mal', { n: iv.length, a: hhmm(iv[0][0]), b: hhmm(iv[iv.length - 1][1]) });
    return iv.map(([a, b]) => `${hhmm(a)}–${hhmm(b)}`).join(', ');
  }
  when(ms: number) {
    const t = new Date(ms);
    return t.toDateString() === new Date().toDateString()
      ? tl('when.today_at', { t: tm.format(t) })
      : tl('when.day_at_long', { d: t.toLocaleDateString(locale(), { weekday: 'long' }), t: tm.format(t) });
  }
}
