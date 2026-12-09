import { Component, DestroyRef, OnInit, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { ApiService, StockDetail, StockExtra, StockGroupDraft, StockKind, StockTextField } from '../core/api';
import { parseNum } from '../core/format';
import { t, tl } from '../core/i18n';
import { PhotoCache } from '../core/journal';
import { ANIMAL_KINDS, EXTRA_MAX, LONG_FIELDS, STOCK_KINDS, dayInput, dayMs, errText, fieldLabel, hasProfile, kindLabel, numInput } from '../core/stock';
import { fromU, toU } from '../core/units';
import { JournalPhotoView } from './journal-photo';
import { Session } from '../core/session';

interface Form extends Record<StockTextField, string> {
  name: string; scientific: string; kind: StockKind; count: string; introduced: string; tag: string; notes: string; journal: boolean;
  price: string; temp_min: string; temp_max: string; ph_min: string; ph_max: string; extra: StockExtra[];
}
const EMPTY_PROFILE: Record<StockTextField, string> = { habitat: '', water: '', size: '', tank: '', breeding: '', behavior: '', keeping: '', diet: '' };
const round2 = (n: number) => Math.round(n * 100) / 100;

/** Formular für eine Gruppe (Art): anlegen oder Stammdaten ändern, mit einem Foto. */
@Component({
  selector: 'app-stock-group-form',
  imports: [FormsModule, JournalPhotoView],
  template: `
    <form class="card editor" (ngSubmit)="save()">
      <h2>{{ group() ? tr('st.edit_group') : tr('st.add_group') }}</h2>
      <div class="row2">
        <label>{{ tr('st.name') }} <input name="name" [(ngModel)]="f.name" maxlength="80" required [placeholder]="tr('st.name_hint')" /></label>
        <label>{{ tr('st.scientific') }} <input name="sci" [(ngModel)]="f.scientific" maxlength="120" [placeholder]="tr('st.scientific_hint')" /></label>
      </div>
      <div class="row3">
        <label>{{ tr('st.kind') }}
          <select name="kind" [(ngModel)]="f.kind">
            @for (k of kinds; track k) { <option [value]="k" [disabled]="lockKind(k)">{{ kindLabel(k) }}</option> }
          </select>
        </label>
        @if (!group()) {
          <label>{{ tr('st.count') }} <input name="count" inputmode="numeric" [(ngModel)]="f.count" required /></label>
        }
        <label>{{ tr('st.introduced') }} <input name="intro" type="date" [(ngModel)]="f.introduced" [max]="today" required /></label>
        <label>{{ tr('st.unit_price') }} <input name="price" inputmode="decimal" [(ngModel)]="f.price" placeholder="0,00" /></label>
      </div>
      <label>{{ tr('st.tag') }} <input name="tag" [(ngModel)]="f.tag" maxlength="30" [placeholder]="f.name || tr('st.tag_hint')" />
        <small class="muted">{{ tr('st.tag_info') }}</small>
      </label>
      <label>{{ tr('st.notes') }} <textarea name="notes" rows="3" [(ngModel)]="f.notes" maxlength="10000"></textarea></label>
      <details class="brief" [open]="briefOpen">
        <summary>{{ tr('st.profile') }} <small class="muted">{{ tr('st.profile_optional') }}</small></summary>
        <div class="brief-body">
          <div class="row2">
            <label>{{ label('habitat') }} <input name="habitat" [(ngModel)]="f.habitat" maxlength="200" [placeholder]="tr('st.f_habitat_hint')" /></label>
            <label>{{ label('size') }} <input name="size" [(ngModel)]="f.size" maxlength="200" [placeholder]="tr('st.f_size_hint')" /></label>
          </div>
          <div class="row4">
            <label>{{ tr('st.temp_from') }} <input name="tmin" inputmode="decimal" [(ngModel)]="f.temp_min" /></label>
            <label>{{ tr('st.temp_to') }} <input name="tmax" inputmode="decimal" [(ngModel)]="f.temp_max" /></label>
            <label>{{ tr('st.ph_from') }} <input name="phmin" inputmode="decimal" [(ngModel)]="f.ph_min" /></label>
            <label>{{ tr('st.ph_to') }} <input name="phmax" inputmode="decimal" [(ngModel)]="f.ph_max" /></label>
          </div>
          <div class="row2">
            <label>{{ tr('st.f_water_more') }} <input name="water" [(ngModel)]="f.water" maxlength="200" [placeholder]="tr('st.f_water_hint')" /></label>
            <label>{{ label('tank') }} <input name="tank" [(ngModel)]="f.tank" maxlength="200" [placeholder]="tr('st.f_tank_hint')" /></label>
          </div>
          @for (k of longFields; track k) {
            <label>{{ label(k) }} <textarea [name]="k" rows="3" [(ngModel)]="f[k]" maxlength="2000"></textarea></label>
          }
          <div class="extra-head">
            <h3>{{ tr('st.extra') }}</h3>
            <small class="muted">{{ tr('st.extra_hint') }}</small>
          </div>
          @for (x of f.extra; track x; let i = $index) {
            <div class="extra-row">
              <input [(ngModel)]="x.label" [ngModelOptions]="{ standalone: true }" maxlength="40" list="stock-extra-labels"
                [placeholder]="tr('st.extra_label')" [attr.aria-label]="tr('st.extra_label')" />
              <textarea [(ngModel)]="x.text" [ngModelOptions]="{ standalone: true }" rows="2" maxlength="2000"
                [placeholder]="tr('st.extra_text')" [attr.aria-label]="tr('st.extra_text')"></textarea>
              <button type="button" class="link danger x" (click)="removeExtra(i)" [attr.aria-label]="tr('st.extra_remove')" [title]="tr('st.extra_remove')">✕</button>
            </div>
          }
          @if (f.extra.length < extraMax) {
            <button type="button" class="btn ghost small add" (click)="addExtra()">+ {{ tr('st.extra_add') }}</button>
          }
          <datalist id="stock-extra-labels">@for (l of labels(); track l) { <option [value]="l"></option> }</datalist>
        </div>
      </details>
      <div class="photo-row">
        <div class="pv">
          @if (pending(); as p) { <img [src]="p.url" alt="" /> }
          @else if (photoId(); as id) { <app-journal-photo [photoId]="id" source="stock" /> }
          @else { <span class="none muted">{{ tr('st.no_photo') }}</span> }
        </div>
        <div class="photo-actions">
          <label class="btn ghost small pick">
            <input type="file" accept="image/*" (change)="pick($event)" />{{ photoId() || pending() ? tr('st.photo_change') : tr('st.photo_add') }}
          </label>
          @if (pending() || photoId()) { <button type="button" class="link danger" (click)="dropPhoto()">{{ tr('jr.remove_photo') }}</button> }
        </div>
      </div>
      @if (!group() && session.on('journal')) {
        <label class="check"><input type="checkbox" name="journal" [(ngModel)]="f.journal" /> {{ tr('st.make_journal') }}</label>
      }
      @if (progress()) { <p class="muted" role="status">{{ progress() }}</p> }
      @if (error()) { <p class="err" role="alert">{{ error() }}</p> }
      <div class="buttons">
        <button class="btn" type="submit" [disabled]="saving()">{{ tr('schedules.speichern') }}</button>
        <button class="btn ghost" type="button" [disabled]="saving()" (click)="cancelled.emit()">{{ tr('control.abbrechen') }}</button>
        @if (group(); as g) {
          @if (confirmDelete()) {
            <button class="link danger" type="button" (click)="remove(g.id)">{{ tr('st.delete_confirm') }}</button>
          } @else {
            <button class="link danger" type="button" (click)="confirmDelete.set(true)">{{ tr('st.delete_group') }}</button>
          }
        }
      </div>
      @if (confirmDelete()) { <p class="muted small">{{ tr('st.delete_hint') }}</p> }
    </form>
  `,
  styles: `
    :host { display: block; }
    .editor { display: grid; gap: 12px; max-width: 820px; margin-bottom: 16px; }
    .editor h2 { margin: 0; font-size: 1.1rem; }
    input, select, textarea { background: transparent; border: 1px solid var(--card-edge); border-radius: 12px; padding: 10px 12px; min-height: 44px;
      color: var(--text); width: 100%; font: inherit; }
    select option { background: var(--deep); }
    textarea { resize: vertical; }
    label { display: grid; gap: 4px; font-size: 0.9rem; color: var(--muted); }
    label small { font-size: 0.8rem; }
    .row2 { display: grid; gap: 12px; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); }
    .row3 { display: grid; gap: 12px; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); }
    .row4 { display: grid; gap: 12px; grid-template-columns: repeat(auto-fit, minmax(110px, 1fr)); }
    .brief { border: 1px solid var(--card-edge); border-radius: 14px; padding: 0 14px; }
    .brief[open] { padding-bottom: 14px; }
    .brief summary { cursor: pointer; padding: 12px 0; min-height: 44px; box-sizing: border-box; font-weight: 600; color: var(--text); }
    .brief summary small { font-weight: 400; margin-left: 6px; }
    .brief-body { display: grid; gap: 12px; }
    .extra-head { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; margin-top: 4px; }
    .extra-head h3 { margin: 0; font-size: 0.95rem; }
    .extra-row { display: grid; grid-template-columns: minmax(120px, 220px) 1fr auto; gap: 8px; align-items: start; }
    .extra-row .x { min-width: 44px; min-height: 44px; font-size: 1.1rem; }
    @media (max-width: 560px) {
      .extra-row { grid-template-columns: 1fr auto; }
      .extra-row textarea { grid-column: 1 / -1; grid-row: 2; }
    }
    .add { justify-self: start; }
    .check { display: flex; align-items: center; gap: 10px; color: var(--text); }
    .check input { width: 20px; height: 20px; min-height: 0; accent-color: var(--accent); }
    .photo-row { display: flex; gap: 14px; align-items: center; flex-wrap: wrap; }
    .pv { width: 120px; aspect-ratio: 4 / 3; border-radius: 12px; overflow: hidden; background: var(--deep); display: grid; place-items: center; }
    .pv img, .pv app-journal-photo { width: 100%; height: 100%; object-fit: cover; display: block; }
    .none { font-size: 0.8rem; padding: 6px; text-align: center; }
    .photo-actions { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
    .pick { position: relative; display: inline-flex; align-items: center; cursor: pointer; color: var(--text); }
    .pick input { position: absolute; width: 1px; height: 1px; opacity: 0; pointer-events: none; }
    .pick:focus-within { outline: 2px solid var(--accent); }
    .btn.ghost { background: transparent; color: var(--text); border: 1px solid var(--card-edge); }
    .btn.small { min-height: 40px; padding: 6px 14px; font-size: 0.9rem; }
    .err { margin: 0; color: var(--alarm); }
    .small { margin: 0; font-size: 0.85rem; }
    .buttons { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
    .link { background: none; border: 0; padding: 8px 0; color: var(--accent); min-height: 40px; }
    .link.danger { color: var(--alarm); }
  `,
})
export class StockGroupForm implements OnInit {
  protected readonly tr = t;
  protected readonly kindLabel = kindLabel;
  protected readonly kinds = STOCK_KINDS;
  protected readonly today = dayInput(Date.now());
  private api = inject(ApiService);
  private photos = inject(PhotoCache);
  session = inject(Session);
  /** Leer = neue Gruppe anlegen */
  group = input<StockDetail | null>(null);
  saved = output<StockDetail>();
  deleted = output<void>();
  cancelled = output<void>();

  protected readonly longFields = LONG_FIELDS;
  protected readonly extraMax = EXTRA_MAX;
  protected readonly label = fieldLabel;
  f: Form = { name: '', scientific: '', kind: 'fish', count: '1', introduced: dayInput(Date.now()), tag: '', notes: '', journal: true,
    price: '', temp_min: '', temp_max: '', ph_min: '', ph_max: '', extra: [], ...EMPTY_PROFILE };
  /** Steckbrief aufgeklappt: beim Bearbeiten, wenn schon etwas eingetragen ist */
  briefOpen = false;
  /** Vorschläge für Bezeichnungen eigener Felder (aus allen Arten) */
  labels = signal<string[]>([]);
  photoId = signal<number | null>(null);
  pending = signal<{ file: File; url: string } | null>(null);
  removePhoto = signal(false);
  saving = signal(false);
  progress = signal('');
  error = signal('');
  confirmDelete = signal(false);

  constructor() {
    inject(DestroyRef).onDestroy(() => { const p = this.pending(); if (p) URL.revokeObjectURL(p.url); });
  }

  ngOnInit() {
    const g = this.group();
    if (g) {
      this.f = { name: g.name, scientific: g.scientific, kind: g.kind, count: String(g.count), introduced: dayInput(g.introduced),
        tag: g.tag === g.name ? '' : g.tag, notes: g.notes, journal: false, price: numInput(g.price, 2, true),
        temp_min: numInput(g.temp_min === null ? null : toU(g.temp_min), 1), temp_max: numInput(g.temp_max === null ? null : toU(g.temp_max), 1),
        ph_min: numInput(g.ph_min, 2), ph_max: numInput(g.ph_max, 2), extra: g.extra.map((x) => ({ ...x })),
        ...EMPTY_PROFILE, ...g.profile };
      this.photoId.set(g.photo);
      this.briefOpen = hasProfile(g);
    }
    this.api.stockLabels().subscribe({ next: (r) => this.labels.set(r.labels), error: () => {} });
  }

  addExtra() { this.f.extra = [...this.f.extra, { label: '', text: '' }]; }

  removeExtra(i: number) { this.f.extra = this.f.extra.filter((_, j) => j !== i); }

  /** Preis und Steckbrief aus dem Formular; Fehlertext statt Werten, wenn etwas nicht passt. */
  private profile(): Partial<StockGroupDraft> | string {
    const f = this.f;
    const num = (v: string): number | null => (v.trim() ? parseNum(v) ?? NaN : null);
    const price = num(f.price);
    if (price !== null && (Number.isNaN(price) || price < 0)) return tl('st.bad_unit_price');
    const [tmin, tmax] = [num(f.temp_min), num(f.temp_max)].map((v) => (v === null || Number.isNaN(v) ? v : round2(fromU(v))));
    const badTemp = (v: number | null) => v !== null && (Number.isNaN(v) || v < 0 || v > 45);
    if (badTemp(tmin) || badTemp(tmax)) return tl('st.bad_temp', { a: numInput(toU(0), 1), b: numInput(toU(45), 1) });
    if (tmin !== null && tmax !== null && tmin > tmax) return tl('st.bad_temp_order');
    const [pmin, pmax] = [num(f.ph_min), num(f.ph_max)];
    const badPh = (v: number | null) => v !== null && (Number.isNaN(v) || v < 0 || v > 14);
    if (badPh(pmin) || badPh(pmax)) return tl('st.bad_ph');
    if (pmin !== null && pmax !== null && pmin > pmax) return tl('st.bad_ph_order');
    const extra = f.extra.map((x) => ({ label: x.label.trim(), text: x.text.trim() })).filter((x) => x.label || x.text);
    if (extra.some((x) => x.text && !x.label)) return tl('st.extra_need_label');
    const texts = Object.fromEntries((Object.keys(EMPTY_PROFILE) as StockTextField[]).map((k) => [k, f[k]]));
    return { price: price === null ? null : round2(price), temp_min: tmin, temp_max: tmax, ph_min: pmin, ph_max: pmax,
      extra: extra.filter((x) => x.text), ...texts };
  }

  /** Mit Einzeltieren lässt sich der Typ nicht auf Pflanze & Co. ändern. */
  lockKind(k: StockKind): boolean {
    const g = this.group();
    return !!g && g.animals_total > 0 && !ANIMAL_KINDS.includes(k);
  }

  pick(ev: Event) {
    const input = ev.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file) return;
    const old = this.pending();
    if (old) URL.revokeObjectURL(old.url);
    this.pending.set({ file, url: URL.createObjectURL(file) });
    this.removePhoto.set(false);
  }

  dropPhoto() {
    const p = this.pending();
    if (p) { URL.revokeObjectURL(p.url); this.pending.set(null); return; }
    this.photoId.set(null);
    this.removePhoto.set(true);
  }

  async save() {
    const f = this.f;
    const name = f.name.trim();
    const count = Number(f.count.trim());
    const introduced = dayMs(f.introduced);
    if (!name) { this.error.set(tl('st.need_name')); return; }
    if (!this.group() && (!Number.isInteger(count) || count < 1)) { this.error.set(tl('st.bad_count')); return; }
    if (introduced === null) { this.error.set(tl('st.need_date')); return; }
    const profile = this.profile();
    if (typeof profile === 'string') { this.error.set(profile); this.briefOpen ||= profile !== tl('st.bad_unit_price'); return; }
    const body: StockGroupDraft = { name, scientific: f.scientific, kind: f.kind, introduced, notes: f.notes, tag: f.tag.trim(), ...profile };
    const g = this.group();
    if (!g) { body.count = count; body.journal = f.journal; }
    this.saving.set(true); this.error.set('');
    let out: StockDetail;
    try {
      out = await firstValueFrom(g ? this.api.updateStock(g.id, body) : this.api.createStock(body));
    } catch (e) {
      this.saving.set(false);
      this.error.set(errText(e, tl('schedules.speichern_fehlgeschlagen')));
      return;
    }
    try {
      const p = this.pending();
      if (p) {
        this.progress.set(tl('st.uploading'));
        out = await firstValueFrom(this.api.stockPhoto(out.id, null, p.file));
      } else if (this.removePhoto() && out.photo) {
        const old = out.photo;
        out = await firstValueFrom(this.api.stockPhoto(out.id, null, null));
        this.photos.forget(old, 'stock');
      }
    } catch (e) {
      // Gruppe ist gespeichert; nur das Foto hat nicht geklappt
      this.saving.set(false); this.progress.set('');
      this.error.set(errText(e, tl('jr.upload_failed')));
      this.saved.emit(out);
      return;
    }
    this.saving.set(false); this.progress.set('');
    this.saved.emit(out);
  }

  remove(id: number) {
    this.api.deleteStock(id).subscribe({
      next: () => this.deleted.emit(),
      error: (e) => this.error.set(errText(e, tl('schedules.loeschen_fehlgeschlagen'))),
    });
  }
}
