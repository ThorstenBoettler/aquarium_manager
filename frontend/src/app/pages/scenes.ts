import { Component, OnInit, inject, signal } from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { ApiService, Scene, SceneAction, SceneDraft, SceneTargets, SceneTimer } from '../core/api';
import { dtf, locale, t, tl } from '../core/i18n';
import { actionsText, durationText, sceneIcon, timerText, weekdays } from '../core/scenes';
import { Session } from '../core/session';
import { pumpRuns } from '../core/pump';
import { userLabel } from '../core/user-label';

type Choice = 'keep' | 'on' | 'off';
interface Form {
  id?: number; name: string; icon: string;
  devices: Record<string, Choice>; pumpSet: boolean; pump: number; feeding: boolean; wc: 'keep' | 'start' | 'end';
  timed: boolean; duration: number; timers: SceneTimer[];
}

const tm: { format(d: Date | number): string } = { format: (d) => dtf({ hour: '2-digit', minute: '2-digit' }).format(d) };

/** Szenen verwalten: anlegen, ändern, sortieren, löschen; Dauer und automatische Auslösung (Zeitplan). */
@Component({
  selector: 'app-scenes',
  imports: [FormsModule, NgTemplateOutlet, RouterLink],
  template: `
    <h1>{{ tr('scn.title') }}</h1>
    <p class="muted intro">{{ tr('scn.page_intro') }} <a routerLink="/steuerung">{{ tr('scn.to_control') }}</a></p>
    @if (error()) { <p class="alert" role="alert">{{ error() }}</p> }

    @if (form() && form()!.id === undefined) {
      <section class="card">
        <h2>{{ tr('scn.new') }}</h2>
        @if (form(); as f) { <ng-container *ngTemplateOutlet="editor; context: { $implicit: f }" /> }
      </section>
    }

    @for (s of scenes(); track s.id; let first = $first; let last = $last) {
      <section class="card" [class.running]="s.running">
        @if (form()?.id === s.id) {
          <h2>{{ tr('scn.edit') }}</h2>
          <ng-container *ngTemplateOutlet="editor; context: { $implicit: form() }" />
        } @else {
          <div class="head">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path [attr.d]="icon(s.icon)" /></svg>
            <div class="txt">
              <h2>{{ s.name }}</h2>
              <span class="muted small">{{ actions(s) }}</span>
            </div>
            @if (session.canEdit() && !form()) {
              <div class="order">
                <button type="button" class="icon" [disabled]="first" [attr.aria-label]="tr('scn.up')" (click)="move(s, -1)">↑</button>
                <button type="button" class="icon" [disabled]="last" [attr.aria-label]="tr('scn.down')" (click)="move(s, 1)">↓</button>
              </div>
            }
          </div>
          <p class="muted small meta">
            {{ s.duration_min ? tr('scn.resets_after', { t: duration(s.duration_min) }) : tr('scn.stays') }}
            @for (tmr of s.timers; track $index) { · <span [class.off]="!tmr.enabled">{{ timer(tmr) }}</span> }
            @if (s.next_run) { · {{ tr('scn.next_run', { t: when(s.next_run) }) }} }
            @if (s.running) { · <b class="on">{{ tr('scn.is_running', { t: clock(s.running.until) }) }}</b> }
            @if (s.user) { · {{ tr('scn.created_by', { u: userLabel(s.user) }) }} }
          </p>
          @if (session.canEdit() && !form()) {
            <div class="actions">
              <button type="button" class="link" (click)="edit(s)">{{ tr('schedules.bearbeiten') }}</button>
              @if (deleting() === s.id) {
                <button type="button" class="link danger" (click)="remove(s)">{{ tr('schedules.wirklich_loeschen') }}</button>
                <button type="button" class="link" (click)="deleting.set(null)">{{ tr('control.abbrechen') }}</button>
              } @else {
                <button type="button" class="link" (click)="deleting.set(s.id)">{{ tr('schedules.loeschen') }}</button>
              }
            </div>
            @if (deleting() === s.id && s.running) { <p class="muted small">{{ tr('scn.delete_running') }}</p> }
          }
        }
      </section>
    } @empty {
      @if (loaded() && !form()) { <p class="card muted">{{ tr('scn.none') }}</p> }
    }

    @if (session.canEdit() && !form() && loaded()) {
      <button type="button" class="btn add" (click)="create()">{{ tr('scn.add') }}</button>
    }

    <ng-template #editor let-f>
      <form class="editor" (ngSubmit)="save()">
        <label>{{ tr('schedules.name') }} <input name="name" [(ngModel)]="f.name" maxlength="60" required [placeholder]="tr('scn.name_hint')" /></label>

        <div class="field">
          <span class="lbl">{{ tr('scn.icon') }}</span>
          <div class="icons" role="radiogroup" [attr.aria-label]="tr('scn.icon')">
            @for (k of icons(); track k) {
              <button type="button" role="radio" [attr.aria-checked]="f.icon === k" [class.on]="f.icon === k" [attr.aria-label]="k" (click)="f.icon = k">
                <svg viewBox="0 0 24 24" aria-hidden="true"><path [attr.d]="icon(k)" /></svg>
              </button>
            }
          </div>
        </div>

        @if (targets(); as tg) {
          <div class="field">
            <span class="lbl">{{ tr('scn.what') }}</span>
            <ul class="targets">
              @for (d of tg.devices; track d.key) {
                <li>
                  <span class="name">{{ d.name }}@if (d.heater) { <small class="muted">{{ tr('scn.heater_hint') }}</small> }</span>
                  <div class="seg" role="radiogroup" [attr.aria-label]="d.name">
                    <button type="button" [class.on]="f.devices[d.key] === 'keep'" (click)="f.devices[d.key] = 'keep'">{{ tr('scn.keep') }}</button>
                    @if (!d.heater) { <button type="button" [class.on]="f.devices[d.key] === 'on'" (click)="f.devices[d.key] = 'on'">{{ tr('scn.on') }}</button> }
                    <button type="button" [class.on]="f.devices[d.key] === 'off'" (click)="f.devices[d.key] = 'off'">{{ tr('scn.off') }}</button>
                  </div>
                </li>
              }
              @if (tg.pump; as p) {
                <li>
                  <span class="name">{{ p.name }}</span>
                  <div class="seg">
                    <button type="button" [class.on]="!f.pumpSet" (click)="f.pumpSet = false">{{ tr('scn.keep') }}</button>
                    <button type="button" [class.on]="f.pumpSet" (click)="f.pumpSet = true">{{ tr('scn.set_to') }}</button>
                  </div>
                  @if (f.pumpSet) {
                    <div class="pump">
                      <input type="range" name="pump" [min]="p.min" [max]="p.max" step="5" [(ngModel)]="f.pump" [attr.aria-label]="tr('control.drehzahl_in_prozent')" />
                      <b>{{ f.pump }} %</b>
                    </div>
                    @if (pumpRuns(f.pump, p.floor) !== +f.pump) { <small class="muted runs">{{ tr('pump.runs_at', { n: pumpRuns(f.pump, p.floor) }) }}</small> }
                  }
                </li>
              }
              @if (tg.waterchange) {
                <li>
                  <span class="name">{{ tr('scn.wc_mode') }}</span>
                  <div class="seg">
                    <button type="button" [class.on]="f.wc === 'keep'" (click)="f.wc = 'keep'">{{ tr('scn.keep') }}</button>
                    <button type="button" [class.on]="f.wc === 'start'" (click)="f.wc = 'start'">{{ tr('scn.start') }}</button>
                    <button type="button" [class.on]="f.wc === 'end'" (click)="f.wc = 'end'">{{ tr('scn.end') }}</button>
                  </div>
                </li>
              }
              @if (tg.feeding) {
                <li>
                  <label class="check"><input type="checkbox" name="feeding" [(ngModel)]="f.feeding" /> {{ tr('scn.feeding_start') }}</label>
                </li>
              }
            </ul>
          </div>
        }

        <div class="field">
          <label class="check"><input type="checkbox" name="timed" [(ngModel)]="f.timed" /> {{ tr('scn.timed') }}</label>
          @if (f.timed) {
            <div class="dur">
              <input type="number" name="duration" min="1" max="1440" step="5" inputmode="numeric" [(ngModel)]="f.duration" [attr.aria-label]="tr('scn.duration_min')" />
              <span>{{ tr('scn.minutes') }}</span>
              @for (m of [15, 30, 60, 120]; track m) { <button type="button" class="chip" [class.on]="f.duration === m" (click)="f.duration = m">{{ duration(m) }}</button> }
            </div>
            <p class="muted small">{{ tr('scn.timed_hint') }}</p>
          } @else {
            <p class="muted small">{{ tr('scn.untimed_hint') }}</p>
          }
        </div>

        <div class="field">
          <span class="lbl">{{ tr('scn.auto') }}</span>
          @for (tmr of f.timers; track $index; let i = $index) {
            <div class="timer">
              <div class="trow">
                <select [name]="'tm' + i" [(ngModel)]="tmr.mode" [attr.aria-label]="tr('schedules.einschaltzeit_art')">
                  <option value="fixed">{{ tr('schedules.uhrzeit') }}</option>
                  @if (locationSet() || tmr.mode === 'sunrise') { <option value="sunrise">{{ tr('schedules.sonnenaufgang') }}</option> }
                  @if (locationSet() || tmr.mode === 'sunset') { <option value="sunset">{{ tr('schedules.sonnenuntergang') }}</option> }
                </select>
                @if (tmr.mode === 'fixed') {
                  <input type="time" [name]="'tt' + i" [(ngModel)]="tmr.time" required [attr.aria-label]="tr('schedules.uhrzeit')" />
                } @else {
                  <input type="number" step="5" inputmode="numeric" [name]="'to' + i" [(ngModel)]="tmr.offset" [attr.aria-label]="tr('schedules.versatz_in_minuten')" [title]="tr('schedules.versatz_in_minuten')" />
                }
                <button type="button" role="switch" class="switch" [attr.aria-checked]="tmr.enabled" [attr.aria-label]="tr('scn.timer_active')" (click)="tmr.enabled = !tmr.enabled"><span class="knob"></span></button>
              </div>
              <div class="days" role="group" [attr.aria-label]="tr('schedules.wochentage')">
                @for (n of dayNames; track n; let d = $index) {
                  <button type="button" [class.on]="tmr.days.includes(d)" (click)="toggleDay(tmr, d)">{{ n }}</button>
                }
                <button type="button" class="link danger" (click)="f.timers.splice(i, 1)">{{ tr('schedules.entfernen') }}</button>
              </div>
            </div>
          }
          @if (f.timers.length < 6) {
            <button type="button" class="link" (click)="f.timers.push(newTimer())">{{ tr('scn.add_timer') }}</button>
          }
          @if (!f.timers.length) { <p class="muted small">{{ tr('scn.auto_hint') }}</p> }
        </div>

        @if (formError()) { <p class="err" role="alert">{{ formError() }}</p> }
        <div class="buttons">
          <button class="btn" type="submit" [disabled]="saving()">{{ tr('schedules.speichern') }}</button>
          <button class="btn ghost" type="button" (click)="form.set(null)">{{ tr('control.abbrechen') }}</button>
        </div>
      </form>
    </ng-template>
  `,
  styles: `
    h1 { font-size: 1.9rem; margin-bottom: 8px; }
    h2 { font-size: 1.15rem; margin: 0; }
    .intro { margin: 0 0 18px; max-width: 760px; }
    a { color: var(--accent); }
    .card { margin-bottom: 18px; max-width: 760px; }
    .card.running { border-color: var(--accent); }
    .alert { padding: 12px 16px; border-radius: 14px; background: var(--card); border: 1px solid var(--alarm); }
    .head { display: flex; gap: 12px; align-items: center; }
    .head .txt { display: grid; gap: 2px; flex: 1; min-width: 0; }
    svg { width: 28px; height: 28px; flex: none; fill: none; stroke: var(--accent); stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
    .small { font-size: 0.85rem; }
    .meta { margin: 10px 0 0; }
    .meta .off { text-decoration: line-through; }
    .on { color: var(--accent); }
    .order { display: flex; gap: 4px; }
    .icon { background: transparent; border: 1px solid var(--card-edge); border-radius: 10px; width: 40px; height: 40px; color: var(--text); padding: 0; }
    .icon:disabled { opacity: 0.35; }
    .actions { display: flex; gap: 16px; margin-top: 4px; }
    .link { background: none; border: 0; padding: 8px 0; color: var(--accent); min-height: 40px; }
    .link.danger { color: var(--alarm); }
    .field > .link { justify-self: start; }
    .add { background: transparent; color: var(--accent); border: 1px solid var(--accent); }
    .editor { display: grid; gap: 16px; margin-top: 12px; }
    label { display: grid; gap: 4px; font-size: 0.9rem; color: var(--muted); }
    .field { display: grid; gap: 8px; }
    .lbl { font-size: 0.9rem; color: var(--muted); }
    input, select { background: transparent; border: 1px solid var(--card-edge); border-radius: 12px; padding: 10px 12px; min-height: 46px; color: var(--text); }
    select option { background: var(--deep); color: var(--text); }
    .icons { display: flex; flex-wrap: wrap; gap: 6px; }
    .icons button { width: 46px; height: 46px; border-radius: 12px; border: 1px solid var(--card-edge); background: transparent; padding: 0;
      display: inline-flex; align-items: center; justify-content: center; }
    .icons button svg { width: 24px; height: 24px; stroke: var(--muted); }
    .icons button.on { border-color: var(--accent); background: color-mix(in srgb, var(--accent) 14%, transparent); }
    .icons button.on svg { stroke: var(--accent); }
    .targets { list-style: none; margin: 0; padding: 0; }
    .targets li { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px 12px; padding: 10px 0; border-top: 1px solid var(--card-edge); }
    .targets li:first-child { border-top: 0; }
    .name { display: grid; color: var(--text); }
    .name small { font-size: 0.78rem; max-width: 340px; }
    .seg { display: inline-flex; border: 1px solid var(--card-edge); border-radius: 999px; overflow: hidden; flex: none; }
    .seg button { background: transparent; border: 0; padding: 8px 14px; min-height: 40px; color: var(--muted); }
    .seg button + button { border-left: 1px solid var(--card-edge); }
    .seg button.on { background: var(--accent); color: var(--accent-ink); font-weight: 700; }
    .pump { display: flex; align-items: center; gap: 12px; width: 100%; }
    .runs { display: block; width: 100%; }
    .pump input { flex: 1; height: 40px; padding: 0; border: 0; accent-color: var(--accent); }
    .check { display: flex; align-items: center; gap: 10px; color: var(--text); font-size: 0.95rem; }
    .check input { width: 22px; height: 22px; min-height: 0; accent-color: var(--accent); }
    .dur { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
    .dur input { width: 96px; }
    .chip { background: transparent; border: 1px solid var(--card-edge); border-radius: 999px; padding: 6px 12px; min-height: 36px; color: var(--muted); }
    .chip.on { border-color: var(--accent); color: var(--accent); }
    .timer { display: grid; gap: 8px; padding: 10px 0; border-top: 1px solid var(--card-edge); }
    .trow { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) auto; gap: 8px; align-items: center; }
    .trow input, .trow select { width: 100%; min-width: 0; }
    .days { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
    .days button:not(.link) { width: clamp(36px, 10vw, 42px); aspect-ratio: 1; padding: 0; border-radius: 50%; border: 1px solid var(--card-edge);
      background: transparent; color: var(--muted); font-size: 0.8rem; }
    .days button.on { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); font-weight: 700; }
    .days .link { margin-left: auto; }
    .switch { position: relative; width: 62px; height: 36px; border-radius: 999px; border: 1px solid var(--card-edge); background: rgba(127, 160, 170, 0.25); flex: none; padding: 0; }
    .knob { position: absolute; top: 3px; left: 3px; width: 28px; height: 28px; border-radius: 50%; background: #fff; transition: transform .2s; box-shadow: 0 1px 4px rgba(0, 0, 0, .35); }
    .switch[aria-checked='true'] { background: var(--accent); border-color: var(--accent); }
    .switch[aria-checked='true'] .knob { transform: translateX(26px); }
    .err { margin: 0; color: var(--alarm); }
    .buttons { display: flex; gap: 10px; }
    .btn.ghost { background: transparent; color: var(--text); border: 1px solid var(--card-edge); }
  `,
})
export class ScenesPage implements OnInit {
  protected readonly tr = t;
  protected readonly icon = sceneIcon;
  protected readonly duration = durationText;
  protected readonly timer = timerText;
  protected readonly userLabel = userLabel;
  protected readonly pumpRuns = (v: number | string, floor?: number | null) => pumpRuns(Math.round(Number(v)), floor);
  private api = inject(ApiService);
  session = inject(Session);
  scenes = signal<Scene[]>([]);
  targets = signal<SceneTargets | null>(null);
  icons = signal<string[]>([]);
  locationSet = signal(false);
  loaded = signal(false);
  error = signal('');
  formError = signal('');
  saving = signal(false);
  form = signal<Form | null>(null);
  deleting = signal<number | null>(null);
  dayNames = weekdays();

