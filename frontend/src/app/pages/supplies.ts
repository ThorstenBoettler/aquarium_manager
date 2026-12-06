import { ExportButton } from '../ui/export-button';
import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ApiService, SaltLink, SupplyCategory, SupplyDraft, SupplyItem, SupplyList, SupplyMode } from '../core/api';
import { parseNum, toLocalInput } from '../core/format';
import { dtf, locale, t, tl } from '../core/i18n';
import { ReminderStore } from '../core/reminders';
import { Session } from '../core/session';
import { userLabel } from '../core/user-label';
import { supplyStatus, qty, rangeText } from '../core/supplies';

interface Form {
  id?: number; name: string; category: SupplyCategory; unit: string; quantity: string; pack: string; min: string; warnDays: string;
  mode: SupplyMode; amount: string; interval: string; nextDose: string; expires: string; note: string; enabled: boolean; link: '' | SaltLink;
}
type BookKind = 'refill' | 'use' | 'set';
interface Booking { id: number; kind: BookKind; amount: string; expires: string; note: string }

const CATS: SupplyCategory[] = ['food', 'fertilizer', 'salt', 'other'];
const UNITS = ['g', 'kg', 'ml', 'l', 'Stück', 'Würfel', 'Tabletten', 'Portionen'];
const date = (ms: number) => dtf({ day: '2-digit', month: '2-digit', year: '2-digit' }).format(ms);
const dateTime = (ms: number) => dtf({ weekday: 'short', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }).format(ms);
/** Datum (yyyy-mm-dd) -> Ende dieses Tages in Ortszeit (MHD gilt bis einschließlich dieses Tages). */
const endOfDay = (v: string) => new Date(v + 'T23:59:00').getTime();
const toDateInput = (ms: number) => toLocalInput(new Date(ms)).slice(0, 10);

