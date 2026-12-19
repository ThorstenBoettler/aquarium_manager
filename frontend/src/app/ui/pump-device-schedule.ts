import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { t, tl } from '../core/i18n';
import { ApiService, DeviceMode, DeviceStep, PumpSchedules } from '../core/api';
import { Session } from '../core/session';
import {
  DEVICE_MODES, FEED_MAX, MAX_STEPS, cleanSteps, currentStep, deviceModeName, entryText, gapText, hhmm, modeColor, newStep,
  stepDetail, toMin,
} from '../core/device-schedule';

const LEGEND: readonly (DeviceMode | 'gap')[] = ['classic', 'sine', 'random', 'constant', 'feed'];

/** Eigener Zeitplan der SmartDrift (2.31.0): Tageskurve, Schritte, Übersteuerung und Editor. */
@Component({
  selector: 'app-pump-device-schedule',
  imports: [FormsModule, NgTemplateOutlet],
  template: `
    @if (dev(); as d) {
      @if (!d.readable) {
        <p class="note alarm" role="alert">{{ tr(d.connected ? 'pdev.unreadable' : 'pdev.offline') }}</p>
      } @else {
        @if (!d.connected) { <p class="note alarm" role="alert">{{ tr('pdev.offline_last') }}</p> }
        @if (active()) {
          @if (d.override) {
            <div class="note">
              <span>{{ tr('pdev.override_until', { t: timeOf(d.override_until) }) }}</span>
              @if (session.canEdit()) { <button type="button" class="btn ghost small" [disabled]="busy()" (click)="resume()">{{ tr('pdev.resume') }}</button> }
            </div>
          } @else if (!d.timer && d.connected && !d.empty) {
            <div class="note alarm" role="alert">
              <span>{{ tr('pdev.timer_off') }}</span>
              @if (session.canEdit()) { <button type="button" class="btn ghost small" [disabled]="busy()" (click)="resume()">{{ tr('pdev.switch_on') }}</button> }
            </div>
          }
        } @else {
          <p class="muted small">{{ tr('pdev.prep_hint') }}</p>
        }
        @if (d.empty) {
          <p class="note alarm" role="alert">{{ tr('pdev.empty') }}</p>
          @if (data().copy && session.canEdit()) { <button type="button" class="btn ghost" [disabled]="busy()" (click)="restore()">{{ tr('pdev.restore') }}</button> }
        } @else {
          <div class="legend">
            @for (m of legend; track m) { <span><i [style.background]="color(m)"></i>{{ modeName(m) }}</span> }
          </div>
          <div class="curve" role="img" [attr.aria-label]="tr('pdev.curve_aria')">
            <div class="yl"><span>100</span><span>50</span><span>0</span></div>
            <div class="plot">
              <svg viewBox="0 0 1440 100" preserveAspectRatio="none" aria-hidden="true">
                <line x1="0" x2="1440" y1="0.5" y2="0.5" class="grid" />
                <line x1="0" x2="1440" y1="50" y2="50" class="grid" />
                @for (s of d.curve ?? []; track s[0]) {
                  @if (s[2] === 'feed' || s[2] === 'off' || s[2] === 'gap') {
                    <rect [attr.x]="s[0]" y="0" [attr.width]="max(4, s[1] - s[0])" height="100" [style.fill]="color(s[2])" [attr.opacity]="s[2] === 'off' ? 0.12 : 0.3"><title>{{ seg(s) }}</title></rect>
                  } @else {
                    <rect [attr.x]="s[0]" [attr.y]="100 - s[3]" [attr.width]="s[1] - s[0]" [attr.height]="s[3]" [style.fill]="color(s[2])" opacity="0.28"><title>{{ seg(s) }}</title></rect>
                    <line [attr.x1]="s[0]" [attr.x2]="s[1]" [attr.y1]="100 - s[3]" [attr.y2]="100 - s[3]" [style.stroke]="color(s[2])" stroke-width="2.5" vector-effect="non-scaling-stroke" />
                  }
                }
                @if (active()) { <line [attr.x1]="d.now_min" [attr.x2]="d.now_min" y1="0" y2="100" class="now" vector-effect="non-scaling-stroke" /> }
              </svg>
              @for (s of d.curve ?? []; track s[0]) {
                @if (s[1] - s[0] >= 150 && s[3] > 0) {
                  <span class="lab" [style.left.%]="(s[0] + s[1]) / 28.8" [style.bottom.%]="s[3]">{{ modeName(s[2]) }} {{ s[3] }}</span>
                } @else if (s[2] === 'feed') {
                  <span class="lab top" [style.left.%]="(s[0] + s[1]) / 28.8">{{ tr('pdev.feed_short') }}</span>
                }
              }
            </div>
            <div class="xl">@for (h of hours; track h) { <span [style.left.%]="h / 24 * 100">{{ h }}</span> }</div>
          </div>
          @if (active()) {
            <p class="info">
              {{ tr('pdev.now', { e: entryText(d.now) }) }}
              @if (d.next) { · {{ tr('pdev.next', { t: timeOf(d.next.at), e: entryText(d.next) }) }} }
            </p>
          }
          @if (d.gaps?.length) { <p class="note alarm" role="alert">{{ tr('pdev.gaps', { list: gapText(d.gaps) }) }}</p> }
          @if (editing()) {
            <ng-container [ngTemplateOutlet]="editorTpl" />
          } @else {
            <ul class="steps">
              @for (s of d.steps ?? []; track s.time; let i = $index) {
                <li [class.now]="active() && i === cur()" [class.gap]="s.gap">
                  <span class="t">{{ s.time }}</span>
                  <span class="chip" [style.background]="color(s.gap ? 'gap' : s.mode)">{{ modeName(s.gap ? 'gap' : s.mode) }}</span>
                  <span>{{ detail(s, i) }}</span>
                </li>
              }
            </ul>
            <div class="row">
              <button type="button" class="link" (click)="raw.set(!raw())" [attr.aria-expanded]="raw()">{{ tr('pdev.in_pump', { n: d.count ?? 0 }) }} {{ raw() ? '▾' : '▸' }}</button>
              @if (session.canEdit() && d.connected) { <button type="button" class="btn" (click)="open()">{{ tr('schedules.bearbeiten') }}</button> }
            </div>
            @if (raw()) {
              <table class="raw">
                <tbody>
                  @for (e of d.slots ?? []; track $index) { <tr><td>{{ e.start }}–{{ e.end }}</td><td>{{ entryText(e) }}</td></tr> }
                </tbody>
              </table>
            }
          }
        }
        @if (d.empty && editing()) { <ng-container [ngTemplateOutlet]="editorTpl" /> }
        @if (d.empty && !editing() && session.canEdit() && d.connected) {
          <button type="button" class="btn add" (click)="open()">{{ tr('pdev.create') }}</button>
        }
      }
      @if (error()) { <p class="err" role="alert">{{ error() }}</p> }
    }

    <ng-template #editorTpl>
      @if (draft(); as e) {
        <form class="editor" (ngSubmit)="save()">
          <p class="muted small">{{ tr('pdev.editor_hint') }}</p>
          @for (st of e; track $index; let i = $index) {
            <div class="stp" [class.feed]="st.mode === 'feed'" [class.off]="st.mode === 'off'">
              <label>{{ tr('schedules.uhrzeit') }}<input type="time" [name]="'t' + i" [(ngModel)]="st.time" (ngModelChange)="recheck()" required /></label>
              <label>{{ tr('pump.mode') }}
                <select [name]="'m' + i" [(ngModel)]="st.mode" (ngModelChange)="recheck()">
                  @for (m of modes; track m) { <option [value]="m">{{ modeName(m) }}</option> }
                </select>
              </label>
              @if (st.mode === 'feed') {
                <label class="wide">{{ tr('pdev.feed_minutes') }}<input type="number" min="1" [max]="feedMax" step="1" inputmode="numeric" [name]="'d' + i" [(ngModel)]="st.minutes" (ngModelChange)="recheck()" required /></label>
              } @else if (st.mode !== 'off') {
                <label>{{ tr('pump.flow') }}<input type="number" min="30" max="100" step="5" inputmode="numeric" [name]="'f' + i" [(ngModel)]="st.flow" (ngModelChange)="recheck()" required /></label>
                <label>{{ tr('pump.frequency') }}<input type="number" min="5" max="100" step="5" inputmode="numeric" [name]="'q' + i" [(ngModel)]="st.frequency" (ngModelChange)="recheck()" [disabled]="st.mode === 'constant'" /></label>
              }
              @if (e.length > 1) { <button type="button" class="link danger rm" (click)="removeStep(i)" [attr.aria-label]="tr('pump_schedules.schritt_entfernen')">{{ tr('schedules.entfernen') }}</button> }
            </div>
          }
          @if (e.length < maxSteps) { <button type="button" class="link" (click)="addStep()">{{ tr('pump_schedules.schritt_hinzufuegen') }}</button> }
          <p class="muted tiny">{{ tr('pdev.limits') }}</p>
          <p class="box">{{ tr('pdev.replaces') }}</p>
          @if (check(); as c) {
            @if (c.error) { <p class="err" role="alert">{{ c.error }}</p> }
            @else { <p class="ok">{{ tr('pdev.check_ok', { n: c.count, max: c.max }) }}</p> }
          }
          <div class="buttons">
            <button class="btn" type="submit" [disabled]="busy() || !!check()?.error">{{ tr('pdev.write') }}</button>
            <button class="btn ghost" type="button" (click)="cancel()">{{ tr('control.abbrechen') }}</button>
          </div>
        </form>
      }
    </ng-template>
  `,
  styles: `
    .note { display: flex; gap: 10px; align-items: center; justify-content: space-between; flex-wrap: wrap; margin: 0 0 10px;
      padding: 8px 10px; border-radius: 10px; border: 1px solid color-mix(in srgb, var(--water) 45%, transparent);
      background: color-mix(in srgb, var(--water) 10%, transparent); font-size: 0.9rem; }
    .note.alarm { border-color: color-mix(in srgb, var(--alarm) 55%, transparent); background: color-mix(in srgb, var(--alarm) 10%, transparent); }
    .small { font-size: 0.88rem; margin: 0 0 8px; }
    .tiny { font-size: 0.82rem; margin: 0; }
    .legend { display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: 0.78rem; color: var(--muted); margin: 4px 0 6px; }
    .legend i { display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 4px; vertical-align: -1px; }
    .curve { display: grid; grid-template-columns: 30px 1fr; grid-template-rows: 150px 18px; }
    .yl { display: flex; flex-direction: column; justify-content: space-between; font-size: 0.7rem; color: var(--muted); text-align: right; padding-right: 6px; }
    .plot { position: relative; border-left: 1px solid var(--card-edge); border-bottom: 1px solid var(--card-edge); }
    svg { position: absolute; inset: 0; width: 100%; height: 100%; display: block; }
    .grid { stroke: var(--card-edge); stroke-dasharray: 4 4; vector-effect: non-scaling-stroke; }
    .now { stroke: var(--text); stroke-dasharray: 3 3; opacity: 0.8; }
    .lab { position: absolute; transform: translate(-50%, -2px); font-size: 0.72rem; white-space: nowrap; pointer-events: none; }
    .lab.top { top: 2px; color: var(--muted); }
    .xl { grid-column: 2; position: relative; font-size: 0.7rem; color: var(--muted); }
    .xl span { position: absolute; transform: translateX(-50%); top: 2px; }
    .xl span:last-child { transform: translateX(-100%); }
    .xl span:first-child { transform: none; }
    .info { margin: 10px 0 8px; font-size: 0.92rem; }
    ul.steps { list-style: none; margin: 0; padding: 0; }
    .steps li { display: grid; grid-template-columns: 48px auto 1fr; gap: 8px; align-items: center; padding: 8px 4px; border-top: 1px solid var(--card-edge); font-size: 0.9rem; }
    .steps li.now { background: color-mix(in srgb, var(--water) 9%, transparent); border-radius: 8px; }
    .steps li.gap { color: var(--alarm); }
    .t { font-variant-numeric: tabular-nums; font-weight: 700; }
    .chip { display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 0.76rem; font-weight: 700; color: #04141c; }
    .row { display: flex; justify-content: space-between; align-items: center; gap: 10px; margin-top: 10px; flex-wrap: wrap; }
    .link { background: none; border: 0; padding: 8px 0; color: var(--accent); min-height: 40px; }
    .link.danger { color: var(--alarm); }
    .btn.ghost { background: transparent; color: var(--accent); border: 1px solid var(--accent); }
    .btn.small { padding: 6px 12px; min-height: 0; font-size: 0.88rem; }
    .add { background: transparent; color: var(--accent); border: 1px solid var(--accent); }
    table.raw { width: 100%; border-collapse: collapse; font-size: 0.85rem; margin-top: 4px; }
    .raw td { padding: 4px 6px; border-top: 1px solid var(--card-edge); }
    .raw td:first-child { font-variant-numeric: tabular-nums; white-space: nowrap; width: 1%; }
    .editor { display: grid; gap: 10px; padding: 4px 0; }
    .stp { display: grid; grid-template-columns: 96px minmax(0, 1.3fr) minmax(0, 1fr) minmax(0, 1fr); gap: 8px; align-items: end; }
    .stp.feed .wide { grid-column: span 2; }
    .stp .rm { grid-column: 1 / -1; justify-self: start; min-height: 0; padding: 0; }
    label { display: grid; gap: 3px; font-size: 0.78rem; color: var(--muted); min-width: 0; }
    input, select { min-width: 0; width: 100%; box-sizing: border-box; background: transparent; border: 1px solid var(--card-edge);
      border-radius: 12px; padding: 10px 12px; color: var(--text); }
    select option { background: var(--deep); color: var(--text); }
    input:disabled { opacity: 0.35; }
    .box { border: 1px solid color-mix(in srgb, var(--warn) 50%, transparent); background: color-mix(in srgb, var(--warn) 9%, transparent);
      border-radius: 10px; padding: 8px 10px; font-size: 0.85rem; margin: 0; }
    .ok { color: var(--accent); font-size: 0.88rem; margin: 0; }
    .err { margin: 6px 0 0; color: var(--alarm); }
    .buttons { display: flex; gap: 10px; flex-wrap: wrap; }
    @media (max-width: 480px) {
      .stp { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .stp.feed .wide { grid-column: 1 / -1; }
    }
  `,
})
export class PumpDeviceSchedule {
  protected readonly tr = t;
  private api = inject(ApiService);
  session = inject(Session);
  data = input.required<PumpSchedules>();
  /** Zeitplan der Pumpe ist gewählt (sonst: zum Vorbereiten im Betrieb „App“) */
  active = input(false);
  /** neuer Stand nach Schreiben, Wiederherstellen oder „Zurück zum Zeitplan“; activate = danach auf „Pumpe“ umschalten */
  changed = output<{ data: PumpSchedules | null; activate: boolean }>();

