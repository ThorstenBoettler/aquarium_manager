import { Component, OnInit, inject, signal } from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { ApiService, FoodCheck, FoodItemCheck, Vacation, VacationOverview, fmt } from '../core/api';
import { toLocalInput } from '../core/format';
import { dtf, t, tl } from '../core/i18n';
import { Session } from '../core/session';
import { ViewOnly } from './view-only';

interface Form { id?: number; active: boolean; start: string; end: string; note: string }
const when = (ms: number) => dtf({ weekday: 'short', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }).format(ms);
const day = (ms: number) => dtf({ day: '2-digit', month: '2-digit' }).format(ms);

/** Urlaubsmodus auf der Steuerungsseite: Zeitraum eintragen, Futterabgleich, laufenden Urlaub beenden. */
@Component({
  selector: 'app-vacation-card',
  imports: [FormsModule, NgTemplateOutlet, RouterLink, ViewOnly],
  template: `
    <section class="card vac" [class.active]="data()?.active">
      <h2>{{ tr('vac.title') }}</h2>
      @if (error()) { <p class="err" role="alert">{{ error() }}</p> }
      @if (data(); as d) {
        @if (d.active; as v) {
          <p class="state">{{ tr('vac.active_until', { end: when(v.end) }) }}</p>
          <p class="muted small">@if (v.note) { {{ v.note }} · }{{ tr('vac.report_info', { time: d.report_time }) }}@if (v.alarms) { · {{ tr('vac.alarms_so_far', { n: v.alarms }) }} }</p>
          @if (d.food) { <ng-container [ngTemplateOutlet]="food" /> }
          <div class="buttons">
            <a class="link" [routerLink]="['/urlaub', v.id]">{{ tr('vac.summary_so_far') }}</a>
            @if (session.canEdit() && !form()) {
              <button class="link" type="button" (click)="edit(v)">{{ tr('schedules.bearbeiten') }}</button>
              @if (confirmEnd()) {
                <button class="link danger" type="button" (click)="end(v)">{{ tr('vac.end_confirm') }}</button>
              } @else {
                <button class="link danger" type="button" (click)="confirmEnd.set(true)">{{ tr('vac.end') }}</button>
              }
            }
          </div>
        } @else {
          <p class="muted">{{ tr('vac.intro', { time: d.report_time }) }}</p>
        }

        @for (v of d.upcoming; track v.id) {
          <div class="row">
            <span>{{ tr('vac.planned', { start: when(v.start), end: when(v.end) }) }}@if (v.note) { · {{ v.note }} }</span>
            @if (session.canEdit() && !form()) { <button class="link" type="button" (click)="edit(v)">{{ tr('schedules.bearbeiten') }}</button> }
          </div>
        }

        @if (d.recent; as r) {
          <p class="small"><a [routerLink]="['/urlaub', r.id]">{{ tr('vac.recent', { start: day(r.start), end: day(r.end) }) }}</a></p>
        }

        @if (form(); as f) {
          <form class="editor" (ngSubmit)="save()">
            <div class="two">
              <label>{{ tr('vac.from') }} <input type="datetime-local" name="start" [(ngModel)]="f.start" [disabled]="f.active" /></label>
              <label>{{ tr('vac.to') }} <input type="datetime-local" name="end" [(ngModel)]="f.end" (change)="check()" /></label>
            </div>
            <label>{{ tr('water_changes.notiz') }} <input name="note" [(ngModel)]="f.note" maxlength="200" [placeholder]="tr('vac.note_hint')" /></label>
            @if (checkResult()) { <ng-container [ngTemplateOutlet]="food" /> }
            @if (formError()) { <p class="err" role="alert">{{ formError() }}</p> }
            <div class="buttons">
              <button class="btn" type="submit" [disabled]="saving()">{{ tr('schedules.speichern') }}</button>
              <button class="btn ghost" type="button" (click)="form.set(null)">{{ tr('control.abbrechen') }}</button>
              @if (f.id && !f.active) {
                <button class="link danger" type="button" (click)="remove(f.id)">{{ tr('schedules.entfernen') }}</button>
              }
            </div>
          </form>
        } @else if (session.canEdit() && !d.active) {
          <button class="btn add" type="button" (click)="create()">{{ tr('vac.add') }}</button>
        } @else if (!session.canEdit()) {
          <app-view-only />
        }
      } @else if (!error()) {
        <p class="muted">{{ tr('vac.loading') }}</p>
      }

      <ng-template #food>
        @if ((form() ? checkResult() : data()?.food); as fc) {
          <div class="food" [class.bad]="!fc.ok">
            @if (!fc.items.length) {
              <p class="small muted">{{ tr('vac.food_none') }}</p>
            } @else if (fc.ok) {
              <p class="small ok">✓ {{ tr('vac.food_ok') }}</p>
            } @else {
              <p class="small warn">{{ tr('vac.food_warn') }}</p>
            }
            @for (i of fc.items; track i.id) {
              @if (!fc.ok || form()) { <p class="small item" [class.bad]="i.enough === false || i.expires_before_end">{{ foodText(i) }}</p> }
            }
            @if (fc.items.length && fc.feedings_per_day !== null && form()) { <p class="small muted">{{ tr('vac.feedings_per_day', { n: fmt(fc.feedings_per_day, 1) }) }}</p> }
          </div>
        }
      </ng-template>
    </section>
  `,
  styles: `
    h2 { font-size: 1.1rem; margin-bottom: 6px; }
    .vac.active { border-color: var(--accent); }
    .state { font-weight: 600; margin: 6px 0 2px; }
    .small { font-size: 0.85rem; margin: 6px 0 0; }
    .row { display: flex; justify-content: space-between; align-items: center; gap: 12px; font-size: 0.9rem; margin-top: 8px; }
    .editor { display: grid; gap: 12px; margin-top: 14px; }
    .two { display: grid; gap: 12px; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); }
    label { display: grid; gap: 4px; font-size: 0.9rem; color: var(--muted); }
    input { background: transparent; border: 1px solid var(--card-edge); border-radius: 12px; padding: 10px 12px; min-height: 46px; color: var(--text); width: 100%; }
    .err { margin: 8px 0 0; color: var(--alarm); }
    .buttons { display: flex; gap: 14px; align-items: center; flex-wrap: wrap; margin-top: 8px; }
    .btn.ghost { background: transparent; color: var(--text); border: 1px solid var(--card-edge); }
    .add { margin-top: 12px; background: transparent; color: var(--accent); border: 1px solid var(--accent); }
    .link { background: none; border: 0; padding: 8px 0; color: var(--accent); min-height: 40px; }
    .link.danger { color: var(--alarm); }
    a { color: var(--accent); }
    .food { margin-top: 8px; }
    .ok { color: var(--ok, var(--accent)); }
    .warn { color: var(--warn); font-weight: 600; }
    .item.bad { color: var(--warn); }
  `,
})
export class VacationCard implements OnInit {
  protected readonly tr = t;
  protected readonly when = when;
  protected readonly day = day;
  protected readonly fmt = fmt;
  private api = inject(ApiService);
  session = inject(Session);
  data = signal<VacationOverview | null>(null);
  form = signal<Form | null>(null);
  checkResult = signal<FoodCheck | null>(null);
  error = signal('');
  formError = signal('');
  saving = signal(false);
  confirmEnd = signal(false);