@Component({
  selector: 'app-supplies',
  imports: [ExportButton, FormsModule, NgTemplateOutlet],
  template: `
    <h1>{{ tr('sup.title') }}</h1>
    <p class="muted intro">{{ tr('sup.intro') }}</p>
    <div class="export-row">
      <app-export-button path="supplies/stock" [label]="tr('export.bestand')" />
      <app-export-button path="supplies" [label]="tr('export.buchungen')" />
    </div>
    @if (error()) { <p class="alert" role="alert">{{ error() }}</p> }

    @if (shopping().length) {
      <section class="card shop" [attr.aria-label]="tr('sup.shopping')">
        <h2>{{ tr('sup.shopping') }}</h2>
        <ul>
          @for (x of shopping(); track x.id) {
            <li><a [href]="'#sup-' + x.id" (click)="jump($event, x.id)">{{ x.name }}</a> <span class="muted">{{ status(x).text }}</span></li>
          }
        </ul>
      </section>
    }

    @for (cat of groups(); track cat.key) {
      <h2 class="cat">{{ tr('sup.cat.' + cat.key) }}</h2>
      @for (x of cat.items; track x.id) {
        <article class="card item" [id]="'sup-' + x.id" [class.off]="!x.enabled" [attr.data-state]="status(x).level">
          <div class="head">
            <strong class="name">{{ x.name }}</strong>
            @if (status(x).badge; as b) { <span class="pill">{{ b }}</span> }
          </div>
          <div class="amount">
            <span class="big">{{ qty(x.quantity) }} <small>{{ x.unit }}</small></span>
            <span class="range">{{ rangeText(x) }}</span>
          </div>
          @if (level(x); as l) {
            <div class="bar" role="meter" [attr.aria-valuenow]="x.quantity" aria-valuemin="0" [attr.aria-valuemax]="l.ref" [attr.aria-label]="x.name">
              <span [style.width.%]="l.pct"></span>
              @if (l.minPct !== null) { <i [style.left.%]="l.minPct" [title]="tr('sup.min_mark')"></i> }
            </div>
          }
          <p class="muted small info">{{ infoText(x) }}</p>

          @if (session.canEdit()) {
            <div class="actions">
              <button class="btn" type="button" (click)="book(x, 'refill')">{{ tr('sup.refill') }}</button>
              <button class="btn ghost" type="button" (click)="book(x, 'use')">{{ tr('sup.use') }}</button>
              <button class="link" type="button" (click)="book(x, 'set')">{{ tr('sup.correct') }}</button>
              <button class="link" type="button" (click)="edit(x)">{{ tr('schedules.bearbeiten') }}</button>
            </div>
          }

          @if (booking()?.id === x.id) {
            @if (booking(); as b) {
              <form class="editor booking" (ngSubmit)="saveBooking(x)">
                <label>{{ tr(b.kind === 'set' ? 'sup.new_quantity' : b.kind === 'refill' ? 'sup.refill_amount' : 'sup.use_amount', { u: x.unit }) }}
                  <input name="amt" inputmode="decimal" [(ngModel)]="b.amount" autocomplete="off" />
                </label>
                @if (b.kind === 'refill') {
                  <label>{{ tr('sup.new_expires') }} <input name="exp" type="date" [(ngModel)]="b.expires" /></label>
                }
                <label>{{ tr('water_changes.notiz') }} <input name="note" [(ngModel)]="b.note" maxlength="200" /></label>
                @if (formError()) { <p class="err" role="alert">{{ formError() }}</p> }
                <div class="buttons">
                  <button class="btn" type="submit" [disabled]="saving()">{{ tr('schedules.speichern') }}</button>
                  <button class="btn ghost" type="button" (click)="booking.set(null)">{{ tr('control.abbrechen') }}</button>
                </div>
              </form>
            }
          }

          @if (form()?.id === x.id) {
            @if (form(); as f) {
              <form class="editor" (ngSubmit)="save()">
                <ng-container *ngTemplateOutlet="fields; context: { f: f }" />
              </form>
            }
          }
        </article>
      }
    } @empty {
      @if (!loading()) { <p class="muted">{{ tr('sup.empty') }}</p> }
    }

    @if (session.canEdit() && !form()) {
      <button class="btn add" type="button" (click)="create()">{{ tr('sup.add') }}</button>
    }
    @if (form(); as f) {
      @if (!f.id) {
        <form class="card editor" (ngSubmit)="save()">
          <h2>{{ tr('sup.add') }}</h2>
          <ng-container *ngTemplateOutlet="fields; context: { f: f }" />
        </form>
      }
    }

    <ng-template #fields let-f="f">
      <label>{{ tr('schedules.name') }} <input name="name" [(ngModel)]="f.name" maxlength="80" required [placeholder]="tr('sup.example')" /></label>
      <div class="row">
        <label>{{ tr('sup.category') }}
          <select name="cat" [(ngModel)]="f.category">
            @for (c of cats; track c) { <option [value]="c">{{ tr('sup.cat.' + c) }}</option> }
          </select>
        </label>
        <label>{{ tr('sup.unit') }} <input name="unit" [(ngModel)]="f.unit" maxlength="20" list="sup-units" /></label>
      </div>
      <datalist id="sup-units">@for (u of units; track u) { <option [value]="u"></option> }</datalist>
      <div class="row">
        @if (!f.id) { <label>{{ tr('sup.stock_now') }} <input name="qty" inputmode="decimal" [(ngModel)]="f.quantity" /></label> }
        <label>{{ tr('sup.pack') }} <input name="pack" inputmode="decimal" [(ngModel)]="f.pack" [placeholder]="tr('sup.optional')" /></label>
      </div>

      <fieldset>
        <legend>{{ tr('sup.consumption') }}</legend>
        <select name="mode" [(ngModel)]="f.mode" [attr.aria-label]="tr('sup.consumption')">
          <option value="manual">{{ tr('sup.mode.manual') }}</option>
          <option value="dose">{{ tr('sup.mode.dose') }}</option>
          @if (feedingAvailable() || f.mode === 'feeding') { <option value="feeding">{{ tr('sup.mode.feeding') }}</option> }
          <option value="waterchange">{{ tr('sup.mode.waterchange') }}</option>
        </select>
        @switch (f.mode) {
          @case ('dose') {
            <div class="row">
              <label>{{ tr('sup.amount_dose', { u: f.unit }) }} <input name="amount" inputmode="decimal" [(ngModel)]="f.amount" /></label>
              <label>{{ tr('sup.every_days') }} <input name="iv" inputmode="numeric" [(ngModel)]="f.interval" /></label>
            </div>
            <label>{{ tr('sup.next_dose') }} <input name="nd" type="datetime-local" [(ngModel)]="f.nextDose" /></label>
            <p class="muted small">{{ tr('sup.dose_hint') }}</p>
          }
          @case ('feeding') {
            <label>{{ tr('sup.amount_feeding', { u: f.unit }) }} <input name="amount" inputmode="decimal" [(ngModel)]="f.amount" /></label>
            <p class="muted small">{{ tr('sup.feeding_hint') }}</p>
          }
          @case ('waterchange') {
            <label>{{ tr('sup.wc_source') }}
              <select name="link" [(ngModel)]="f.link">
                <option value="">{{ tr('sup.wc_per_liter') }}</option>
                @for (s of saltChoices(f.link); track s.key) { <option [value]="s.key">{{ tr('sup.wc_salt', { name: s.name }) }}</option> }
              </select>
            </label>
            @if (!f.link) { <label>{{ tr('sup.amount_liter', { u: f.unit }) }} <input name="amount" inputmode="decimal" [(ngModel)]="f.amount" /></label> }
            <p class="muted small">{{ tr(f.link ? 'sup.wc_salt_hint' : 'sup.wc_hint') }}</p>
            @if (!salts().length && !f.link) { <p class="muted small">{{ tr('sup.wc_no_salt') }}</p> }
          }
          @default { <p class="muted small">{{ tr('sup.manual_hint') }}</p> }
        }
      </fieldset>

      <fieldset>
        <legend>{{ tr('sup.warn') }}</legend>
        <div class="row">
          <label>{{ tr('sup.min', { u: f.unit }) }} <input name="min" inputmode="decimal" [(ngModel)]="f.min" [placeholder]="tr('sup.optional')" /></label>
          <label>{{ tr('sup.warn_days') }} <input name="wd" inputmode="numeric" [(ngModel)]="f.warnDays" [placeholder]="tr('sup.optional')" /></label>
        </div>
        <label>{{ tr('sup.expires') }} <input name="exp" type="date" [(ngModel)]="f.expires" /></label>
      </fieldset>
      <label>{{ tr('water_changes.notiz') }} <input name="note" [(ngModel)]="f.note" maxlength="200" /></label>
      @if (f.id) { <label class="check"><input type="checkbox" name="en" [(ngModel)]="f.enabled" /> {{ tr('sup.active') }}</label> }
      @if (formError()) { <p class="err" role="alert">{{ formError() }}</p> }
      <div class="buttons">
        <button class="btn" type="submit" [disabled]="saving()">{{ tr('schedules.speichern') }}</button>
        <button class="btn ghost" type="button" (click)="form.set(null)">{{ tr('control.abbrechen') }}</button>
        @if (f.id) {
          @if (confirmDelete()) {
            <button class="link danger" type="button" (click)="remove(f.id)">{{ tr('settings.wirklich_entfernen') }}</button>
          } @else {
            <button class="link danger" type="button" (click)="confirmDelete.set(true)">{{ tr('schedules.entfernen') }}</button>
          }
        }
      </div>
      @if (f.id && itemById(f.id); as x) {
        @if (x.log.length) {
          <div class="log">
            <strong class="small">{{ tr('sup.history') }}</strong>
            @for (e of x.log; track e.id) {
              <div class="logrow">
                <span>{{ date(e.t) }} · {{ tr('sup.kind.' + e.kind) }} {{ signed(e.amount) }} {{ x.unit }}@if (e.user) { · {{ userLabel(e.user, e.user_deleted) }} }@if (e.note) { · {{ e.note }} }</span>
                <button type="button" class="link danger" (click)="undo(x, e.id)">{{ tr('sup.undo') }}</button>
              </div>
            }
          </div>
        }
      }
    </ng-template>
  `,
  styles: `
    .intro { max-width: 62ch; margin: 0 0 16px; }
    .alert { padding: 12px 16px; border-radius: 14px; background: var(--card); border: 1px solid var(--alarm); }
    .card { max-width: 760px; margin-bottom: 12px; }
    h2.cat { font-size: 1rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.06em; margin: 22px 0 10px; }
    .shop { border-color: var(--warn); }
    .shop h2 { font-size: 1.05rem; margin: 0 0 8px; }
    .shop ul { margin: 0; padding: 0; list-style: none; display: grid; gap: 6px; }
    .shop li { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 10px; }
    .shop a { color: var(--text); font-weight: 600; }
    .head { display: flex; justify-content: space-between; align-items: center; gap: 10px; }
    .name { font-size: 1.05rem; min-width: 0; overflow-wrap: anywhere; }
    .pill { flex: none; font-size: 0.78rem; font-weight: 700; padding: 3px 10px; border-radius: 999px; border: 1px solid currentColor; }
    .item[data-state='warn'] .pill { color: var(--warn); }
    .item[data-state='alarm'] .pill { color: var(--alarm); }
    .amount { display: flex; align-items: baseline; justify-content: space-between; gap: 6px 12px; flex-wrap: wrap; margin: 8px 0 6px; }
    .big { font-family: var(--font-display); font-weight: 700; font-size: 1.6rem; }
    .big small { font-size: 0.95rem; font-weight: 500; color: var(--muted); }
    .range { color: var(--muted); }
    .item[data-state='warn'] .range { color: var(--warn); font-weight: 500; }
    .item[data-state='alarm'] .range { color: var(--alarm); font-weight: 500; }
    .bar { position: relative; height: 8px; border-radius: 4px; background: var(--card-edge); overflow: hidden; }
    .bar span { position: absolute; inset: 0 auto 0 0; background: var(--accent); border-radius: 4px; }
    .item[data-state='warn'] .bar span { background: var(--warn); }
    .item[data-state='alarm'] .bar span { background: var(--alarm); }
    .bar i { position: absolute; top: 0; bottom: 0; width: 2px; background: var(--text); opacity: 0.55; }
    .item.off { opacity: 0.55; }
    .info { margin: 8px 0 0; }
    .small { font-size: 0.85rem; }
    .actions { display: flex; gap: 8px 14px; align-items: center; flex-wrap: wrap; margin-top: 12px; }
    .actions .btn { flex: 1 1 0; max-width: 180px; }
    .editor { display: grid; gap: 12px; margin-top: 14px; }
    .editor h2 { font-size: 1.1rem; margin: 0; }
    .booking { padding-top: 12px; border-top: 1px solid var(--card-edge); }
    .row { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
    fieldset { border: 1px solid var(--card-edge); border-radius: 14px; padding: 10px 12px 12px; margin: 0; display: grid; gap: 10px; min-width: 0; }
    legend { padding: 0 6px; color: var(--text); font-weight: 600; font-size: 0.92rem; }
    fieldset p { margin: 0; }
    label { display: grid; gap: 4px; font-size: 0.9rem; color: var(--muted); min-width: 0; }
    label.check { display: flex; align-items: center; gap: 10px; color: var(--text); }
    input, select { background: transparent; border: 1px solid var(--card-edge); border-radius: 12px; padding: 10px 12px; min-height: 46px; color: var(--text); width: 100%; font: inherit; }
    select option { background: var(--abyss); color: var(--text); }
    input[type='checkbox'] { width: 22px; min-height: 22px; height: 22px; accent-color: var(--accent); }
    .err { margin: 0; color: var(--alarm); }
    .buttons { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
    .btn.ghost { background: transparent; color: var(--text); border: 1px solid var(--card-edge); }
    .add { background: transparent; color: var(--accent); border: 1px solid var(--accent); margin-top: 8px; }
    .link { background: none; border: 0; padding: 8px 0; color: var(--accent); min-height: 40px; }
    .link.danger { color: var(--alarm); }
    .log { display: grid; gap: 2px; }
    .logrow { display: flex; justify-content: space-between; align-items: center; gap: 12px; font-size: 0.9rem; }
    @media (max-width: 480px) {
      .row { grid-template-columns: 1fr; }
      .actions .btn { max-width: none; }
    }
  `,
})
export class SuppliesPage implements OnInit {
  protected readonly tr = t;
  protected readonly userLabel = userLabel;
  protected readonly qty = qty;
  protected readonly rangeText = rangeText;
  protected readonly date = date;
  protected readonly cats = CATS;
  protected readonly units = UNITS;
  private api = inject(ApiService);
  session = inject(Session);
  private reminderStore = inject(ReminderStore);
  items = signal<SupplyItem[]>([]);
  feedingAvailable = signal(false);
  salts = signal<SupplyList['salts']>([]);
  form = signal<Form | null>(null);
  booking = signal<Booking | null>(null);
  error = signal('');
  formError = signal('');
  saving = signal(false);
  loading = signal(true);
  confirmDelete = signal(false);

