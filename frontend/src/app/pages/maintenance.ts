import { ExportButton } from '../ui/export-button';
import { Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ApiService, MaintenanceTask } from '../core/api';
import { remText, parseNum, toLocalInput } from '../core/format';
import { userLabel } from '../core/user-label';
import { ReminderStore } from '../core/reminders';
import { dtf, t, tl } from '../core/i18n';

interface Form { id?: number; name: string; interval: string; pre: string; note: string; enabled: boolean; lastDone: string }
const dt = { format: (d: Date | number) => dtf({ day: '2-digit', month: '2-digit', year: '2-digit', hour: '2-digit', minute: '2-digit' }).format(d) };

import { Session } from '../core/session';
@Component({
  selector: 'app-maintenance',
  imports: [ExportButton, FormsModule],
  template: `
    <h1>{{ tr('mt.title') }}</h1>
    <p class="muted intro">{{ tr('mt.intro') }}</p>
    <div class="export-row"><app-export-button path="maintenance" [label]="tr('export.verlauf')" /></div>
    @if (error()) { <p class="alert" role="alert">{{ error() }}</p> }

    @for (x of tasks(); track x.id) {
      <article class="card task" [class.off]="!x.enabled" [attr.data-state]="x.state">
        <div class="head">
          <div class="txt">
            <strong>{{ x.name }}</strong>
            <span class="status">{{ statusText(x) }}</span>
            <span class="muted small">{{ tr('mt.interval_last', { n: x.interval_days, last: x.last ? dt.format(x.last) : tr('mt.never') }) }}@if (x.pre_alert_days) { · {{ tr('mt.pre_info', { n: x.pre_alert_days }) }} }@if (x.log[0]?.user) { · {{ tr('auth.von', { u: userLabel(x.log[0].user, x.log[0].user_deleted) }) }} }@if (x.note) { · {{ x.note }} }</span>
          </div>
          <div class="actions">
            @if (session.canEdit()) {
              @if (x.enabled) { <button class="btn" type="button" (click)="done(x)">{{ tr('mt.done') }}</button> }
              <button class="link" type="button" (click)="edit(x)">{{ tr('schedules.bearbeiten') }}</button>
            }
          </div>
        </div>
        @if (form()?.id === x.id) {
          @if (form(); as f) {
            <form class="editor" (ngSubmit)="save()">
              <label>{{ tr('schedules.name') }} <input name="name" [(ngModel)]="f.name" maxlength="80" required /></label>
              <label>{{ tr('mt.every_days') }} <input name="iv" inputmode="numeric" [(ngModel)]="f.interval" /></label>
              <label>{{ tr('mt.pre_alert') }} <input name="pre" inputmode="numeric" [(ngModel)]="f.pre" [placeholder]="tr('mt.pre_hint')" /></label>
              <label>{{ tr('water_changes.notiz') }} <input name="note" [(ngModel)]="f.note" maxlength="200" /></label>
              <label class="check"><input type="checkbox" name="en" [(ngModel)]="f.enabled" /> {{ tr('mt.active') }}</label>
              @if (formError()) { <p class="err" role="alert">{{ formError() }}</p> }
              <div class="buttons">
                <button class="btn" type="submit" [disabled]="saving()">{{ tr('schedules.speichern') }}</button>
                <button class="btn ghost" type="button" (click)="form.set(null)">{{ tr('control.abbrechen') }}</button>
                @if (confirmDelete()) {
                  <button class="link danger" type="button" (click)="remove(x.id)">{{ tr('settings.wirklich_entfernen') }}</button>
                } @else {
                  <button class="link danger" type="button" (click)="confirmDelete.set(true)">{{ tr('schedules.entfernen') }}</button>
                }
              </div>
              @if (x.log.length) {
                <div class="log">
                  <strong class="small">{{ tr('mt.history') }}</strong>
                  @for (e of x.log; track e.id) {
                    <div class="logrow"><span>{{ dt.format(e.t) }}@if (e.user) { · {{ userLabel(e.user, e.user_deleted) }} }@if (e.note) { · {{ e.note }} }</span>
                      <button type="button" class="link danger" (click)="removeLog(x, e.id)">{{ tr('schedules.loeschen') }}</button></div>
                  }
                </div>
              }
            </form>
          }
        }
      </article>
    } @empty {
      @if (!loading()) { <p class="muted">{{ tr('mt.empty') }}</p> }
    }

    @if (!session.canEdit()) {
    } @else if (!form()) {
      <button class="btn add" type="button" (click)="create()">{{ tr('mt.add') }}</button>
    } @else if (!form()?.id) {
      @if (form(); as f) {
        <form class="card editor" (ngSubmit)="save()">
          <label>{{ tr('schedules.name') }} <input name="name" [(ngModel)]="f.name" maxlength="80" required [placeholder]="tr('mt.example')" /></label>
          <label>{{ tr('mt.every_days') }} <input name="iv" inputmode="numeric" [(ngModel)]="f.interval" /></label>
          <label>{{ tr('mt.pre_alert') }} <input name="pre" inputmode="numeric" [(ngModel)]="f.pre" [placeholder]="tr('mt.pre_hint')" /></label>
          <label>{{ tr('mt.last_done') }} <input name="last" type="datetime-local" [(ngModel)]="f.lastDone" /></label>
          <label>{{ tr('water_changes.notiz') }} <input name="note" [(ngModel)]="f.note" maxlength="200" /></label>
          @if (formError()) { <p class="err" role="alert">{{ formError() }}</p> }
          <div class="buttons">
            <button class="btn" type="submit" [disabled]="saving()">{{ tr('schedules.speichern') }}</button>
            <button class="btn ghost" type="button" (click)="form.set(null)">{{ tr('control.abbrechen') }}</button>
          </div>
        </form>
      }
    }
  `,
  styles: `
    .intro { max-width: 60ch; margin: 0 0 16px; }
    .alert { padding: 12px 16px; border-radius: 14px; background: var(--card); border: 1px solid var(--alarm); }
    .card { max-width: 760px; margin-bottom: 14px; }
    .head { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }
    .txt { display: grid; gap: 2px; line-height: 1.3; min-width: 0; }
    .status { font-weight: 600; }
    .task[data-state='soon'] .status { color: var(--warn); }
    .task[data-state='overdue'] .status { color: var(--alarm); }
    .task.off .txt { opacity: 0.5; }
    .small { font-size: 0.85rem; }
    .actions { display: flex; gap: 8px; align-items: center; }
    .editor { display: grid; gap: 12px; margin-top: 14px; }
    label { display: grid; gap: 4px; font-size: 0.9rem; color: var(--muted); }
    label.check { display: flex; align-items: center; gap: 10px; color: var(--text); }
    input { background: transparent; border: 1px solid var(--card-edge); border-radius: 12px; padding: 10px 12px; min-height: 46px; color: var(--text); width: 100%; }
    input[type='checkbox'] { width: 22px; min-height: 22px; height: 22px; accent-color: var(--accent); }
    .err { margin: 0; color: var(--alarm); }
    .buttons { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
    .btn.ghost { background: transparent; color: var(--text); border: 1px solid var(--card-edge); }
    .add { background: transparent; color: var(--accent); border: 1px solid var(--accent); }
    .link { background: none; border: 0; padding: 8px 0; color: var(--accent); min-height: 40px; }
    .link.danger { color: var(--alarm); }
    .log { display: grid; gap: 2px; }
    .logrow { display: flex; justify-content: space-between; align-items: center; gap: 12px; font-size: 0.9rem; }
  `,
})
export class MaintenancePage implements OnInit {
  protected readonly tr = t;
  protected readonly userLabel = userLabel;
  protected readonly dt = dt;
  private api = inject(ApiService);
  session = inject(Session);
  private reminderStore = inject(ReminderStore);
  tasks = signal<MaintenanceTask[]>([]);
  form = signal<Form | null>(null);
  error = signal('');
  formError = signal('');
  saving = signal(false);
  loading = signal(true);
  confirmDelete = signal(false);

