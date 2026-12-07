import { Component, DestroyRef, HostListener, OnInit, computed, inject, signal } from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router } from '@angular/router';
import { firstValueFrom } from 'rxjs';
import { ApiService, JournalDraft, JournalEntry, JournalList, JournalPhoto, JournalQuery } from '../core/api';
import { toLocalInput } from '../core/format';
import { dtf, t, tl } from '../core/i18n';
import { JOURNAL_CATEGORIES, PhotoCache, categoryColor, categoryLabel, isBuiltinCategory, parseTags } from '../core/journal';
import { Session } from '../core/session';
import { userLabel } from '../core/user-label';
import { ExportButton } from '../ui/export-button';
import { JournalPhotoView } from '../ui/journal-photo';

interface Form {
  id?: number; when: string; title: string; text: string; category: string; custom: string; tags: string;
  medication: string; dose: string; days: string; photos: JournalPhoto[];
}
interface Pending { file: File; url: string }

const PAGE = 30;
const CUSTOM = '__custom__';
const whenFmt = { format: (d: number) => dtf({ weekday: 'short', day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' }).format(d) };
const monthFmt = { format: (d: number) => dtf({ month: 'long', year: 'numeric' }).format(d) };

@Component({
  selector: 'app-journal',
  imports: [FormsModule, NgTemplateOutlet, ExportButton, JournalPhotoView],
  template: `
    <h1>{{ tr('jr.title') }}</h1>
    <p class="muted intro">{{ tr('jr.intro') }}</p>

    <div class="bar">
      @if (session.canEdit() && !form()) { <button class="btn" type="button" (click)="create()">{{ tr('jr.add') }}</button> }
      <app-export-button class="push-right" path="journal" [label]="tr('jr.export')" />
    </div>

    @if (error()) { <p class="alert" role="alert">{{ error() }}</p> }

    @if (form(); as f) { @if (!f.id) { <ng-container *ngTemplateOutlet="editor" /> } }

    @if (focusId()) {
      <p class="focus"><button type="button" class="link" (click)="clearFocus()">← {{ tr('jr.show_all') }}</button></p>
    } @else {
      <section class="filters" [attr.aria-label]="tr('jr.filter')">
        <input class="search" type="search" [ngModel]="q()" (ngModelChange)="search($event)" [placeholder]="tr('jr.search')" [attr.aria-label]="tr('jr.search')" />
        <select [ngModel]="category()" (ngModelChange)="setCategory($event)" [attr.aria-label]="tr('jr.category')">
          <option value="">{{ tr('jr.all_categories') }}</option>
          @for (c of usedCategories(); track c.key) { <option [value]="c.key">{{ catLabel(c.key) }} ({{ c.count }})</option> }
        </select>
        <label class="date">{{ tr('costs.von') }} <input type="date" [ngModel]="from()" (ngModelChange)="from.set($event); reload()" /></label>
        <label class="date">{{ tr('costs.bis') }} <input type="date" [ngModel]="to()" (ngModelChange)="to.set($event); reload()" /></label>
        @if (filtered()) { <button type="button" class="link" (click)="resetFilters()">{{ tr('jr.reset') }}</button> }
      </section>
      @if (list()?.tags?.length) {
        <div class="tagbar" role="group" [attr.aria-label]="tr('jr.tags')">
          @for (tg of list()!.tags.slice(0, 24); track tg.tag) {
            <button type="button" class="tag" [class.on]="sameTag(tg.tag, tag())" (click)="toggleTag(tg.tag)">#{{ tg.tag }} <small>{{ tg.count }}</small></button>
          }
        </div>
      }
    }

    @for (g of groups(); track g.month) {
      <h2 class="month">{{ g.month }}</h2>
      @for (e of g.entries; track e.id) {
        @if (form()?.id === e.id) {
          <ng-container *ngTemplateOutlet="editor" />
        } @else {
          <article class="card entry" [class.hl]="focusId() === e.id" [style.--cat]="catColor(e.category)" [attr.id]="'eintrag-' + e.id">
            <header>
              <span class="cat">{{ catLabel(e.category) }}</span>
              <time class="muted">{{ when(e.t) }}</time>
              @if (session.canEdit()) { <button type="button" class="link edit" (click)="edit(e)">{{ tr('schedules.bearbeiten') }}</button> }
            </header>
            <h3>{{ e.title }}</h3>
            @if (e.category === 'medication' && (e.medication || e.dose || e.days)) {
              <p class="med">
                @if (e.medication) { <b>{{ e.medication }}</b> }
                @if (e.dose) { <span>{{ tr('jr.dose_v', { v: e.dose }) }}</span> }
                @if (e.days) { <span>{{ tr('jr.days_v', { n: e.days }) }}</span> }
                @if (e.days) { <span class="muted">{{ tr('jr.until', { d: day(e.t + (e.days - 1) * 86400000) }) }}</span> }
              </p>
            }
            @if (e.text) { <p class="text">{{ e.text }}</p> }
            @if (e.photos.length) {
              <div class="thumbs" [class.single]="e.photos.length === 1">
                @for (p of e.photos; track p.id; let i = $index) {
                  <button type="button" class="thumb" (click)="openPhoto(e, i)" [attr.aria-label]="tr('jr.photo_n', { n: i + 1, title: e.title })">
                    <app-journal-photo [photoId]="p.id" [w]="p.w" [h]="p.h" />
                  </button>
                }
              </div>
            }
            <footer>
              @for (tg of e.tags; track tg) { <button type="button" class="tag small" (click)="toggleTag(tg)">#{{ tg }}</button> }
              @if (e.user) { <span class="muted by">{{ tr('auth.von', { u: userLabel(e.user, e.user_deleted) }) }}</span> }
            </footer>
          </article>
        }
      }
    } @empty {
      @if (!loading()) { <p class="muted card empty">{{ filtered() ? tr('jr.none_filtered') : tr('jr.empty') }}</p> }
    }

    @if (!focusId() && list(); as l) {
      @if (entries().length < l.total) {
        <button type="button" class="btn ghost more" [disabled]="loading()" (click)="more()">{{ tr('jr.more', { n: l.total - entries().length }) }}</button>
      }
    }

    @if (viewer(); as v) {
      <div class="lightbox" role="dialog" aria-modal="true" [attr.aria-label]="v.entry.title" (click)="viewer.set(null)">
        <app-journal-photo class="big" [photoId]="v.entry.photos[v.index].id" [thumb]="false" [alt]="v.entry.title" (click)="$event.stopPropagation()" />
        <div class="lb-bar" (click)="$event.stopPropagation()">
          <span>{{ v.entry.title }} · {{ v.index + 1 }}/{{ v.entry.photos.length }}</span>
          @if (v.entry.photos.length > 1) {
            <button type="button" (click)="step(-1)" [attr.aria-label]="tr('jr.prev')">‹</button>
            <button type="button" (click)="step(1)" [attr.aria-label]="tr('jr.next')">›</button>
          }
          <button type="button" (click)="viewer.set(null)" [attr.aria-label]="tr('water_values.schliessen')">✕</button>
        </div>
      </div>
    }

    <ng-template #editor>
      @if (form(); as f) {
        <form class="card editor" (ngSubmit)="save()">
          <h2>{{ f.id ? tr('jr.edit') : tr('jr.add') }}</h2>
          <div class="row2">
            <label>{{ tr('water_changes.zeitpunkt') }} <input type="datetime-local" name="when" [(ngModel)]="f.when" required /></label>
            <label>{{ tr('jr.category') }}
              <select name="cat" [(ngModel)]="f.category">
                @for (c of categoryOptions(); track c) { <option [value]="c">{{ catLabel(c) }}</option> }
                <option [value]="CUSTOM">{{ tr('jr.cat_custom') }}</option>
              </select>
            </label>
          </div>
          @if (f.category === CUSTOM) {
            <label>{{ tr('jr.custom_name') }} <input name="custom" [(ngModel)]="f.custom" maxlength="40" [placeholder]="tr('jr.custom_hint')" /></label>
          }
          <label>{{ tr('jr.entry_title') }} <input name="title" [(ngModel)]="f.title" maxlength="120" required [placeholder]="tr('jr.title_hint')" /></label>
          @if (f.category === 'medication') {
            <div class="row3">
              <label>{{ tr('jr.medication') }} <input name="med" [(ngModel)]="f.medication" maxlength="80" /></label>
              <label>{{ tr('jr.dose') }} <input name="dose" [(ngModel)]="f.dose" maxlength="80" [placeholder]="tr('jr.dose_hint')" /></label>
              <label>{{ tr('jr.days') }} <input name="days" inputmode="numeric" [(ngModel)]="f.days" /></label>
            </div>
          }
          <label>{{ tr('jr.text') }} <textarea name="text" rows="4" [(ngModel)]="f.text" maxlength="10000"></textarea></label>
          <label>{{ tr('jr.tags') }} <input name="tags" [(ngModel)]="f.tags" [placeholder]="tr('jr.tags_hint')" /></label>
          @if (tagSuggestions(f).length) {
            <div class="tagbar sugg">
              @for (tg of tagSuggestions(f); track tg) { <button type="button" class="tag small" (click)="addTag(f, tg)">+ {{ tg }}</button> }
            </div>
          }
          <div class="photos">
            @for (p of f.photos; track p.id) {
              <div class="pv">
                <app-journal-photo [photoId]="p.id" />
                <button type="button" class="rm" (click)="removePhoto(f, p)" [attr.aria-label]="tr('jr.remove_photo')">✕</button>
              </div>
            }
            @for (p of pending(); track p.url; let i = $index) {
              <div class="pv new">
                <img [src]="p.url" alt="" />
                <button type="button" class="rm" (click)="dropPending(i)" [attr.aria-label]="tr('jr.remove_photo')">✕</button>
              </div>
            }
            <label class="addph">
              <input type="file" accept="image/*" multiple (change)="pick($event)" />
              <span aria-hidden="true">＋</span>{{ tr('jr.add_photos') }}
            </label>
          </div>
          @if (progress()) { <p class="muted" role="status">{{ progress() }}</p> }
          @if (formError()) { <p class="err" role="alert">{{ formError() }}</p> }
          <div class="buttons">
            <button class="btn" type="submit" [disabled]="saving()">{{ tr('schedules.speichern') }}</button>
            <button class="btn ghost" type="button" [disabled]="saving()" (click)="cancel()">{{ tr('control.abbrechen') }}</button>
            @if (f.id) {
              @if (confirmDelete()) {
                <button class="link danger" type="button" (click)="remove(f.id)">{{ tr('schedules.wirklich_loeschen') }}</button>
              } @else {
                <button class="link danger" type="button" (click)="confirmDelete.set(true)">{{ tr('schedules.loeschen') }}</button>
              }
            }
          </div>
        </form>
      }
    </ng-template>
  `,
  styles: `
    .intro { max-width: 62ch; margin: 0 0 16px; }
    .bar { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; margin-bottom: 16px; max-width: 820px; }
    .alert { padding: 12px 16px; border-radius: 14px; background: var(--card); border: 1px solid var(--alarm); }
    .filters { display: flex; flex-wrap: wrap; gap: 10px; align-items: end; max-width: 820px; margin-bottom: 10px; }
    .filters .search { flex: 1 1 220px; }
    .filters select { flex: 0 1 220px; }
    .filters .date { flex: 0 1 160px; }
    input, select, textarea { background: transparent; border: 1px solid var(--card-edge); border-radius: 12px; padding: 10px 12px; min-height: 44px;
      color: var(--text); width: 100%; font: inherit; }
    select option { background: var(--deep); }
    textarea { resize: vertical; min-height: 96px; }
    label { display: grid; gap: 4px; font-size: 0.9rem; color: var(--muted); }
    .tagbar { display: flex; flex-wrap: wrap; gap: 6px; max-width: 820px; margin-bottom: 8px; }
    .tag { background: transparent; border: 1px solid var(--card-edge); border-radius: 999px; padding: 4px 12px; min-height: 34px; color: var(--muted); font-size: 0.88rem; }
    .tag small { opacity: 0.7; margin-left: 2px; }
    .tag.on { background: var(--accent); border-color: var(--accent); color: var(--accent-ink); font-weight: 700; }
    .tag.small { min-height: 30px; padding: 2px 10px; font-size: 0.82rem; }
    .month { font-size: 1rem; color: var(--muted); font-weight: 600; margin: 22px 0 10px; text-transform: capitalize; }
    .card { max-width: 820px; margin-bottom: 14px; }
    .entry { border-left: 5px solid var(--cat); display: grid; gap: 8px; }
    .entry.hl { outline: 2px solid var(--accent); outline-offset: 2px; }
    .entry header { display: flex; align-items: center; gap: 10px; min-width: 0; }
    .entry header time { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
    .cat { white-space: nowrap; flex: none; }
    .edit { flex: none; }
    .cat { font-size: 0.78rem; font-weight: 700; letter-spacing: 0.02em; color: var(--cat); border: 1px solid var(--cat); border-radius: 999px; padding: 1px 10px; }
    time { font-size: 0.88rem; }
    .edit { margin-left: auto; }
    .entry h3 { margin: 0; font-size: 1.15rem; }
    .text { margin: 0; white-space: pre-line; overflow-wrap: anywhere; line-height: 1.45; }
    .med { margin: 0; display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: 0.95rem; }
    .thumbs { display: grid; gap: 6px; grid-template-columns: repeat(auto-fill, minmax(120px, 1fr)); }
    .thumbs.single { grid-template-columns: minmax(0, 420px); }
    .thumb { padding: 0; border: 0; border-radius: 10px; overflow: hidden; aspect-ratio: 4 / 3; background: var(--deep); cursor: zoom-in; }
    .thumb app-journal-photo { width: 100%; height: 100%; }
    .entry footer { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
    .by { font-size: 0.85rem; margin-left: auto; }
    .empty { padding: 18px; }
    .more { display: block; margin: 8px 0 0; }
    .focus { margin: 0 0 8px; }
    .editor { display: grid; gap: 12px; }
    .editor h2 { margin: 0; font-size: 1.1rem; }
    .row2 { display: grid; gap: 12px; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); }
    .row3 { display: grid; gap: 12px; grid-template-columns: 2fr 1fr 1fr; }
    @media (max-width: 560px) { .row3 { grid-template-columns: 1fr 1fr; } .row3 label:first-child { grid-column: 1 / -1; } }
    .sugg { margin: -4px 0 0; }
    .photos { display: grid; gap: 8px; grid-template-columns: repeat(auto-fill, minmax(96px, 1fr)); }
    .pv { position: relative; aspect-ratio: 1; border-radius: 10px; overflow: hidden; background: var(--deep); }
    .pv app-journal-photo, .pv img { width: 100%; height: 100%; object-fit: cover; display: block; }
    .pv.new { outline: 2px dashed var(--accent); outline-offset: -2px; }
    .rm { position: absolute; top: 4px; right: 4px; width: 30px; height: 30px; border-radius: 50%; border: 0; background: rgba(0, 0, 0, 0.6); color: #fff; padding: 0; }
    .addph { aspect-ratio: 1; border: 1px dashed var(--card-edge); border-radius: 10px; display: grid; place-content: center; text-align: center; gap: 2px;
      cursor: pointer; color: var(--accent); font-size: 0.82rem; padding: 6px; }
    .addph span { font-size: 1.6rem; line-height: 1; }
    .addph input { position: absolute; width: 1px; height: 1px; opacity: 0; pointer-events: none; }
    .addph:focus-within { outline: 2px solid var(--accent); }
    .err { margin: 0; color: var(--alarm); }
    .buttons { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
    .btn.ghost { background: transparent; color: var(--text); border: 1px solid var(--card-edge); }
    .link { background: none; border: 0; padding: 8px 0; color: var(--accent); min-height: 40px; }
    .link.danger { color: var(--alarm); }
    .lightbox { position: fixed; inset: 0; z-index: 50; background: rgba(0, 0, 0, 0.92); display: grid; grid-template-rows: 1fr auto; padding: 12px; }
    .lightbox .big { --fit: contain; background: transparent; min-height: 0; width: 100%; height: 100%; }
    .lb-bar { display: flex; align-items: center; gap: 10px; justify-content: center; color: #fff; padding: 8px 0 calc(8px + env(safe-area-inset-bottom)); }
    .lb-bar span { flex: 0 1 auto; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .lb-bar button { background: rgba(255, 255, 255, 0.12); border: 0; color: #fff; width: 44px; height: 44px; border-radius: 50%; font-size: 1.3rem; padding: 0; }
  `,
})
export class JournalPage implements OnInit {
  protected readonly tr = t;
  protected readonly userLabel = userLabel;
  protected readonly catLabel = categoryLabel;
  protected readonly catColor = categoryColor;
  protected readonly CUSTOM = CUSTOM;
  private api = inject(ApiService);
  private photos = inject(PhotoCache);
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  session = inject(Session);

  list = signal<JournalList | null>(null);
  entries = signal<JournalEntry[]>([]);
  loading = signal(true);
  error = signal('');
  q = signal('');
  category = signal('');
  tag = signal('');
  from = signal('');
  to = signal('');
  focusId = signal<number | null>(null);

  form = signal<Form | null>(null);
  pending = signal<Pending[]>([]);
  saving = signal(false);
  progress = signal('');
  formError = signal('');
  confirmDelete = signal(false);
  viewer = signal<{ entry: JournalEntry; index: number } | null>(null);
  private searchTimer?: ReturnType<typeof setTimeout>;

  usedCategories = computed(() => this.list()?.categories ?? []);
  filtered = computed(() => !!(this.q() || this.category() || this.tag() || this.from() || this.to()));
  /** Feste Kategorien plus bisher verwendete eigene */
  categoryOptions = computed(() => [...JOURNAL_CATEGORIES, ...this.usedCategories().map((c) => c.key).filter((c) => !isBuiltinCategory(c))]);
  groups = computed(() => {
    const out: { month: string; entries: JournalEntry[] }[] = [];
    for (const e of this.entries()) {
      const m = monthFmt.format(e.t);
      if (out.at(-1)?.month !== m) out.push({ month: m, entries: [] });
      out.at(-1)!.entries.push(e);
    }
    return out;
  });

  constructor() {
    inject(DestroyRef).onDestroy(() => { this.clearPending(); clearTimeout(this.searchTimer); });
  }

  ngOnInit() {
    this.route.queryParamMap.subscribe((p) => {
      const id = Number(p.get('eintrag'));
      this.focusId.set(Number.isInteger(id) && id > 0 ? id : null);
      const tag = p.get('tag');
      if (tag) this.tag.set(tag);
      this.reload();
    });
  }

  when = (ms: number) => whenFmt.format(ms);
  day = (ms: number) => dtf({ day: '2-digit', month: '2-digit' }).format(ms);
  sameTag = (a: string, b: string) => !!b && a.toLocaleLowerCase() === b.toLocaleLowerCase();

  private query(offset = 0): JournalQuery {
    const day = (s: string, end: boolean) => (s ? new Date(s + (end ? 'T23:59:59' : 'T00:00:00')).getTime() : undefined);
    return { q: this.q().trim() || undefined, category: this.category() || undefined, tag: this.tag() || undefined,
      start: day(this.from(), false), end: day(this.to(), true), limit: PAGE, offset };
  }

  reload() {
    const id = this.focusId();
    this.loading.set(true);
    if (id) {
      this.api.journalEntry(id).subscribe({
        next: (e) => { this.entries.set([e]); this.loading.set(false); this.error.set(''); },
        error: () => { this.entries.set([]); this.loading.set(false); this.error.set(tl('jr.not_found')); },
      });
      return;
    }
    this.api.journal(this.query()).subscribe({
      next: (l) => { this.list.set(l); this.entries.set(l.entries); this.loading.set(false); this.error.set(''); },
      error: () => { this.loading.set(false); this.error.set(tl('jr.load_failed')); },
    });
  }

  more() {
    this.loading.set(true);
    this.api.journal(this.query(this.entries().length)).subscribe({
      next: (l) => { this.list.set(l); this.entries.update((e) => [...e, ...l.entries.filter((x) => !e.some((y) => y.id === x.id))]); this.loading.set(false); },
      error: () => { this.loading.set(false); this.error.set(tl('jr.load_failed')); },
    });
  }

  search(v: string) {
    this.q.set(v);
    clearTimeout(this.searchTimer);
    this.searchTimer = setTimeout(() => this.reload(), 300);
  }
  setCategory(c: string) { this.category.set(c); this.reload(); }
  toggleTag(tg: string) {
    this.tag.set(this.sameTag(tg, this.tag()) ? '' : tg);
    if (this.focusId()) { this.clearFocus(); return; }
    this.reload();
  }
  resetFilters() { this.q.set(''); this.category.set(''); this.tag.set(''); this.from.set(''); this.to.set(''); this.reload(); }
  clearFocus() { this.router.navigate([], { queryParams: { tag: this.tag() || null } }); }

  // ------------------------------------------------------------------ Bearbeiten
  create() {
    this.resetForm();
    this.form.set({ when: toLocalInput(new Date()), title: '', text: '', category: this.category() || 'observation', custom: '',
      tags: this.tag(), medication: '', dose: '', days: '', photos: [] });
  }

  edit(e: JournalEntry) {
    this.resetForm();
    this.form.set({ id: e.id, when: toLocalInput(new Date(e.t)), title: e.title, text: e.text, category: e.category, custom: '',
      tags: e.tags.join(', '), medication: e.medication ?? '', dose: e.dose ?? '', days: e.days ? String(e.days) : '', photos: [...e.photos] });
  }

  cancel() { this.resetForm(); this.form.set(null); }

  private resetForm() { this.formError.set(''); this.progress.set(''); this.confirmDelete.set(false); this.clearPending(); }

  tagSuggestions(f: Form): string[] {
    const have = parseTags(f.tags).map((x) => x.toLocaleLowerCase());
    return (this.list()?.tags ?? []).map((x) => x.tag).filter((x) => !have.includes(x.toLocaleLowerCase())).slice(0, 10);
  }

  addTag(f: Form, tg: string) {
    const tags = parseTags(f.tags);
    tags.push(tg);
    this.form.set({ ...f, tags: tags.join(', ') });
  }

  pick(ev: Event) {
    const input = ev.target as HTMLInputElement;
    const files = Array.from(input.files ?? []).filter((f) => f.type.startsWith('image/') || /\.(jpe?g|png|webp|heic|heif|gif)$/i.test(f.name));
    this.pending.update((p) => [...p, ...files.map((file) => ({ file, url: URL.createObjectURL(file) }))]);
    input.value = '';
  }

  dropPending(i: number) {
    this.pending.update((p) => { URL.revokeObjectURL(p[i].url); return p.filter((_, j) => j !== i); });
  }

  private clearPending() {
    for (const p of this.pending()) URL.revokeObjectURL(p.url);
    this.pending.set([]);
  }

  removePhoto(f: Form, p: JournalPhoto) {
    if (!f.id) return;
    this.api.deleteJournalPhoto(f.id, p.id).subscribe({
      next: (e) => { this.photos.forget(p.id); this.form.set({ ...f, photos: e.photos }); this.replace(e); },
      error: (err) => this.formError.set(err.error?.detail ?? tl('schedules.loeschen_fehlgeschlagen')),
    });
  }

  async save() {
    const f = this.form();
    if (!f) return;
    const title = f.title.trim();
    const category = f.category === CUSTOM ? f.custom.trim() : f.category;
    const t = new Date(f.when).getTime();
    if (!title) { this.formError.set(tl('jr.need_title')); return; }
    if (!category) { this.formError.set(tl('jr.need_category')); return; }
    if (!f.when || Number.isNaN(t)) { this.formError.set(tl('water_changes.bitte_einen_gueltigen_zeitpunkt')); return; }
    const days = f.days.trim() ? Number(f.days.trim()) : null;
    if (days !== null && (!Number.isInteger(days) || days < 1 || days > 365)) { this.formError.set(tl('jr.bad_days')); return; }
    const body: JournalDraft = { t, title, text: f.text, category, tags: parseTags(f.tags), medication: f.medication, dose: f.dose, days };
    this.saving.set(true); this.formError.set('');
    let entry: JournalEntry;
    try {
      entry = await firstValueFrom(f.id ? this.api.updateJournal(f.id, body) : this.api.createJournal(body));
    } catch (e) {
      this.saving.set(false);
      this.formError.set(errText(e, tl('schedules.speichern_fehlgeschlagen')));
      return;
    }
    // Fotos nacheinander hochladen (der Server verkleinert sie)
    const files = this.pending();
    const failed: string[] = [];
    for (let i = 0; i < files.length; i++) {
      this.progress.set(tl('jr.uploading', { i: i + 1, n: files.length }));
      try { entry = await firstValueFrom(this.api.addJournalPhoto(entry.id, files[i].file)); }
      catch (e) { failed.push(`${files[i].file.name}: ${errText(e, tl('jr.upload_failed'))}`); }
    }
    this.saving.set(false);
    if (failed.length) {
      // Eintrag ist gespeichert; Formular bleibt offen, damit man es erneut versuchen kann
      this.clearPending();
      this.progress.set('');
      this.form.set({ ...f, id: entry.id, photos: entry.photos });
      this.formError.set(failed.join(' · '));
      this.reload();
      return;
    }
    this.cancel();
    if (!f.id && this.focusId()) this.clearFocus(); else this.reload();
  }

  remove(id: number) {
    this.api.deleteJournal(id).subscribe({
      next: () => { this.cancel(); if (this.focusId()) this.clearFocus(); else this.reload(); },
      error: (e) => this.formError.set(errText(e, tl('schedules.loeschen_fehlgeschlagen'))),
    });
  }

  private replace(e: JournalEntry) { this.entries.update((l) => l.map((x) => (x.id === e.id ? e : x))); }

  // ------------------------------------------------------------------ Fotos ansehen
  openPhoto(entry: JournalEntry, index: number) { this.viewer.set({ entry, index }); }

  step(d: number) {
    const v = this.viewer();
    if (!v) return;
    const n = v.entry.photos.length;
    this.viewer.set({ ...v, index: (v.index + d + n) % n });
  }

  @HostListener('document:keydown', ['$event'])
  onKey(ev: KeyboardEvent) {
    if (!this.viewer()) return;
    if (ev.key === 'Escape') this.viewer.set(null);
    else if (ev.key === 'ArrowLeft') this.step(-1);
    else if (ev.key === 'ArrowRight') this.step(1);
  }
}

function errText(e: unknown, fallback: string): string {
  const err = e as { error?: { detail?: unknown } };
  const d = err?.error?.detail;
  if (typeof d === 'string') return d;
  if (Array.isArray(d) && d[0]?.msg) return String(d[0].msg).replace(/^Value error, /, '');
  return fallback;
}