  groups = computed(() => CATS.map((key) => ({ key, items: this.items().filter((i) => i.category === key) })).filter((g) => g.items.length));
  shopping = computed(() => this.items().filter((i) => i.enabled && (i.state !== 'ok' || i.expiry)));

  ngOnInit() { this.load(); }

  load() {
    this.reminderStore.load();
    this.api.supplies().subscribe({
      next: (r) => { this.items.set(r.items); this.feedingAvailable.set(r.feeding_available); this.salts.set(r.salts ?? []); this.loading.set(false); },
      error: () => { this.loading.set(false); this.error.set(tl('sup.load_failed')); },
    });
  }

  /** Salze aus dem Salzrechner; ein bereits verknüpftes, inzwischen nicht mehr eingerichtetes Salz bleibt wählbar. */
  saltChoices(cur: '' | SaltLink) {
    const list = this.salts();
    return cur && !list.some((s) => s.key === cur) ? [...list, { key: cur, name: cur === 'salt' ? 'Salz 1' : 'Salz 2' }] : list;
  }

  itemById(id: number) { return this.items().find((i) => i.id === id); }
  status(x: Pick<SupplyItem, 'state' | 'expiry' | 'quantity' | 'unit' | 'days_left'> & { enabled?: boolean }) { return supplyStatus(x); }

