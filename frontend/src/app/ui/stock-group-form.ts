import { Component, DestroyRef, OnInit, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { ApiService, StockDetail, StockGroupDraft, StockKind } from '../core/api';
import { t, tl } from '../core/i18n';
import { PhotoCache } from '../core/journal';
import { ANIMAL_KINDS, STOCK_KINDS, dayInput, dayMs, errText, kindLabel } from '../core/stock';
import { JournalPhotoView } from './journal-photo';
import { Session } from '../core/session';

interface Form { name: string; scientific: string; kind: StockKind; count: string; introduced: string; tag: string; notes: string; journal: boolean }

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
      </div>
      <label>{{ tr('st.tag') }} <input name="tag" [(ngModel)]="f.tag" maxlength="30" [placeholder]="f.name || tr('st.tag_hint')" />
        <small class="muted">{{ tr('st.tag_info') }}</small>
      </label>
      <label>{{ tr('st.notes') }} <textarea name="notes" rows="3" [(ngModel)]="f.notes" maxlength="10000"></textarea></label>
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

  f: Form = { name: '', scientific: '', kind: 'fish', count: '1', introduced: dayInput(Date.now()), tag: '', notes: '', journal: true };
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
        tag: g.tag === g.name ? '' : g.tag, notes: g.notes, journal: false };
      this.photoId.set(g.photo);
    }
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
    const body: StockGroupDraft = { name, scientific: f.scientific, kind: f.kind, introduced, notes: f.notes, tag: f.tag.trim() };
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
