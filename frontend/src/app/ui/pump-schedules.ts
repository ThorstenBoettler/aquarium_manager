import { NgTemplateOutlet } from '@angular/common';
import { Component, DestroyRef, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ApiService, PumpProfile, PumpProfileDraft, PumpSchedules, fmt } from '../core/api';
import { ThemeService } from '../core/session';
import { EChart, chartColors } from './echart';

const DAYS = ['Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So'];
const hhmm = (m: number) => `${String(Math.floor(m / 60) % 24).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;
const tm = new Intl.DateTimeFormat('de-DE', { hour: '2-digit', minute: '2-digit' });
interface Draft extends PumpProfileDraft { id?: number }

/** Pumpenplan: Drehzahl in % zu Uhrzeiten, mit Tageskurve. */
@Component({
  selector: 'app-pump-schedules',
  imports: [FormsModule, EChart, NgTemplateOutlet],
  template: `
    @if (data(); as d) {
      @if (d.configured && d.pump) {
        <section class="card">
          <div class="head">
            <h2>{{ d.pump.name }}</h2>
            <span class="status">{{ d.pump.speed === null ? '–' : fmtN(d.pump.speed, 0) + ' %' }}</span>
          </div>

          <div class="chart-box" role="img" aria-label="Geplante Drehzahl im Tagesverlauf">
            @if (option(); as opt) { <app-echart [option]="opt" /> } @else { <p class="muted empty">Noch kein aktiver Pumpenplan.</p> }
          </div>

          <p class="muted info">
            @if (!d.status) { Kein aktiver Pumpenplan. Die Drehzahl wird nur von Hand eingestellt (Seite „Steuerung“). }
            @else {
              Plan jetzt: {{ d.status.desired }} %.
              @if (d.status.next_change) { Nächster Schritt: {{ d.status.next_percent }} % {{ when(d.status.next_change) }}. }
              @if (d.status.override) { <b>Manuell übersteuert</b> bis zum nächsten Schritt. }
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
                    <button type="button" role="switch" class="switch" [attr.aria-checked]="p.enabled" [attr.aria-label]="p.name + ' aktiv'" (click)="toggle(p)"><span class="knob"></span></button>
                  </div>
                  <div class="actions">
                    <button type="button" class="link" (click)="edit(p)">Bearbeiten</button>
                    @if (deleting() === p.id) {
                      <button type="button" class="link danger" (click)="remove(p)">Wirklich löschen</button>
                      <button type="button" class="link" (click)="deleting.set(null)">Abbrechen</button>
                    } @else { <button type="button" class="link" (click)="deleting.set(p.id)">Löschen</button> }
                  </div>
                }
              </li>
            }
          </ul>
          @if (error()) { <p class="err" role="alert">{{ error() }}</p> }
          @if (!draft()) {
            <button type="button" class="btn add" (click)="create()">Pumpenplan hinzufügen</button>
          } @else if (draft()?.id === undefined) {
            <ng-container *ngTemplateOutlet="editor" />
          }
        </section>
      }
    }

    <ng-template #editor>
      @if (draft(); as e) {
        <form class="editor" (ngSubmit)="save()">
          <label>Name <input name="pn" [(ngModel)]="e.name" maxlength="80" required /></label>
          <div class="days" role="group" aria-label="Wochentage">
            @for (n of dayNames; track n; let i = $index) { <button type="button" [class.on]="e.days.includes(i)" (click)="toggleDay(e, i)">{{ n }}</button> }
          </div>
          <div class="presets">
            <button type="button" class="link" (click)="e.days = [0,1,2,3,4,5,6]">Täglich</button>
            <button type="button" class="link" (click)="e.days = [0,1,2,3,4]">Mo–Fr</button>
            <button type="button" class="link" (click)="e.days = [5,6]">Wochenende</button>
          </div>
          <p class="muted tiny">Ab jeder Uhrzeit gilt der Prozentwert, bis der nächste Schritt kommt (auch über Mitternacht und an Tagen ohne Plan).</p>
          @for (st of e.steps; track $index; let i = $index) {
            <div class="step">
              <label>Uhrzeit <input type="time" [name]="'t' + i" [(ngModel)]="st.time" required /></label>
              <label>Drehzahl (%) <input type="number" step="5" inputmode="numeric" [name]="'p' + i" [(ngModel)]="st.percent" required /></label>
              @if (e.steps.length > 1) { <button type="button" class="link danger rm" (click)="e.steps.splice(i, 1)" aria-label="Schritt entfernen">Entfernen</button> }
            </div>
          }
          @if (e.steps.length < 24) { <button type="button" class="link" (click)="e.steps.push({ time: '12:00', percent: 50 })">+ Schritt hinzufügen</button> }
          @if (formError()) { <p class="err" role="alert">{{ formError() }}</p> }
          <div class="buttons">
            <button class="btn" type="submit" [disabled]="saving()">Speichern</button>
            <button class="btn ghost" type="button" (click)="draft.set(null)">Abbrechen</button>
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
  `,
})
export class PumpSchedulesCard implements OnInit {
  private api = inject(ApiService);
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

  ngOnInit() {
    this.load();
    const t = setInterval(() => { if (!this.draft()) this.load(); }, 60_000);
    this.destroyRef.onDestroy(() => clearInterval(t));
  }

  load() {
    this.api.pumpSchedules().subscribe({ next: (d) => this.data.set(d), error: () => this.error.set('Der Pumpenplan konnte nicht geladen werden.') });
  }

  create() {
    this.formError.set('');
    this.draft.set({ name: 'Neuer Pumpenplan', enabled: true, days: [0, 1, 2, 3, 4, 5, 6], steps: [{ time: '08:00', percent: 60 }, { time: '20:00', percent: 30 }] });
  }

  edit(p: PumpProfile) { this.formError.set(''); this.draft.set({ ...p, days: [...p.days], steps: p.steps.map((s) => ({ ...s })) }); }
  toggleDay(d: Draft, i: number) { d.days = d.days.includes(i) ? d.days.filter((x) => x !== i) : [...d.days, i]; }

  save() {
    const d = this.draft();
    if (!d) return;
    if (!d.name.trim()) { this.formError.set('Bitte einen Namen eingeben.'); return; }
    if (!d.days.length) { this.formError.set('Bitte mindestens einen Wochentag wählen.'); return; }
    const steps = d.steps.map((s) => ({ time: s.time, percent: Math.round(Number(s.percent)) }));
    if (steps.some((s) => !s.time || !Number.isFinite(s.percent) || s.percent < 0 || s.percent > 100)) { this.formError.set('Jeder Schritt braucht eine Uhrzeit und eine Drehzahl von 0 bis 100 %.'); return; }
    if (new Set(steps.map((s) => s.time)).size !== steps.length) { this.formError.set('Jede Uhrzeit darf nur einmal vorkommen.'); return; }
    const { id, ...body } = { ...d, steps };
    this.saving.set(true);
    (id === undefined ? this.api.createPumpProfile(body) : this.api.updatePumpProfile(id, body)).subscribe({
      next: () => { this.saving.set(false); this.draft.set(null); this.error.set(''); this.load(); },
      error: (e) => { this.saving.set(false); this.formError.set(e.error?.detail?.[0]?.msg ?? e.error?.detail ?? 'Speichern fehlgeschlagen.'); },
    });
  }

  toggle(p: PumpProfile) {
    const { id, ...body } = p;
    this.api.updatePumpProfile(id, { ...body, enabled: !p.enabled }).subscribe({
      next: () => { this.error.set(''); this.load(); },
      error: (e) => this.error.set(e.error?.detail?.[0]?.msg ?? e.error?.detail ?? 'Änderung fehlgeschlagen.'),
    });
  }

  remove(p: PumpProfile) {
    this.deleting.set(null);
    this.api.deletePumpProfile(p.id).subscribe({ next: () => this.load(), error: () => this.error.set('Löschen fehlgeschlagen.') });
  }

  daysText(days: number[]) {
    const d = [...days].sort();
    if (d.length === 7) return 'Täglich';
    if (d.join() === '0,1,2,3,4') return 'Mo–Fr';
    if (d.join() === '5,6') return 'Wochenende';
    return d.map((i) => DAYS[i]).join(', ');
  }
  stepsText(p: PumpProfile) { return p.steps.map((s) => `${s.time} ${s.percent} %`).join(' · '); }
  when(ms: number) {
    const t = new Date(ms);
    return t.toDateString() === new Date().toDateString() ? `um ${tm.format(t)}` : `am ${t.toLocaleDateString('de-DE', { weekday: 'long' })} um ${tm.format(t)}`;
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
        formatter: (ps: any[]) => `${hhmm(ps[0].value[0])} Uhr<br/><b>${ps[0].value[1]} %</b>` },
      xAxis: { type: 'value', min: 0, max: 1440, interval: 240, axisTick: { show: false }, axisLine: { lineStyle: { color: c.edge } },
        axisLabel: { color: c.muted, formatter: (v: number) => (v === 1440 ? '24' : String(v / 60)) }, splitLine: { show: false } },
      yAxis: { type: 'value', min: 0, max: 100, interval: 25, axisLabel: { color: c.muted, formatter: (v: number) => `${v} %` },
        splitLine: { lineStyle: { color: c.edge, type: 'dashed' } } },
      series: [
        { type: 'line', step: 'end', data: st.curve, showSymbol: false, lineStyle: { width: 2.5, color: accent },
          areaStyle: { color: accent, opacity: 0.12 },
          markLine: { silent: true, symbol: 'none', lineStyle: { type: 'dashed', color: c.muted }, label: { formatter: 'jetzt', color: c.muted, position: 'insideEndTop' }, data: [{ xAxis: st.now_min }] } },
        ...(d.pump?.speed != null ? [{ type: 'scatter', name: 'aktuell', symbolSize: 11, itemStyle: { color: warn }, data: [[st.now_min, Math.round(d.pump.speed)]], z: 5,
          tooltip: { formatter: () => `Aktuell: <b>${Math.round(d.pump!.speed!)} %</b>` } }] : []),
      ],
    };
  });
}