  level(x: SupplyItem) {
    const ref = Math.max(x.pack_size ?? 0, x.quantity, x.min_quantity ?? 0);
    if (ref <= 0) return null;
    return { ref, pct: Math.min(100, (x.quantity / ref) * 100), minPct: x.min_quantity ? Math.min(100, (x.min_quantity / ref) * 100) : null };
  }

  infoText(x: SupplyItem) {
    const parts: string[] = [];
    if (!x.enabled) parts.push(tl('sup.inactive'));
    else if (x.mode === 'feeding' && x.amount) parts.push(tl('sup.info_feeding', { a: qty(x.amount), u: x.unit }));
    else if (x.mode === 'dose' && x.amount) {
      parts.push(tl('sup.info_dose', { a: qty(x.amount), u: x.unit, n: x.interval_days }));
      if (x.next_dose) parts.push(tl('sup.info_next', { t: dateTime(x.next_dose) }));
    } else if (x.mode === 'waterchange') {
      const salt = x.salt_link ? this.salts().find((s) => s.key === x.salt_link)?.name ?? x.salt_link : '';
      parts.push(salt ? tl('sup.info_wc_salt', { name: salt }) : tl('sup.info_wc', { a: qty(x.amount ?? 0), u: x.unit }));
    } else parts.push(tl('sup.info_manual'));
    if (x.min_quantity !== null) parts.push(tl('sup.info_min', { a: qty(x.min_quantity), u: x.unit }));
    if (x.warn_days !== null) parts.push(tl('sup.info_warn_days', { n: x.warn_days }));
    if (x.expires) parts.push(tl('sup.info_expires', { d: date(x.expires) }));
    if (x.last_refill) parts.push(tl('sup.info_refill', { d: date(x.last_refill) }));
    if (x.note) parts.push(x.note);
    return parts.join(' · ');
  }

