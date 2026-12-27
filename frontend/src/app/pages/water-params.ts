import { NgTemplateOutlet } from '@angular/common';
import { t, tl } from '../core/i18n';
import { Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ApiService, ParamDraft, WaterParam } from '../core/api';
import { parseNum, targetText } from '../core/format';
import { plainNum } from '../core/labcom';
import { ReminderStore } from '../core/reminders';

interface Form { key?: string; name: string; unit: string; decimals: string; target: string; min: string; max: string; interval: string; enabled: boolean }
const str = (n: number | null) => (n === null ? '' : String(n).replace('.', ','));

import { Session } from '../core/session';
@Component({
  selector: 'app-water-params',
  imports: [FormsModule, NgTemplateOutlet],
  template: `
    <p class="muted intro">{{ tr('water_params.der_akzeptable_bereich_faerbt') }}</p>
    @if (error()) { <p class="alert" role="alert">{{ error() }}</p> }

    <ul class="card list">
      @for (p of params(); track p.key) {
        <li [class.off]="!p.enabled">
          @if (form()?.key === p.key) {
            <ng-container *ngTemplateOutlet="editor" />
          } @else {
            <div class="txt">
              <strong>{{ p.name }}{{ p.unit ? ' (' + p.unit + ')' : '' }}</strong>
              <span class="muted">{{ summary(p) }}</span>
              @if (labNote(p); as n) { <span class="muted">{{ n }}</span> }
            </div>
            @if (session.canEdit()) { <button type="button" class="link" (click)="edit(p)">{{ tr('schedules.bearbeiten') }}</button> }
          }
        </li>
      }
    </ul>

    @if (!session.canEdit()) {
    } @else if (!form()) {
      <button class="btn add" type="button" (click)="create()">{{ tr('water_params.parameter_hinzufuegen') }}</button>
    } @else if (!form()?.key) {
      <div class="card"><ng-container *ngTemplateOutlet="editor" /></div>
    }

    <ng-template #editor>
      @if (form(); as f) {
        <form class="editor" (ngSubmit)="save()">
          <label>{{ tr('schedules.name') }} <input name="name" [(ngModel)]="f.name" maxlength="60" required /></label>
          <div class="grid">
            <label>{{ tr('settings.einheit') }} <input name="unit" [(ngModel)]="f.unit" maxlength="20" [placeholder]="tr('water_params.z_b_mg_l')" /></label>
            <label>{{ tr('water_params.nachkommastellen') }} <input name="dec" inputmode="numeric" [(ngModel)]="f.decimals" /></label>
            <label>{{ tr('water_params.zielwert') }} <input name="target" inputmode="decimal" [(ngModel)]="f.target" [placeholder]="tr('water_params.optional')" /></label>
            <label>{{ tr('water_params.akzeptabel_von') }} <input name="min" inputmode="decimal" [(ngModel)]="f.min" /></label>
            <label>{{ tr('water_params.akzeptabel_bis') }} <input name="max" inputmode="decimal" [(ngModel)]="f.max" /></label>
            <label>{{ tr('water_params.messen_alle_tage') }} <input name="iv" inputmode="numeric" [(ngModel)]="f.interval" [placeholder]="tr('water_params.leer_keine_erinnerung')" /></label>
          </div>
          @if (labLimits(f.key); as n) { <p class="muted small">{{ n }}</p> }
          <label class="check"><input type="checkbox" name="en" [(ngModel)]="f.enabled" /> {{ tr('water_params.aktiv_in_der_uebersicht') }}</label>
          @if (formError()) { <p class="err" role="alert">{{ formError() }}</p> }
          <div class="buttons">
            <button class="btn" type="submit" [disabled]="saving()">{{ tr('schedules.speichern') }}</button>
            <button class="btn ghost" type="button" (click)="form.set(null)">{{ tr('control.abbrechen') }}</button>
            @if (f.key) {
              @if (confirmDelete()) {
                <button class="link danger" type="button" (click)="remove(f.key)">{{ tr('settings.wirklich_entfernen') }}</button>
              } @else {
                <button class="link danger" type="button" (click)="confirmDelete.set(true)">{{ tr('schedules.entfernen') }}</button>
              }
            }
          </div>
          @if (confirmDelete()) { <p class="muted small">{{ tr('water_params.gespeicherte_messwerte_bleiben_in') }}</p> }
        </form>
      }
    </ng-template>
  `,
  styles: `
    .intro { max-width: 60ch; margin: 0 0 16px; }
    .alert { padding: 12px 16px; border-radius: 14px; background: var(--card); border: 1px solid var(--alarm); }
    .card { max-width: 760px; margin-bottom: 18px; }
    ul { list-style: none; padding: 0 20px; }
    li { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 12px 0; border-top: 1px solid var(--card-edge); }
    li:first-child { border-top: 0; }
    li.off .txt { opacity: 0.5; }
    .txt { display: grid; line-height: 1.3; }
    .txt .muted { font-size: 0.9rem; }
    .editor { display: grid; gap: 12px; width: 100%; }
    .grid { display: grid; gap: 12px; grid-template-columns: repeat(auto-fill, minmax(160px, 1fr)); }
    label { display: grid; gap: 4px; font-size: 0.9rem; color: var(--muted); }
    label.check { display: flex; align-items: center; gap: 10px; color: var(--text); }
    input { background: transparent; border: 1px solid var(--card-edge); border-radius: 12px; padding: 10px 12px; min-height: 46px; color: var(--text); width: 100%; }
    input[type='checkbox'] { width: 22px; min-height: 22px; height: 22px; accent-color: var(--accent); }
    .err { margin: 0; color: var(--alarm); }
    .small { margin: 0; font-size: 0.85rem; }
    .buttons { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
    .btn.ghost { background: transparent; color: var(--text); border: 1px solid var(--card-edge); }
    .add { background: transparent; color: var(--accent); border: 1px solid var(--accent); }
    .link { background: none; border: 0; padding: 8px 0; color: var(--accent); min-height: 40px; }
    .link.danger { color: var(--alarm); }
  `,
})
export class WaterParams implements OnInit {
  protected readonly tr = t;
  private api = inject(ApiService);
  session = inject(Session);
  private reminderStore = inject(ReminderStore);
  params = signal<WaterParam[]>([]);
  form = signal<Form | null>(null);
  error = signal('');
  formError = signal('');
  saving = signal(false);
  confirmDelete = signal(false);