  ngOnInit() { this.load(); }

  load() {
    this.api.scenes().subscribe({
      next: (o) => {
        this.scenes.set(o.scenes); this.targets.set(o.targets); this.icons.set(o.icons); this.locationSet.set(o.location_set);
        this.loaded.set(true); this.error.set('');
      },
      error: () => this.error.set(tl('scn.load_failed')),
    });
  }

  actions(s: Scene) { return actionsText(s, this.targets()); }

  when(ms: number) {
    const d = new Date(ms);
    return d.toDateString() === new Date().toDateString()
      ? tl('when.today_at', { t: tm.format(d) })
      : tl('when.day_short', { d: d.toLocaleDateString(locale(), { weekday: 'short' }), t: tm.format(d) });
  }
  clock(ms: number) { return tm.format(ms); }

  newTimer(): SceneTimer { return { time: '22:00', mode: 'fixed', offset: 0, days: [0, 1, 2, 3, 4, 5, 6], enabled: true }; }

  toggleDay(tmr: SceneTimer, d: number) {
    tmr.days = tmr.days.includes(d) ? tmr.days.filter((x) => x !== d) : [...tmr.days, d].sort();
  }

  private toForm(s?: Scene): Form {
    const tg = this.targets();
    const devices: Record<string, Choice> = {};
    for (const d of tg?.devices ?? []) devices[d.key] = 'keep';
    const f: Form = { id: s?.id, name: s?.name ?? '', icon: s?.icon ?? 'scene', devices, pumpSet: false,
      pump: tg?.pump ? Math.max(tg.pump.min, Math.min(tg.pump.max, 50)) : 50, feeding: false, wc: 'keep',
      timed: !!s?.duration_min, duration: s?.duration_min ?? 30, timers: (s?.timers ?? []).map((x) => ({ ...x, days: [...x.days] })) };
    for (const a of s?.actions ?? []) {
      if (a.type === 'device') f.devices[a.key] = a.on ? 'on' : 'off';
      else if (a.type === 'pump') { f.pumpSet = true; f.pump = a.percent; }
      else if (a.type === 'feeding') f.feeding = true;
      else if (a.type === 'waterchange') f.wc = a.start ? 'start' : 'end';
    }
    return f;
  }