  dev = computed(() => this.data().device ?? null);
  cur = computed(() => currentStep(this.dev()?.steps ?? [], this.dev()?.now_min ?? 0));
  draft = signal<DeviceStep[] | null>(null);
  editing = computed(() => this.draft() !== null);
  check = signal<{ count: number; max: number; error?: string } | null>(null);
  busy = signal(false);
  error = signal('');
  raw = signal(false);
  private activateAfter = false;
  private timer: ReturnType<typeof setTimeout> | undefined;

  readonly legend = LEGEND;
  readonly modes = DEVICE_MODES;
  readonly hours = [0, 6, 12, 18, 24];
  readonly feedMax = FEED_MAX;
  readonly maxSteps = MAX_STEPS;
  readonly color = modeColor;
  readonly modeName = deviceModeName;
  readonly entryText = entryText;
  readonly gapText = gapText;
  readonly max = Math.max;

  detail(s: DeviceStep, i: number) {
    const steps = this.dev()?.steps ?? [];
    const last = i === steps.length - 1 && steps.length > 1 && steps[0].time !== '00:00';
    return stepDetail(s, last ? steps[0].time : null);
  }

  seg(s: [number, number, string, number]) {
    const e = { start: hhmm(s[0]), end: hhmm(s[1]), mode: s[2] as DeviceMode, flow: s[3], minutes: s[1] - s[0] };
    const st = this.dev()?.steps?.find((x) => toMin(x.time) <= s[0] && x.mode === s[2]);
    return `${e.start}–${s[1] === 1440 ? '24:00' : e.end} ${entryText(st && st.mode !== 'feed' ? st : e)}`;
  }