  ngOnInit() { this.load(); }

  private load() {
    this.reminderStore.load();
    this.api.waterParams().subscribe({ next: (p) => this.params.set(p), error: () => this.error.set(tl('water_params.die_parameter_konnten_nicht')) });
  }

  summary(p: WaterParam) {
    const t = targetText(p) || 'kein Sollbereich';
    return `${t} · ${p.interval_days ? tl('wp.every', { n: p.interval_days }) : tl('wp.noremind')}${p.enabled ? '' : tl('wp.hidden')}`;
  }

  /** Zweite Zeile, wenn der Wert aus LabCom kommt: Name dort und woher die Grenzwerte stammen. */
  labNote(p: WaterParam) {
    if (!p.labcom) return '';
    const own = targetText({ ...p, ...(p.own ?? {}) });
    return tl('lab.param_from', { n: p.labcom.name }) + (p.labcom.scale !== 1 ? ` × ${plainNum(p.labcom.scale)}` : '') + (p.limits_source === 'labcom'
      ? ` · ${tl('lab.limits_labcom')}${own ? ` (${tl('lab.limits_own', { v: own })})` : ''}` : ` · ${tl('lab.limits_app')}`);
  }

  /** Hinweis im Formular: Die eigenen Grenzwerte ruhen, solange LabCom welche liefert. */
  labLimits(key: string | undefined) {
    const p = this.params().find((x) => x.key === key);
    return p?.limits_source === 'labcom' ? tl('lab.limits_hint', { v: targetText({ ...p, target_value: null }) }) : '';
  }

  create() {
    this.formError.set(''); this.confirmDelete.set(false);
    this.form.set({ name: '', unit: '', decimals: '1', target: '', min: '', max: '', interval: '14', enabled: true });
  }

  edit(p: WaterParam) {
    this.formError.set(''); this.confirmDelete.set(false);
    const own = p.own ?? p;  // eigene Grenzwerte, auch wenn gerade die aus LabCom gelten
    this.form.set({ key: p.key, name: p.name, unit: p.unit, decimals: String(p.decimals), target: str(own.target_value), min: str(own.target_min), max: str(own.target_max),
      interval: p.interval_days ? String(p.interval_days) : '', enabled: p.enabled });
  }

  save() {
    const f = this.form();
    if (!f) return;
    const tv = parseNum(f.target), dec = parseNum(f.decimals), lo = parseNum(f.min), hi = parseNum(f.max), iv = parseNum(f.interval);
    if (!f.name.trim()) { this.formError.set(tl('schedules.bitte_einen_namen_eingeben')); return; }
    if (dec === null || !Number.isInteger(dec) || dec < 0 || dec > 4) { this.formError.set(tl('water_params.nachkommastellen_ganze_zahl_von')); return; }
    if (f.target.trim() && tv === null) { this.formError.set(tl('water_params.der_zielwert_muss_eine')); return; }
    if (f.min.trim() && lo === null || f.max.trim() && hi === null) { this.formError.set(tl('water_params.der_sollbereich_muss_aus')); return; }
    if (lo !== null && hi !== null && hi < lo) { this.formError.set(tl('water_params.soll_bis_darf_nicht')); return; }
    if (f.interval.trim() && (iv === null || !Number.isInteger(iv) || iv < 1 || iv > 365)) { this.formError.set(tl('water_params.intervall_ganze_zahl_von')); return; }
    const body: ParamDraft = { name: f.name.trim(), unit: f.unit.trim(), decimals: dec, target_value: tv, target_min: lo, target_max: hi, interval_days: iv, enabled: f.enabled };
    this.saving.set(true);
    const req = f.key ? this.api.updateParam(f.key, body) : this.api.createParam(body);
    req.subscribe({
      next: () => { this.saving.set(false); this.form.set(null); this.load(); },
      error: (e) => { this.saving.set(false); this.formError.set(e.error?.detail?.[0]?.msg ?? e.error?.detail ?? tl('schedules.speichern_fehlgeschlagen')); },
    });
  }

  remove(key: string) {
    this.api.deleteParam(key).subscribe({ next: () => { this.form.set(null); this.load(); }, error: () => this.formError.set(tl('water_params.entfernen_fehlgeschlagen')) });
  }
}