  signed(n: number) { return (n > 0 ? '+' : n < 0 ? '−' : '') + qty(Math.abs(n)); }

  jump(ev: Event, id: number) {
    ev.preventDefault();
    document.getElementById('sup-' + id)?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }

  // ------------------------------------------------------------ Buchen
  book(x: SupplyItem, kind: BookKind) {
    this.formError.set(''); this.form.set(null);
    const cur = this.booking();
    if (cur?.id === x.id && cur.kind === kind) { this.booking.set(null); return; }
    const amount = kind === 'refill' ? x.pack_size : kind === 'use' ? x.amount : x.quantity;
    this.booking.set({ id: x.id, kind, amount: amount ? String(amount).replace('.', locale().startsWith('de') ? ',' : '.') : '', expires: '', note: '' });
  }

  saveBooking(x: SupplyItem) {
    const b = this.booking();
    if (!b) return;
    const n = parseNum(b.amount);
    if (n === null || n < 0 || (b.kind !== 'set' && n === 0) || n > 1_000_000) { this.formError.set(tl('sup.bad_amount')); return; }
    const body = b.kind === 'set' ? { quantity: n, note: b.note.trim() }
      : { amount: n, note: b.note.trim(), expires: b.kind === 'refill' && b.expires ? endOfDay(b.expires) : null };
    this.saving.set(true);
    this.api.supplyBook(x.id, b.kind, body).subscribe({
      next: (it) => { this.saving.set(false); this.booking.set(null); this.replace(it); },
      error: (e) => { this.saving.set(false); this.formError.set(this.errText(e)); },
    });
  }