  private toDraft(f: Form): SceneDraft {
    const actions: SceneAction[] = [];
    if (f.wc !== 'keep') actions.push({ type: 'waterchange', start: f.wc === 'start' });
    for (const d of this.targets()?.devices ?? []) {
      const c = f.devices[d.key];
      if (c === 'on' || c === 'off') actions.push({ type: 'device', key: d.key, on: c === 'on' });
    }
    if (f.pumpSet) actions.push({ type: 'pump', percent: Math.round(Number(f.pump)) });
    if (f.feeding) actions.push({ type: 'feeding', start: true });
    return {
      name: f.name.trim(), icon: f.icon, actions, duration_min: f.timed ? Math.round(Number(f.duration)) : null,
      timers: f.timers.map((x) => ({ ...x, offset: Math.round(Number(x.offset) || 0) })),
    };
  }

  create() { this.formError.set(''); this.deleting.set(null); this.form.set(this.toForm()); }
  edit(s: Scene) { this.formError.set(''); this.deleting.set(null); this.form.set(this.toForm(s)); }

  save() {
    const f = this.form();
    if (!f) return;
    const d = this.toDraft(f);
    if (!d.name) { this.formError.set(tl('schedules.bitte_einen_namen_eingeben')); return; }
    if (!d.actions.length) { this.formError.set(tl('scn.need_action')); return; }
    if (f.timed && !(d.duration_min! >= 1 && d.duration_min! <= 1440)) { this.formError.set(tl('scn.bad_duration')); return; }
    if (d.timers.some((x) => !x.days.length || (x.mode === 'fixed' && !x.time))) { this.formError.set(tl('scn.bad_timer')); return; }
    this.saving.set(true);
    (f.id === undefined ? this.api.createScene(d) : this.api.updateScene(f.id, d)).subscribe({
      next: () => { this.saving.set(false); this.form.set(null); this.load(); },
      error: (e) => { this.saving.set(false); this.formError.set(e.error?.detail?.[0]?.msg ?? e.error?.detail ?? tl('schedules.speichern_fehlgeschlagen')); },
    });
  }

  move(s: Scene, dir: number) {
    const ids = this.scenes().map((x) => x.id);
    const i = ids.indexOf(s.id), j = i + dir;
    if (j < 0 || j >= ids.length) return;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    this.api.orderScenes(ids).subscribe({ next: (r) => this.scenes.set(r.scenes), error: () => this.error.set(tl('schedules.aenderung_fehlgeschlagen')) });
  }

  remove(s: Scene) {
    this.deleting.set(null);
    this.api.deleteScene(s.id).subscribe({ next: () => this.load(), error: () => this.error.set(tl('schedules.loeschen_fehlgeschlagen')) });
  }
}