  ngOnInit() { this.load(); }

  load() {
    this.api.vacations().subscribe({
      next: (d) => { this.data.set(d); this.error.set(''); },
      error: () => this.error.set(tl('vac.load_failed')),
    });
  }

  foodText(i: FoodItemCheck): string {
    const q = `${fmt(i.quantity, 0)} ${i.unit}`.trim();
    let s = i.rate_per_day === null ? tl('vac.food_unknown', { name: i.name, q })
      : i.enough ? tl('vac.food_item_ok', { name: i.name, q, until: day(i.lasts_until!) })
      : tl('vac.food_item_short', { name: i.name, q, until: day(i.lasts_until!), need: `${fmt(i.need!, 0)} ${i.unit}`.trim() });
    if (i.expires_before_end && i.expires) s += ' · ' + tl('vac.food_expires', { d: day(i.expires) });
    return s;
  }

  create() {
    const start = new Date(); start.setSeconds(0, 0);
    const end = new Date(start.getTime() + 7 * 86_400_000); end.setHours(18, 0, 0, 0);
    this.formError.set(''); this.confirmEnd.set(false);
    this.form.set({ active: false, start: toLocalInput(start), end: toLocalInput(end), note: '' });
    this.check();
  }

  edit(v: Vacation) {
    this.formError.set(''); this.confirmEnd.set(false);
    this.form.set({ id: v.id, active: v.state === 'active', start: toLocalInput(new Date(v.start)), end: toLocalInput(new Date(v.end)), note: v.note });
    this.check();
  }

  check() {
    const end = new Date(this.form()?.end ?? '').getTime();
    if (Number.isNaN(end)) { this.checkResult.set(null); return; }
    this.api.vacationCheck(end).subscribe({ next: (r) => this.checkResult.set(r), error: () => this.checkResult.set(null) });
  }

  save() {
    const f = this.form();
    if (!f) return;
    const start = new Date(f.start).getTime(), end = new Date(f.end).getTime();
    if (Number.isNaN(start) || Number.isNaN(end)) { this.formError.set(tl('water_changes.bitte_einen_gueltigen_zeitpunkt')); return; }
    if (end <= start) { this.formError.set(tl('vac.end_before_start')); return; }
    const body = { start, end, note: f.note.trim() };
    this.saving.set(true);
    (f.id ? this.api.updateVacation(f.id, body) : this.api.createVacation(body)).subscribe({
      next: () => { this.saving.set(false); this.form.set(null); this.load(); },
      error: (e) => { this.saving.set(false); this.formError.set(e.error?.detail?.[0]?.msg ?? e.error?.detail ?? tl('schedules.speichern_fehlgeschlagen')); },
    });
  }

  end(v: Vacation) {
    this.api.endVacation(v.id).subscribe({ next: () => { this.confirmEnd.set(false); this.load(); }, error: () => this.error.set(tl('schedules.speichern_fehlgeschlagen')) });
  }

  remove(id: number) {
    this.api.deleteVacation(id).subscribe({ next: () => { this.form.set(null); this.load(); }, error: () => this.formError.set(tl('water_params.entfernen_fehlgeschlagen')) });
  }
}