  timeOf(ms: number | null | undefined): string {
    if (!ms) return '–';
    const d = new Date(ms);
    const time = d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
    return d.toDateString() === new Date().toDateString() ? time : tl('pdev.tomorrow', { t: time });
  }

  /** Editor öffnen: mit den Schritten aus der Pumpe bzw. einer Vorbelegung; activate = nach dem Schreiben umschalten */
  open(prefill?: DeviceStep[], activate = false) {
    const steps = prefill ?? this.dev()?.steps ?? [];
    this.draft.set((steps.length ? steps : [newStep('08:00')]).map((s) => ({ minutes: 10, frequency: 100, wave_form: 'pulse', flow: 50, ...s, gap: undefined })));
    this.activateAfter = activate;
    this.error.set('');
    this.recheck();
  }

  cancel() { this.draft.set(null); this.check.set(null); this.activateAfter = false; }

  addStep() {
    const e = this.draft();
    if (!e) return;
    const last = e[e.length - 1];
    const t = last ? hhmm(Math.min(1439, toMin(last.time || '12:00') + 60)) : '12:00';
    this.draft.set([...e, newStep(t, last)]);
    this.recheck();
  }

  removeStep(i: number) {
    const e = this.draft();
    if (!e) return;
    this.draft.set(e.filter((_, k) => k !== i));
    this.recheck();
  }

