import { NgTemplateOutlet } from '@angular/common';
import { Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ApiService, ParamDraft, WaterParam } from '../core/api';
import { parseNum, targetText } from '../core/format';
import { ReminderStore } from '../core/reminders';

interface Form { key?: string; name: string; unit: string; decimals: string; target: string; min: string; max: string; interval: string; enabled: boolean }
const str = (n: number | null) => (n === null ? '' : String(n).replace('.', ','));

@Component({
  selector: 'app-water-params',
  imports: [FormsModule, NgTemplateOutlet],
  template: `
    <p class="muted intro">Der akzeptable Bereich färbt die Werte ein (grün im Bereich, gelb knapp daneben, rot weiter weg). Der Zielwert erscheint als gestrichelte Linie im Diagramm. Das Intervall steuert die Erinnerung an die nächste Messung.</p>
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
            </div>
            <button type="button" class="link" (click)="edit(p)">Bearbeiten</button>
          }
        </li>
      }
    </ul>

    @if (!form()) {
      <button class="btn add" type="button" (click)="create()">Parameter hinzufügen</button>
    } @else if (!form()?.key) {
      <div class="card"><ng-container *ngTemplateOutlet="editor" /></div>
    }

    <ng-template #editor>
      @if (form(); as f) {
        <form class="editor" (ngSubmit)="save()">
          <label>Name <input name="name" [(ngModel)]="f.name" maxlength="60" required /></label>
          <div class="grid">
            <label>Einheit <input name="unit" [(ngModel)]="f.unit" maxlength="20" placeholder="z. B. mg/l" /></label>
            <label>Nachkommastellen <input name="dec" inputmode="numeric" [(ngModel)]="f.decimals" /></label>
            <label>Zielwert <input name="target" inputmode="decimal" [(ngModel)]="f.target" placeholder="optional" /></label>
            <label>Akzeptabel von <input name="min" inputmode="decimal" [(ngModel)]="f.min" /></label>
            <label>Akzeptabel bis <input name="max" inputmode="decimal" [(ngModel)]="f.max" /></label>
            <label>Messen alle (Tage) <input name="iv" inputmode="numeric" [(ngModel)]="f.interval" placeholder="leer = keine Erinnerung" /></label>
          </div>
          <label class="check"><input type="checkbox" name="en" [(ngModel)]="f.enabled" /> Aktiv (in der Übersicht und beim Eintragen anzeigen)</label>
          @if (formError()) { <p class="err" role="alert">{{ formError() }}</p> }
          <div class="buttons">
            <button class="btn" type="submit" [disabled]="saving()">Speichern</button>
            <button class="btn ghost" type="button" (click)="form.set(null)">Abbrechen</button>
            @if (f.key) {
              @if (confirmDelete()) {
                <button class="link danger" type="button" (click)="remove(f.key)">Wirklich entfernen</button>
              } @else {
                <button class="link danger" type="button" (click)="confirmDelete.set(true)">Entfernen</button>
              }
            }
          </div>
          @if (confirmDelete()) { <p class="muted small">Gespeicherte Messwerte bleiben in der InfluxDB erhalten. Ausblenden (Aktiv abwählen) ist meist die bessere Wahl.</p> }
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
  private api = inject(ApiService);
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
    this.api.waterParams().subscribe({ next: (p) => this.params.set(p), error: () => this.error.set('Die Parameter konnten nicht geladen werden.') });
  }

  summary(p: WaterParam) {
    const t = targetText(p) || 'kein Sollbereich';
    return `${t} · ${p.interval_days ? `messen alle ${p.interval_days} Tage` : 'keine Erinnerung'}${p.enabled ? '' : ' · ausgeblendet'}`;
  }

  create() {
    this.formError.set(''); this.confirmDelete.set(false);
    this.form.set({ name: '', unit: '', decimals: '1', target: '', min: '', max: '', interval: '14', enabled: true });
  }

  edit(p: WaterParam) {
    this.formError.set(''); this.confirmDelete.set(false);
    this.form.set({ key: p.key, name: p.name, unit: p.unit, decimals: String(p.decimals), target: str(p.target_value), min: str(p.target_min), max: str(p.target_max),
      interval: p.interval_days ? String(p.interval_days) : '', enabled: p.enabled });
  }

  save() {
    const f = this.form();
    if (!f) return;
    const tv = parseNum(f.target), dec = parseNum(f.decimals), lo = parseNum(f.min), hi = parseNum(f.max), iv = parseNum(f.interval);
    if (!f.name.trim()) { this.formError.set('Bitte einen Namen eingeben.'); return; }
    if (dec === null || !Number.isInteger(dec) || dec < 0 || dec > 4) { this.formError.set('Nachkommastellen: ganze Zahl von 0 bis 4.'); return; }
    if (f.target.trim() && tv === null) { this.formError.set('Der Zielwert muss eine Zahl sein.'); return; }
    if (f.min.trim() && lo === null || f.max.trim() && hi === null) { this.formError.set('Der Sollbereich muss aus Zahlen bestehen.'); return; }
    if (lo !== null && hi !== null && hi < lo) { this.formError.set('„Soll bis“ darf nicht kleiner sein als „Soll von“.'); return; }
    if (f.interval.trim() && (iv === null || !Number.isInteger(iv) || iv < 1 || iv > 365)) { this.formError.set('Intervall: ganze Zahl von 1 bis 365 Tagen oder leer.'); return; }
    const body: ParamDraft = { name: f.name.trim(), unit: f.unit.trim(), decimals: dec, target_value: tv, target_min: lo, target_max: hi, interval_days: iv, enabled: f.enabled };
    this.saving.set(true);
    const req = f.key ? this.api.updateParam(f.key, body) : this.api.createParam(body);
    req.subscribe({
      next: () => { this.saving.set(false); this.form.set(null); this.load(); },
      error: (e) => { this.saving.set(false); this.formError.set(e.error?.detail?.[0]?.msg ?? e.error?.detail ?? 'Speichern fehlgeschlagen.'); },
    });
  }

  remove(key: string) {
    this.api.deleteParam(key).subscribe({ next: () => { this.form.set(null); this.load(); }, error: () => this.formError.set('Entfernen fehlgeschlagen.') });
  }
}
