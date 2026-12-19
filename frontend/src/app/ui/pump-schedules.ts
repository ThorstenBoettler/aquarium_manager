import { NgTemplateOutlet } from '@angular/common';
import { dtf, locale, t, tl } from '../core/i18n';
import { Component, DestroyRef, OnInit, computed, inject, signal, viewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ApiService, Controls, PumpProfile, PumpProfileDraft, PumpSchedules, fmt } from '../core/api';
import { gapText, prefillFromApp } from '../core/device-schedule';
import { PumpDeviceSchedule } from './pump-device-schedule';
import { ThemeService, Session } from '../core/session';
import { EChart, chartColors } from './echart';
import { EMPTY, tap } from 'rxjs';
import { poll } from '../core/poll';

const DAYS = ['Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So'];
const hhmm = (m: number) => `${String(Math.floor(m / 60) % 24).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;
const tm: { format(d: Date | number): string } = { format: (d) => dtf({ hour: '2-digit', minute: '2-digit' }).format(d) };
interface Draft extends PumpProfileDraft { id?: number }

/** Pumpenplan: Drehzahl in % zu Uhrzeiten, mit Tageskurve. */
@Component({
  selector: 'app-pump-schedules',
  imports: [FormsModule, EChart, NgTemplateOutlet, PumpDeviceSchedule],
  template: `
    @if (data(); as d) {
      @if (d.configured && d.pump) {
        <section class="card">
          <div class="head">
            <h2>{{ d.pump.name }}</h2>
            <span class="status">{{ d.pump.speed === null ? '–' : fmtN(d.pump.speed, 0) + ' %' }}</span>
          </div>

          @if (d.pump.interface === 'smartdrift') {
            <p class="lbl">{{ tr('pdev.source') }}</p>
            <div class="seg" role="group" [attr.aria-label]="tr('pdev.source')">
              <button type="button" [class.on]="src() === 'app'" [attr.aria-pressed]="src() === 'app'" [disabled]="!session.canEdit() || switching()" (click)="setSource('app')">{{ tr('pdev.src_app') }}<small>{{ tr('pdev.src_app_sub') }}</small></button>
              <button type="button" [class.on]="src() === 'pump'" [attr.aria-pressed]="src() === 'pump'" [disabled]="!session.canEdit() || switching()" (click)="setSource('pump')">{{ tr('pdev.src_pump') }}<small>{{ tr('pdev.src_pump_sub') }}</small></button>
            </div>
            <p class="muted small">{{ tr(src() === 'pump' ? 'pdev.src_pump_hint' : 'pdev.src_app_hint') }}</p>
            @if (confirmGaps(); as g) {
              <div class="confirm" role="alert">
                <p>{{ tr('pdev.confirm_gaps', { list: g }) }}</p>
                <div class="buttons">
                  <button type="button" class="btn" [disabled]="switching()" (click)="setSource('pump', true)">{{ tr('pdev.confirm_yes') }}</button>
                  <button type="button" class="btn ghost" (click)="confirmGaps.set(null)">{{ tr('control.abbrechen') }}</button>
                </div>
              </div>
            }
            @if (srcError()) { <p class="err" role="alert">{{ srcError() }}</p> }
          }

          @if (src() === 'pump') {
            <app-pump-device-schedule [data]="d" [active]="true" (changed)="onDevice($event)" />
            @if (d.profiles.length) {
              <p class="rest"><b>{{ tr('pdev.app_plans_rest') }}</b><br>@for (p of d.profiles; track p.id) { @if ($index) { · } {{ p.name }} ({{ daysText(p.days) }}) }</p>
            }
          } @else {
          <div class="chart-box" role="img" [attr.aria-label]="tr('pump_schedules.geplante_drehzahl_im_tagesverlauf')">
            @if (option(); as opt) { <app-echart [option]="opt" /> } @else { <p class="muted empty">{{ tr('pump_schedules.noch_kein_aktiver_pumpenplan') }}</p> }
          </div>

          <p class="muted info">
            @if (!d.status) { {{ tr('pump_schedules.kein_aktiver_pumpenplan_die') }} }
            @else {
              {{ tr('pump_schedules.plan_jetzt', {p0: (d.status.desired)}) }}
              @if (d.status.next_change) { {{ tr('pump_schedules.naechster_schritt', {p0: (d.status.next_percent), p1: (when(d.status.next_change))}) }} }
              @if (d.status.override) { <b>{{ tr('schedules.manuell_uebersteuert') }}</b> {{ tr('pump_schedules.bis_zum_naechsten_schritt') }} }
            }
          </p>

          <ul>
            @for (p of d.profiles; track p.id) {
              <li [class.off]="!p.enabled">
                @if (draft()?.id === p.id) {
                  <ng-container *ngTemplateOutlet="editor" />
                } @else {
                  <div class="line">
                    <div class="txt">
                      <strong>{{ p.name }}</strong>
                      <span class="muted">{{ daysText(p.days) }} · {{ stepsText(p) }}</span>
                    </div>
                    <button type="button" role="switch" class="switch" [attr.aria-checked]="p.enabled" [attr.aria-label]="p.name + ' aktiv'" [disabled]="!session.canEdit()" (click)="toggle(p)"><span class="knob"></span></button>
                  </div>
                  @if (session.canEdit()) {
                  <div class="actions">
                    <button type="button" class="link" (click)="edit(p)">{{ tr('schedules.bearbeiten') }}</button>
                    @if (deleting() === p.id) {
                      <button type="button" class="link danger" (click)="remove(p)">{{ tr('schedules.wirklich_loeschen') }}</button>
                      <button type="button" class="link" (click)="deleting.set(null)">{{ tr('control.abbrechen') }}</button>
                    } @else { <button type="button" class="link" (click)="deleting.set(p.id)">{{ tr('schedules.loeschen') }}</button> }
                  </div>
                  }
                }
              </li>
            }
          </ul>
          @if (error()) { <p class="err" role="alert">{{ error() }}</p> }
          @if (!session.canEdit()) {
          } @else if (!draft()) {
            <button type="button" class="btn add" (click)="create()">{{ tr('pump_schedules.pumpenplan_hinzufuegen') }}</button>
          } @else if (draft()?.id === undefined) {
            <ng-container *ngTemplateOutlet="editor" />
          }
          @if (d.pump.interface === 'smartdrift') {
            <details class="prep" [open]="prepOpen()" (toggle)="prepOpen.set($any($event.target).open)">
              <summary>{{ tr('pdev.prep_title') }}</summary>
              <app-pump-device-schedule [data]="d" [active]="false" (changed)="onDevice($event)" />
            </details>
          }
          }
        </section>
      }
    }

    <ng-template #editor>
      @if (draft(); as e) {
        <form class="editor" (ngSubmit)="save()">
          <label>{{ tr('schedules.name') }} <input name="pn" [(ngModel)]="e.name" maxlength="80" required /></label>
          <div class="days" role="group" [attr.aria-label]="tr('schedules.wochentage')">
            @for (n of dayNames; track n; let i = $index) { <button type="button" [class.on]="e.days.includes(i)" (click)="toggleDay(e, i)">{{ n }}</button> }
          </div>
          <div class="presets">
            <button type="button" class="link" (click)="e.days = [0,1,2,3,4,5,6]">{{ tr('schedules.taeglich') }}</button>
            <button type="button" class="link" (click)="e.days = [0,1,2,3,4]">{{ tr('schedules.mo_fr') }}</button>
            <button type="button" class="link" (click)="e.days = [5,6]">{{ tr('schedules.wochenende') }}</button>
          </div>
          <p class="muted tiny">{{ tr('pump_schedules.ab_jeder_uhrzeit_gilt') }}</p>
          @for (st of e.steps; track $index; let i = $index) {
            <div class="step">
              <label>{{ tr('schedules.uhrzeit') }} <input type="time" [name]="'t' + i" [(ngModel)]="st.time" required /></label>
              <label>{{ tr('pump_schedules.drehzahl') }} <input type="number" step="5" inputmode="numeric" [name]="'p' + i" [(ngModel)]="st.percent" required /></label>
              @if (e.steps.length > 1) { <button type="button" class="link danger rm" (click)="e.steps.splice(i, 1)" [attr.aria-label]="tr('pump_schedules.schritt_entfernen')">{{ tr('schedules.entfernen') }}</button> }
            </div>
          }
          @if (e.steps.length < 24) { <button type="button" class="link" (click)="e.steps.push({ time: '12:00', percent: 50 })">{{ tr('pump_schedules.schritt_hinzufuegen') }}</button> }
          @if (data()?.pump?.floor; as n) { <p class="muted tiny">{{ tr('pump.floor_plan_hint', { n }) }}</p> }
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
    h2 { font-size: 1.15rem; }
    .card { margin-bottom: 18px; max-width: 760px; }
    .head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
    .status { font-size: 0.85rem; padding: 3px 12px; border-radius: 999px; border: 1px solid var(--accent); color: var(--accent); }
    .chart-box { height: 190px; }
    .empty { display: grid; place-items: center; height: 100%; margin: 0; }
    .info { margin: 10px 0 8px; font-size: 0.92rem; }
    ul { list-style: none; margin: 0 0 12px; padding: 0; }
    li { padding: 12px 0; border-top: 1px solid var(--card-edge); }
    li.off .txt { opacity: 0.55; }
    .line { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
    .txt { display: grid; line-height: 1.3; min-width: 0; }
    .txt .muted { font-size: 0.9rem; }
    .actions { display: flex; gap: 16px; margin-top: 4px; }
    .link { background: none; border: 0; padding: 8px 0; color: var(--accent); min-height: 40px; }
    .link.danger { color: var(--alarm); }
    .switch { position: relative; width: 62px; height: 36px; border-radius: 999px; border: 1px solid var(--card-edge); background: rgba(127, 160, 170, 0.25); flex: none; padding: 0; transition: background .2s; }
    .knob { position: absolute; top: 3px; left: 3px; width: 28px; height: 28px; border-radius: 50%; background: #fff; transition: transform .2s; box-shadow: 0 1px 4px rgba(0, 0, 0, .35); }
    .switch[aria-checked='true'] { background: var(--accent); border-color: var(--accent); }
    .switch[aria-checked='true'] .knob { transform: translateX(26px); }
    .editor { display: grid; gap: 12px; padding: 4px 0; }
    label { display: grid; gap: 4px; font-size: 0.9rem; color: var(--muted); min-width: 0; }
    input, select { background: transparent; border: 1px solid var(--card-edge); border-radius: 12px; padding: 10px 12px; color: var(--text); }
    select option { background: var(--deep); color: var(--text); }
    .days { display: flex; gap: 6px; flex-wrap: wrap; }
    .days button { appearance: none; -webkit-appearance: none; box-sizing: border-box; flex: none; width: clamp(38px, 11.5vw, 46px); aspect-ratio: 1; padding: 0;
      display: inline-flex; align-items: center; justify-content: center; text-align: center; line-height: 1; border-radius: 50%;
      border: 1px solid var(--card-edge); background: transparent; color: var(--muted); }
    .days button.on { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); font-weight: 700; }
    .presets { display: flex; gap: 16px; }
    .step { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; align-items: start; }
    .step .rm { grid-column: 1 / -1; justify-self: start; }
    .tiny { font-size: 0.82rem; margin: 0; }
    .err { margin: 0; color: var(--alarm); }
    .buttons { display: flex; gap: 10px; }
    .btn.ghost { background: transparent; color: var(--text); border: 1px solid var(--card-edge); }
    .add { background: transparent; color: var(--accent); border: 1px solid var(--accent); }
    .lbl { font-size: 0.82rem; color: var(--muted); margin: 0 0 6px; }
    .seg { display: grid; grid-auto-flow: column; grid-auto-columns: 1fr; border: 1px solid var(--card-edge); border-radius: 12px; overflow: hidden; margin-bottom: 6px; }
    .seg button { background: transparent; border: 0; color: var(--muted); padding: 9px 6px; font: inherit; font-size: 0.9rem; line-height: 1.25; min-height: 44px; }
    .seg button + button { border-left: 1px solid var(--card-edge); }
    .seg button.on { background: var(--accent); color: var(--accent-ink); font-weight: 700; }
    .seg button:disabled:not(.on) { opacity: 0.7; }
    .seg small { display: block; font-size: 0.74rem; opacity: 0.85; font-weight: 400; }
    .small { font-size: 0.88rem; margin: 0 0 10px; }
    .confirm { border: 1px solid color-mix(in srgb, var(--alarm) 55%, transparent); background: color-mix(in srgb, var(--alarm) 9%, transparent);
      border-radius: 12px; padding: 10px 12px; margin-bottom: 10px; }
    .confirm p { margin: 0 0 8px; }
    .rest { margin: 14px 0 0; padding-top: 10px; border-top: 1px dashed var(--card-edge); opacity: 0.6; font-size: 0.86rem; }
    details.prep { margin-top: 14px; border-top: 1px solid var(--card-edge); padding-top: 6px; }
    details.prep summary { cursor: pointer; color: var(--accent); padding: 8px 0; }
  `,
})
export class PumpSchedulesCard implements OnInit {
  protected readonly tr = t;
  private api = inject(ApiService);
  session = inject(Session);
  private theme = inject(ThemeService);
  private destroyRef = inject(DestroyRef);
  data = signal<PumpSchedules | null>(null);
  draft = signal<Draft | null>(null);
  deleting = signal<number | null>(null);
  saving = signal(false);
  error = signal('');
  formError = signal('');
  dayNames = DAYS;
  fmtN = fmt;
  // Zeitplan von App oder Pumpe (2.31.0)
  src = computed(() => this.data()?.source ?? 'app');
  switching = signal(false);
  srcError = signal('');
  confirmGaps = signal<string | null>(null);
  prepOpen = signal(false);
  private devPrep = viewChild(PumpDeviceSchedule);

  ngOnInit() {
    // Während ein Plan bearbeitet wird, nicht neu laden
    poll(this.destroyRef, 60_000, () => this.draft() ? EMPTY : this.fetch());
  }

  load() { this.fetch().subscribe({ error: () => undefined }); }

  private fetch() {
    return this.api.pumpSchedules().pipe(tap({ next: (d) => this.data.set(d), error: () => this.error.set(tl('pump_schedules.der_pumpenplan_konnte_nicht')) }));
  }

  /** Umschalten zwischen App-Pumpenplan und Zeitplan der SmartDrift */
  setSource(src: 'app' | 'pump', force = false) {
    const d = this.data();
    if (!d || src === this.src()) return;
    this.srcError.set('');
    const dev = d.device;
    if (src === 'pump' && dev?.readable && dev.empty) {
      // In der Pumpe steht nichts: erst einen Plan anlegen (vorbelegt mit dem App-Plan), danach wird umgeschaltet
      this.prepOpen.set(true);
      this.srcError.set(tl('pdev.empty_first'));
      const open = (c: Controls | null) =>
        this.devPrep()?.open(prefillFromApp(d.profiles, c?.pump?.device?.mode, c?.pump?.device?.frequency, d.pump?.floor ?? 30), true);
      this.api.controls().subscribe({ next: (c) => open(c), error: () => open(null) });
      return;
    }
    if (src === 'pump' && !force && dev?.gaps?.length) { this.confirmGaps.set(gapText(dev.gaps)); return; }
    this.switching.set(true);
    this.api.pumpScheduleSource(src, force).subscribe({
      next: (r) => { this.switching.set(false); this.confirmGaps.set(null); this.data.set(r); },
      error: (e) => { this.switching.set(false); this.confirmGaps.set(null); this.srcError.set(typeof e.error?.detail === 'string' ? e.error.detail : tl('pdev.switch_failed')); },
    });
  }

  onDevice(e: { data: PumpSchedules | null; activate: boolean }) {
    if (e.data) this.data.set(e.data); else this.load();
    if (e.activate) { this.srcError.set(''); this.setSource('pump'); }
  }

  create() {
    this.formError.set('');
    this.draft.set({ name: tl('pump_schedules.neuer_pumpenplan'), enabled: true, days: [0, 1, 2, 3, 4, 5, 6], steps: [{ time: '08:00', percent: 60 }, { time: '20:00', percent: 30 }] });
  }

  edit(p: PumpProfile) { this.formError.set(''); this.draft.set({ ...p, days: [...p.days], steps: p.steps.map((s) => ({ ...s })) }); }
  toggleDay(d: Draft, i: number) { d.days = d.days.includes(i) ? d.days.filter((x) => x !== i) : [...d.days, i]; }

  save() {
    const d = this.draft();
    if (!d) return;
    if (!d.name.trim()) { this.formError.set(tl('schedules.bitte_einen_namen_eingeben')); return; }
    if (!d.days.length) { this.formError.set(tl('schedules.bitte_mindestens_einen_wochentag')); return; }
    const steps = d.steps.map((s) => ({ time: s.time, percent: Math.round(Number(s.percent)) }));
    if (steps.some((s) => !s.time || !Number.isFinite(s.percent) || s.percent < 0 || s.percent > 100)) { this.formError.set(tl('pump_schedules.jeder_schritt_braucht_eine')); return; }
    if (new Set(steps.map((s) => s.time)).size !== steps.length) { this.formError.set(tl('pump_schedules.jede_uhrzeit_darf_nur')); return; }
    const floor = this.data()?.pump?.floor;
    if (floor && steps.some((s) => s.percent > 0 && s.percent < floor)) { this.formError.set(tl('pump.floor_plan_error', { n: floor })); return; }
    const { id, ...body } = { ...d, steps };
    this.saving.set(true);
    (id === undefined ? this.api.createPumpProfile(body) : this.api.updatePumpProfile(id, body)).subscribe({
      next: () => { this.saving.set(false); this.draft.set(null); this.error.set(''); this.load(); },
      error: (e) => { this.saving.set(false); this.formError.set(e.error?.detail?.[0]?.msg ?? e.error?.detail ?? tl('schedules.speichern_fehlgeschlagen')); },
    });
  }

  toggle(p: PumpProfile) {
    const { id, ...body } = p;
    this.api.updatePumpProfile(id, { ...body, enabled: !p.enabled }).subscribe({
      next: () => { this.error.set(''); this.load(); },
      error: (e) => this.error.set(e.error?.detail?.[0]?.msg ?? e.error?.detail ?? tl('schedules.aenderung_fehlgeschlagen')),
    });
  }

  remove(p: PumpProfile) {
    this.deleting.set(null);
    this.api.deletePumpProfile(p.id).subscribe({ next: () => this.load(), error: () => this.error.set(tl('schedules.loeschen_fehlgeschlagen')) });
  }

  daysText(days: number[]) {
    const d = [...days].sort();
    if (d.length === 7) return tl('schedules.taeglich');
    if (d.join() === '0,1,2,3,4') return 'Mo–Fr';
    if (d.join() === '5,6') return 'Wochenende';
    return d.map((i) => DAYS[i]).join(', ');
  }
  stepsText(p: PumpProfile) { return p.steps.map((s) => `${s.time} ${s.percent} %`).join(' · '); }
  when(ms: number) {
    const t = new Date(ms);
    return t.toDateString() === new Date().toDateString() ? tl('when.today_at', { t: tm.format(t) }) : tl('when.day_at_long', { d: t.toLocaleDateString(locale(), { weekday: 'long' }), t: tm.format(t) });
  }

  /** Treppenkurve des Tages mit Markierung für "jetzt" und der tatsächlichen Drehzahl. */
  option = computed(() => {
    const d = this.data();
    this.theme.mode();
    const st = d?.status;
    if (!d || !st || !st.curve.length) return null;
    const c = chartColors();
    const accent = getComputedStyle(document.documentElement).getPropertyValue('--accent').trim();
    const warn = getComputedStyle(document.documentElement).getPropertyValue('--warn').trim();
    return {
      animationDuration: 400,
      grid: { left: 40, right: 12, top: 14, bottom: 26 },
      tooltip: { trigger: 'axis', backgroundColor: c.deep, borderColor: c.edge, textStyle: { color: c.text },
        formatter: (ps: any[]) => `${tl('chart.oclock', { t: hhmm(ps[0].value[0]) })}<br/><b>${ps[0].value[1]} %</b>` },
      xAxis: { type: 'value', min: 0, max: 1440, interval: 240, axisTick: { show: false }, axisLine: { lineStyle: { color: c.edge } },
        axisLabel: { color: c.muted, formatter: (v: number) => (v === 1440 ? '24' : String(v / 60)) }, splitLine: { show: false } },
      yAxis: { type: 'value', min: 0, max: 100, interval: 25, axisLabel: { color: c.muted, formatter: (v: number) => `${v} %` },
        splitLine: { lineStyle: { color: c.edge, type: 'dashed' } } },
      series: [
        { type: 'line', step: 'end', data: st.curve, showSymbol: false, lineStyle: { width: 2.5, color: accent },
          areaStyle: { color: accent, opacity: 0.12 },
          markLine: { silent: true, symbol: 'none', lineStyle: { type: 'dashed', color: c.muted }, label: { formatter: 'jetzt', color: c.muted, position: 'insideEndTop' }, data: [{ xAxis: st.now_min }] } },
        ...(d.pump?.speed != null ? [{ type: 'scatter', name: 'aktuell', symbolSize: 11, itemStyle: { color: warn }, data: [[st.now_min, Math.round(d.pump.speed)]], z: 5,
          tooltip: { formatter: () => `${tl('chart.now')}: <b>${Math.round(d.pump!.speed!)} %</b>` } }] : []),
      ],
    };
  });
}