  undo(x: SupplyItem, logId: number) {
    this.api.undoSupplyLog(x.id, logId).subscribe({ next: (it) => this.replace(it), error: () => this.formError.set(tl('schedules.loeschen_fehlgeschlagen')) });
  }

  private replace(it: SupplyItem) {
    this.items.update((list) => list.map((i) => (i.id === it.id ? it : i)));
    this.reminderStore.load();
  }

  // ------------------------------------------------------------ Anlegen / Bearbeiten
  create() {
    this.formError.set(''); this.confirmDelete.set(false); this.booking.set(null);
    this.form.set({ name: '', category: 'food', unit: 'g', quantity: '', pack: '', min: '', warnDays: '14', mode: 'manual', amount: '', interval: '1',
      nextDose: '', expires: '', note: '', enabled: true, link: '' });
  }

  edit(x: SupplyItem) {
    this.formError.set(''); this.confirmDelete.set(false); this.booking.set(null);
    const s = (n: number | null) => (n === null ? '' : String(n));
    this.form.set(this.form()?.id === x.id ? null : {
      id: x.id, name: x.name, category: x.category, unit: x.unit, quantity: '', pack: s(x.pack_size), min: s(x.min_quantity), warnDays: s(x.warn_days),
      mode: x.mode, amount: s(x.amount), interval: String(x.interval_days), nextDose: x.next_dose ? toLocalInput(new Date(x.next_dose)) : '',
      expires: x.expires ? toDateInput(x.expires) : '', note: x.note, enabled: x.enabled, link: x.salt_link ?? '',
    });
  }

  save() {
    const f = this.form();
    if (!f) return;
    const err = (k: string) => { this.formError.set(tl(k)); };
    if (!f.name.trim()) return err('schedules.bitte_einen_namen_eingeben');
    const opt = (v: string) => (v.trim() ? parseNum(v) : null);
    const pack = opt(f.pack), min = opt(f.min), warn = opt(f.warnDays), quantity = opt(f.quantity), amount = opt(f.amount), iv = parseNum(f.interval);
    if ((f.pack.trim() && (pack === null || pack <= 0)) || (f.min.trim() && (min === null || min < 0)) || (f.quantity.trim() && (quantity === null || quantity < 0))) {
      return err('sup.bad_amount');
    }
    if (f.warnDays.trim() && (warn === null || !Number.isInteger(warn) || warn < 1 || warn > 365)) return err('sup.bad_warn_days');
    const link = f.mode === 'waterchange' && f.link ? f.link : null;
    if (f.mode !== 'manual' && !link && (amount === null || amount <= 0)) return err('sup.need_amount');
    if (f.mode === 'dose' && (iv === null || !Number.isInteger(iv) || iv < 1 || iv > 365)) return err('sup.bad_interval');
    const next = f.mode === 'dose' && f.nextDose ? new Date(f.nextDose).getTime() : null;
    const body: SupplyDraft = {
      name: f.name.trim(), category: f.category, unit: f.unit.trim(), pack_size: pack, min_quantity: min, warn_days: warn,
      mode: f.mode, amount: link ? null : amount, salt_link: link, interval_days: f.mode === 'dose' ? iv! : 1, next_dose: next,
      expires: f.expires ? endOfDay(f.expires) : null, note: f.note.trim(), enabled: f.enabled,
    };
    if (!f.id) body.quantity = quantity;
    this.saving.set(true);
    (f.id ? this.api.updateSupply(f.id, body) : this.api.createSupply(body)).subscribe({
      next: () => { this.saving.set(false); this.form.set(null); this.load(); },
      error: (e) => { this.saving.set(false); this.formError.set(this.errText(e)); },
    });
  }

  remove(id: number) {
    this.api.deleteSupply(id).subscribe({ next: () => { this.form.set(null); this.load(); }, error: () => this.formError.set(tl('water_params.entfernen_fehlgeschlagen')) });
  }

  private errText(e: { error?: { detail?: unknown } }) {
    const d = e.error?.detail;
    if (Array.isArray(d)) return String(d[0]?.msg ?? '').replace(/^Value error, /, '') || tl('schedules.speichern_fehlgeschlagen');
    return typeof d === 'string' ? d : tl('schedules.speichern_fehlgeschlagen');
  }
}