  /** Schritte vom Server prüfen lassen (kurz nach der letzten Eingabe): wie viele Einträge, Fehler */
  recheck() {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => {
      const e = this.draft();
      if (!e) return;
      this.api.checkDeviceSchedule(cleanSteps(e)).subscribe({
        next: (c) => this.check.set({ count: c.count, max: c.max }),
        error: (err) => this.check.set({ count: 0, max: 48, error: this.msg(err, 'pdev.check_failed') }),
      });
    }, 350);
  }

  save() {
    const e = this.draft();
    if (!e) return;
    this.busy.set(true);
    this.api.writeDeviceSchedule(cleanSteps(e)).subscribe({
      next: (d) => {
        this.busy.set(false);
        this.draft.set(null);
        this.check.set(null);
        this.changed.emit({ data: d, activate: this.activateAfter });
        this.activateAfter = false;
      },
      error: (err) => { this.busy.set(false); this.check.set({ count: 0, max: 48, error: this.msg(err, 'pdev.write_failed') }); },
    });
  }

  resume() {
    this.busy.set(true);
    this.api.resumeDeviceSchedule().subscribe({
      next: () => { this.busy.set(false); this.error.set(''); this.changed.emit({ data: null, activate: false }); },
      error: (err) => { this.busy.set(false); this.error.set(this.msg(err, 'pdev.resume_failed')); },
    });
  }

  restore() {
    this.busy.set(true);
    this.api.restoreDeviceSchedule().subscribe({
      next: (d) => { this.busy.set(false); this.error.set(''); this.changed.emit({ data: d, activate: false }); },
      error: (err) => { this.busy.set(false); this.error.set(this.msg(err, 'pdev.write_failed')); },
    });
  }

  private msg(err: any, fallback: string): string {
    const d = err?.error?.detail;
    return typeof d === 'string' ? d : (d?.[0]?.msg ?? tl(fallback));
  }
}