  ngOnInit() { this.load(); }

  load() {
    this.reminderStore.load();
    this.api.maintenance().subscribe({
      next: (r) => { this.tasks.set(r.tasks); this.loading.set(false); },
      error: () => { this.loading.set(false); this.error.set(tl('mt.load_failed')); },
    });
  }

  statusText(x: MaintenanceTask) {
    if (!x.enabled) return tl('mt.paused');
    const base = remText({ due: x.due, state: x.state, never: x.never, key: '', name: '', kind: 'maintenance', last: x.last, interval_days: x.interval_days } as never);
    return x.due && x.state !== 'overdue' ? `${base} · ${dt.format(x.due)}` : base;
  }

  create() {
    this.formError.set(''); this.confirmDelete.set(false);
    this.form.set({ name: '', interval: '90', note: '', pre: '', enabled: true, lastDone: toLocalInput(new Date()) });
  }

  edit(x: MaintenanceTask) {
    this.formError.set(''); this.confirmDelete.set(false);
    this.form.set(this.form()?.id === x.id ? null : { id: x.id, name: x.name, interval: String(x.interval_days), pre: x.pre_alert_days ? String(x.pre_alert_days) : '', note: x.note, enabled: x.enabled, lastDone: '' });
  }

  save() {
    const f = this.form();
    if (!f) return;
    const iv = parseNum(f.interval);
    if (!f.name.trim()) { this.formError.set(tl('schedules.bitte_einen_namen_eingeben')); return; }
    if (iv === null || !Number.isInteger(iv) || iv < 1 || iv > 3650) { this.formError.set(tl('mt.bad_interval')); return; }
    const pre = parseNum(f.pre);
    if (f.pre.trim() && (pre === null || !Number.isInteger(pre) || pre < 1 || pre > 3650)) { this.formError.set(tl('mt.bad_pre')); return; }
    if (pre !== null && pre >= iv) { this.formError.set(tl('mt.pre_too_long')); return; }
    const last = f.lastDone ? new Date(f.lastDone).getTime() : null;
    if (f.lastDone && Number.isNaN(last)) { this.formError.set(tl('water_changes.bitte_einen_gueltigen_zeitpunkt')); return; }
    const body = { name: f.name.trim(), interval_days: iv, note: f.note.trim(), enabled: f.enabled, pre_alert_days: pre, last_done: f.id ? null : last };
    this.saving.set(true);
    (f.id ? this.api.updateMaintenance(f.id, body) : this.api.createMaintenance(body)).subscribe({
      next: () => { this.saving.set(false); this.form.set(null); this.load(); },
      error: (e) => { this.saving.set(false); this.formError.set(e.error?.detail?.[0]?.msg ?? e.error?.detail ?? tl('schedules.speichern_fehlgeschlagen')); },
    });
  }

  done(x: MaintenanceTask) {
    this.api.maintenanceDone(x.id, {}).subscribe({ next: () => this.load(), error: () => this.error.set(tl('schedules.speichern_fehlgeschlagen')) });
  }

  remove(id: number) {
    this.api.deleteMaintenance(id).subscribe({ next: () => { this.form.set(null); this.load(); }, error: () => this.formError.set(tl('water_params.entfernen_fehlgeschlagen')) });
  }

  removeLog(x: MaintenanceTask, logId: number) {
    this.api.deleteMaintenanceLog(x.id, logId).subscribe({ next: () => this.load(), error: () => this.formError.set(tl('schedules.loeschen_fehlgeschlagen')) });
  }
}
