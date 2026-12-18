import { ExportButton } from '../ui/export-button';
import { ViewOnly } from '../ui/view-only';
import { Component, DestroyRef, OnInit, inject, signal } from '@angular/core';
import { dtf, t, tl } from '../core/i18n';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { ApiService, SaltPlan, SupplyItem, WaterChange, WaterChanges, fmt, fmtEur } from '../core/api';
import { qty, waterChangeAmount } from '../core/supplies';
import { ago, parseNum, remText, toLocalInput } from '../core/format';
import { ControlStore } from '../core/controls';
import { ReminderStore } from '../core/reminders';
import { userLabel } from '../core/user-label';

const dt: { format(d: Date | number): string } = { format: (d) => dtf({ weekday: 'short', day: '2-digit', month: '2-digit', year: '2-digit', hour: '2-digit', minute: '2-digit' }).format(d) };

import { Session } from '../core/session';
import { modeText } from '../core/modes';
@Component({
  selector: 'app-water-changes',
  imports: [ExportButton, FormsModule, RouterLink, ViewOnly],
  template: `
    @if (error()) { <p class="alert" role="alert">{{ error() }}</p> }

    @if (store.data()?.waterchange; as wc) {
      <section class="card mode" [class.active]="wc.active">
        <h2>{{ tr('settings.wasserwechsel_modus') }}</h2>
        @if (wc.active) {
          <p class="running">{{ tr('water_changes.laeuft_seit', {p0: (elapsed(wc.since))}) }}</p>
          <p class="muted small">{{ tr('water_changes.der_modus_endet_nicht') }}</p>
          @if (modeText(store.data()!, 'waterchange'); as m) { <p class="muted small">{{ tr('modes.until_end', { text: m }) }}</p> }
          @if (session.canEdit()) { <button class="btn stop" type="button" [disabled]="store.busy().has('waterchange')" (click)="store.waterchange(false)">{{ tr('water_changes.wasserwechsel_beenden') }}</button> } @else { <app-view-only /> }
        } @else {
          <p class="muted small">{{ tr('water_changes.startet_den_wasserwechsel_modus') }}</p>
          @if (modeText(store.data()!, 'waterchange'); as m) { <p class="muted small modes">{{ m }}</p> }
          @if (session.canEdit()) { <button class="btn" type="button" [disabled]="store.busy().has('waterchange') || wc.active === null" (click)="store.waterchange(true)">{{ tr('water_changes.wasserwechsel_starten') }}</button> } @else { <app-view-only /> }
        }
        @if (store.error()) { <p class="err" role="alert">{{ store.error() }}</p> }
      </section>
    }

    @if (data(); as d) {
      <section class="card status" [attr.data-state]="d.reminder?.state">
        @if (d.changes[0]; as last) {
          <strong>{{ tr('water_changes.letzter_wasserwechsel', {p0: (ago(last.t))}) }}</strong>
          <span class="muted">{{ amount(last) }}</span>
        } @else {
          <strong>{{ tr('water_changes.noch_kein_wasserwechsel_eingetragen') }}</strong>
        }
        @if (rem(); as r) { <span class="rem">{{ r }}</span> }
      </section>

      @if (session.canEdit()) {
      <form class="card form" (ngSubmit)="save()">
        <h2>{{ tr('water_changes.wasserwechsel_eintragen') }}</h2>
        <label class="when">{{ tr('water_changes.zeitpunkt') }} <input type="datetime-local" name="when" [(ngModel)]="time" /></label>
        <div class="row">
          <label>{{ tr('water_changes.menge_liter') }} <input inputmode="decimal" name="liters" autocomplete="off" [ngModel]="liters()" (ngModelChange)="onLiters($event, d.volume_l)" /></label>
          <label>{{ tr('water_changes.anteil') }} <input inputmode="decimal" name="percent" autocomplete="off" [ngModel]="percent()" (ngModelChange)="onPercent($event, d.volume_l)" /></label>
        </div>
        @let fl = formLiters(d.volume_l);
        @if (fl) {
          @if (d.price_per_m3 !== null) {
            <p class="cost">{{ tr('water_changes.wasserkosten_dieses_wechsels_ca', {p0: (eur(fl / 1000 * d.price_per_m3))}) }} <span class="muted">{{ tr('water_changes.l_bei_pro_m', {p0: (fmtN(fl, 0)), p1: (eur(d.price_per_m3))}) }}</span></p>
          } @else {
            <p class="muted small">{{ tr('water_changes.fuer_die_wasserkosten_den') }}</p>
          }
        }
        @if (d.volume_l) { <p class="muted small">{{ tr('water_changes.beckeninhalt_l_liter_und', {p0: (fmtN(d.volume_l, 0))}) }}</p> }
        @if (wcRows().length) {
          <fieldset class="supplies">
            <legend>{{ tr('wc.supplies') }}</legend>
            @for (r of wcRows(); track r.id) {
              <div class="srow">
                <label class="check"><input type="checkbox" [name]="'su' + r.id" [ngModel]="r.use" (ngModelChange)="setRow(r.id, { use: $event })" /> {{ r.name }}</label>
                <span class="amt"><input inputmode="decimal" [name]="'sa' + r.id" autocomplete="off" [attr.aria-label]="tr('wc.amount_of', { name: r.name })"
                  [ngModel]="r.amount" (ngModelChange)="setRow(r.id, { amount: $event, touched: true, use: true })" [disabled]="!r.use" [placeholder]="r.hint" /> {{ r.unit }}</span>
              </div>
            }
            <p class="muted small">{{ tr('wc.supplies_hint') }} <a routerLink="/vorrat">{{ tr('nav.supplies') }}</a></p>
          </fieldset>
        }
        <label>{{ tr('water_changes.notiz') }} <input name="note" maxlength="200" [(ngModel)]="note" [placeholder]="tr('water_changes.z_b_wasseraufbereiter_verwendet')" /></label>
        @if (formError()) { <p class="err" role="alert">{{ formError() }}</p> }
        <button class="btn" type="submit" [disabled]="saving()">{{ tr('schedules.speichern') }}</button>
      </form>
      }

      <section class="card salt">
        <h2>{{ tr('water_changes.mineralsalz_berechnen') }}</h2>
        <p class="muted small">{{ tr('water_changes.berechnet_wie_viel_salz') }}</p>
        <div class="fields">
          <label>{{ tr('water_changes.kh_vor_dem_wechsel') }} <input type="number" step="any" inputmode="decimal" name="khb" [ngModel]="khBefore()" (ngModelChange)="khBefore.set($event); calcSoon()" /></label>
          <label>{{ tr('water_changes.ziel_kh') }} <input type="number" step="any" inputmode="decimal" name="kht" [placeholder]="tr('water_changes.wie_vorher')" [ngModel]="khTarget()" (ngModelChange)="khTarget.set($event); calcSoon()" /></label>
          <label>{{ tr('water_changes.gh_vor_dem_wechsel') }} <input type="number" step="any" inputmode="decimal" name="ghb" [ngModel]="ghBefore()" (ngModelChange)="ghBefore.set($event); calcSoon()" /></label>
          <label>{{ tr('water_changes.ziel_gh') }} <input type="number" step="any" inputmode="decimal" name="ght" [placeholder]="tr('water_changes.wie_vorher')" [ngModel]="ghTarget()" (ngModelChange)="ghTarget.set($event); calcSoon()" /></label>
        </div>
        @if (saltError()) { <p class="err" role="alert">{{ saltError() }}</p> }
        @if (plan(); as p) {
          @if (!p.ready) {
            <p class="miss">{{ tr('water_changes.zum_berechnen_fehlt_noch', {p0: (p.missing.join(', '))}) }} <a routerLink="/einstellungen">{{ tr('control.einstellungen') }}</a></p>
          } @else {
            <div class="results">
              @if (p.kh; as k) {
                <div class="res main">
                  <span class="muted">{{ tr('water_changes.fuer_das_kh_ziel', {p0: (fmtN(k.target, 1))}) }}</span>
                  <strong>{{ fmtN(k.grams, 1) }} g</strong>
                  <span class="muted">{{ tr('water_changes.kh_nach_dem_wechsel', {p0: (fmtN(k.after_water, 1)), p1: (fmtN(k.after_salt, 1)), p2: (k.gh_after !== undefined ? ' · GH danach ≈ ' + fmtN(k.gh_after, 1) : '')}) }}</span>
                </div>
              }
              @if (p.gh; as g) {
                <div class="res">
                  <span class="muted">{{ tr('water_changes.fuer_das_gh_ziel', {p0: (fmtN(g.target, 1))}) }}</span>
                  <strong>{{ fmtN(g.grams, 1) }} g</strong>
                  <span class="muted">{{ tr('water_changes.gh_nach_dem_wechsel', {p0: (fmtN(g.after_water, 1)), p1: (fmtN(g.after_salt, 1)), p2: (g.kh_after !== undefined ? ' · KH danach ≈ ' + fmtN(g.kh_after, 1) : '')}) }}</span>
                </div>
              }
            </div>
            @if (p.combo; as c) {
              <div class="res combo">
                <span class="muted">{{ tr('salt.combo_title') }}</span>
                <strong>{{ c.salt1.name }}: {{ fmtN(c.salt1.grams, 1) }} g · {{ c.salt2.name }}: {{ fmtN(c.salt2.grams, 1) }} g</strong>
                <span class="muted">{{ tr('salt.combo_after', {kh: (fmtN(c.kh_after, 1)), gh: (fmtN(c.gh_after, 1))}) }}</span>
                @if (!c.exact) { <span class="warn small">{{ tr('salt.combo_inexact') }}</span> }
                @else { <span class="muted small">{{ tr('salt.combo_hint') }}</span> }
              </div>
            }
            <p class="muted small">{{ tr('water_changes.becken_l_wechsel_l', {p0: (p.product), p1: (fmtN(p.volume_l ?? 0, 0)), p2: (fmtN(p.change_l ?? 0, 0))}) }}</p>
          }
        }
      </section>

      <section class="card">
        <h2>{{ tr('water_changes.erinnerung') }}</h2>
        <div class="interval">
          <label>{{ tr('water_changes.wasserwechsel_alle_tage') }} <input inputmode="numeric" name="iv" [(ngModel)]="interval" [disabled]="!session.canEdit()" /></label>
          @if (session.canEdit()) { <button class="btn ghost" type="button" (click)="saveInterval()">{{ tr('water_changes.uebernehmen') }}</button> }
        </div>
      </section>

      <section class="card">
        <div class="export-head"><h2>{{ tr('water_changes.verlauf') }}</h2><app-export-button path="water-changes" /></div>
        @if (d.changes.length === 0) { <p class="muted">{{ tr('water_changes.noch_keine_eintraege') }}</p> }
        <ul>
          @for (c of d.changes; track c.id) {
            <li [class.hl]="focusId() === c.id" [attr.id]="'wechsel-' + c.id">
              <div class="txt">
                <strong>{{ dt(c.t) }}</strong>
                <span class="muted">{{ amount(c) }}{{ c.cost !== null ? ' · ' + eur(c.cost) : '' }}{{ c.note ? ' · ' + c.note : '' }}{{ c.user ? ' · ' + userLabel(c.user, c.user_deleted) : '' }}</span>
                @if (c.supplies?.length) { <span class="muted small">{{ suppliesText(c) }}</span> }
              </div>
              @if (!session.canEdit()) {
              } @else if (deleting() === c.id) {
                <button type="button" class="link danger" (click)="remove(c)">{{ tr('schedules.wirklich_loeschen') }}</button>
              } @else {
                <button type="button" class="link" (click)="deleting.set(c.id)">{{ tr('schedules.loeschen') }}</button>
              }
            </li>
          }
        </ul>
      </section>
    }
  `,
  styles: `
    h2 { font-size: 1.1rem; margin-bottom: 12px; }
    .alert { padding: 12px 16px; border-radius: 14px; background: var(--card); border: 1px solid var(--alarm); }
    .card { margin-bottom: 18px; max-width: 760px; }
    .mode h2 { margin-bottom: 6px; }
    .mode.active { border-color: var(--accent); }
    .mode p { margin: 4px 0 12px; }
    .running { font-family: var(--font-display); font-size: 1.5rem; font-weight: 700; color: var(--accent); }
    .btn.stop { background: transparent; color: var(--text); border: 1px solid var(--card-edge); }
    .combo { margin-top: 12px; display: grid; gap: 2px; }
    .combo .warn { color: var(--warn); }
    .salt .small { margin: 0 0 12px; }
    .cost { margin: 0; font-size: 0.92rem; color: var(--accent); }
    .salt .fields { display: grid; gap: 12px; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); }
    .miss { margin: 12px 0 0; color: var(--warn); }
    .miss a { color: var(--accent); }
    .results { display: grid; gap: 12px; margin-top: 14px; }
    .res { display: grid; gap: 2px; padding: 12px 14px; border-radius: 14px; border: 1px solid var(--card-edge); }
    .res.main { border-color: var(--accent); }
    .res strong { font-family: var(--font-display); font-size: 1.8rem; letter-spacing: -0.02em; }
    .status { display: grid; gap: 2px; border-left: 5px solid var(--accent); }
    .status[data-state='soon'] { border-left-color: var(--warn); }
    .status[data-state='overdue'] { border-left-color: var(--alarm); }
    .rem { font-size: 0.92rem; color: var(--accent); }
    .status[data-state='soon'] .rem { color: var(--warn); }
    .status[data-state='overdue'] .rem { color: var(--alarm); }
    .form { display: grid; gap: 12px; }
    .form h2 { margin: 0; }
    .row { display: grid; gap: 12px; grid-template-columns: 1fr 1fr; }
    label { display: grid; gap: 4px; font-size: 0.9rem; color: var(--muted); }
    input { background: transparent; border: 1px solid var(--card-edge); border-radius: 12px; padding: 10px 12px; min-height: 46px; color: var(--text); width: 100%; }
    .when { max-width: 260px; }
    .err { margin: 0; color: var(--alarm); }
    .small { margin: 0; font-size: 0.85rem; }
    .interval { display: flex; gap: 12px; align-items: flex-end; flex-wrap: wrap; }
    .interval .btn { height: 46px; min-height: 46px; padding-top: 0; padding-bottom: 0; }
    .interval input { width: 90px; text-align: center; }
    .btn.ghost { background: transparent; color: var(--text); border: 1px solid var(--card-edge); }
    ul { list-style: none; margin: 0; padding: 0; }
    li { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 10px 0; border-top: 1px solid var(--card-edge); }
    li.hl { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 10px; padding-left: 10px; padding-right: 10px; scroll-margin: 90px; }
    .txt { display: grid; line-height: 1.3; }
    .supplies { border: 1px solid var(--card-edge); border-radius: 14px; padding: 10px 12px 12px; margin: 0; display: grid; gap: 8px; min-width: 0; }
    .supplies legend { padding: 0 6px; color: var(--text); font-weight: 600; font-size: 0.92rem; }
    .srow { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
    .srow .check { display: flex; align-items: center; gap: 10px; color: var(--text); font-size: 0.95rem; flex: 1 1 110px; min-width: 0; }
    .srow input[type='checkbox'] { width: 22px; min-height: 22px; height: 22px; accent-color: var(--accent); }
    .amt { display: flex; align-items: center; gap: 8px; color: var(--muted); }
    .amt input { width: 110px; text-align: right; }
    .amt input:disabled { opacity: 0.4; }
    .supplies a { color: var(--accent); }
    .link { background: none; border: 0; padding: 8px 0; color: var(--accent); min-height: 40px; }
    .link.danger { color: var(--alarm); }
  `,
})
export class WaterChangesPage implements OnInit {
  protected readonly tr = t;
  protected readonly modeText = modeText;
  protected readonly userLabel = userLabel;
  private api = inject(ApiService);
  session = inject(Session);
  private reminderStore = inject(ReminderStore);
  private destroyRef = inject(DestroyRef);
  store = inject(ControlStore);
  private route = inject(ActivatedRoute);
  /** Aus dem Diagramm geöffneter Wechsel (?eintrag=ID): hervorheben und hinscrollen */
  focusId = signal<number | null>(null);
  data = signal<WaterChanges | null>(null);
  error = signal('');
  formError = signal('');
  saving = signal(false);
  deleting = signal<number | null>(null);
  time = toLocalInput(new Date());
  note = '';
  liters = signal('');
  percent = signal('');
  interval = '';
  fmtN = fmt;
  eur = fmtEur;
  plan = signal<SaltPlan | null>(null);
  saltError = signal('');
  khBefore = signal<number | null>(null);
  khTarget = signal<number | null>(null);
  ghBefore = signal<number | null>(null);
  ghTarget = signal<number | null>(null);
  private calcTimer: ReturnType<typeof setTimeout> | undefined;
  /** Vorratsartikel „beim Wasserwechsel“ mit vorgeschlagener Menge (bis man sie selbst ändert). */
  private wcItems: SupplyItem[] = [];
  wcRows = signal<{ id: number; name: string; unit: string; use: boolean; amount: string; touched: boolean; hint: string }[]>([]);
  ago = ago;
  dt = (t: number) => dt.format(t);
  rem = () => remText(this.data()?.reminder ?? null);

  ngOnInit() {
    const id = Number(this.route.snapshot.queryParamMap.get('eintrag'));
    this.focusId.set(Number.isInteger(id) && id > 0 ? id : null);
    this.load(); this.store.watch(this.destroyRef);
    if (this.session.canEdit() && this.session.on('supplies')) {  // Vorrat ausgeschaltet: nur die Mengen, kein Abbuchen
      this.api.supplies().subscribe({
        next: (r) => {
          this.wcItems = r.items.filter((i) => i.enabled && i.mode === 'waterchange');
          this.wcRows.set(this.wcItems.map((i) => ({ id: i.id, name: i.name, unit: i.unit, use: true, amount: '', touched: false, hint: '' })));
          this.propose();
        },
        error: () => undefined,
      });
    }
  }

  setRow(id: number, patch: Partial<{ use: boolean; amount: string; touched: boolean }>) {
    this.wcRows.update((rows) => rows.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  }

  /** Mengen aus Wechselmenge und Salzrechner vorschlagen (selbst geänderte bleiben). */
  private propose() {
    const liters = this.formLiters(this.data()?.volume_l ?? null);
    this.wcRows.update((rows) => rows.map((r) => {
      const it = this.wcItems.find((i) => i.id === r.id);
      if (!it || r.touched) return r;
      const n = waterChangeAmount(it, liters, this.plan());
      return { ...r, amount: n !== null ? qty(n) : '', hint: it.salt_link ? tl('wc.from_calc') : '' };
    }));
  }

  suppliesText(c: WaterChange) {
    return (c.supplies ?? []).map((s) => `${s.name} ${qty(s.amount)} ${s.unit}`.trim()).join(', ');
  }

  elapsed(since: number | null) {
    if (!since) return 'unbekannter Zeit';
    const m = Math.max(0, Math.floor((Date.now() - since) / 60000));
    return m < 60 ? tl('wc.min', { m }) : tl('wc.h_min', { h: Math.floor(m / 60), m: m % 60 });
  }

  private scrolled = false;

  private load() {
    this.reminderStore.load();
    const focus = this.focusId();
    this.api.waterChanges(focus ? 500 : undefined).subscribe({  // älterer Wechsel aus dem Diagramm: weiter zurück laden
      next: (d) => {
        this.data.set(d); this.interval = String(d.interval_days); this.error.set('');
        if (focus && !this.scrolled) {
          this.scrolled = true;
          setTimeout(() => document.getElementById('wechsel-' + focus)?.scrollIntoView({ block: 'center' }));
        }
      },
      error: () => this.error.set(tl('water_changes.die_wasserwechsel_konnten_nicht')),
    });
  }

  /** Wechselmenge im Formular in Litern (aus Liter oder Prozent). */
  formLiters(vol: number | null): number | null {
    const l = parseNum(this.liters()), p = parseNum(this.percent());
    return l !== null && l > 0 ? l : vol && p !== null && p > 0 ? (vol * p) / 100 : null;
  }

  calcSoon() {
    clearTimeout(this.calcTimer);
    this.calcTimer = setTimeout(() => this.calc(), 350);
  }

  private calc() {
    const liters = this.formLiters(this.data()?.volume_l ?? null);
    if (liters === null) { this.plan.set(null); this.saltError.set(''); this.propose(); return; }
    this.api.saltCalc({ liters, kh_before: this.khBefore(), gh_before: this.ghBefore(), kh_target: this.khTarget(), gh_target: this.ghTarget() }).subscribe({
      next: (p) => {
        this.plan.set(p); this.saltError.set(''); this.propose();
        if (this.khBefore() === null && p.inputs?.kh_before != null) this.khBefore.set(p.inputs.kh_before);  // zuletzt gemessener Wert
        if (this.ghBefore() === null && p.inputs?.gh_before != null) this.ghBefore.set(p.inputs.gh_before);
      },
      error: (e) => { this.plan.set(null); this.propose(); this.saltError.set(e.error?.detail ?? tl('costs.berechnung_fehlgeschlagen')); },
    });
  }

  amount(c: WaterChange) {
    const parts: string[] = [];
    if (c.liters !== null) parts.push(tl('wc.liter', { n: fmt(c.liters, c.liters % 1 ? 1 : 0) }));
    if (c.percent !== null) parts.push(`${fmt(c.percent, c.percent % 1 ? 1 : 0)} %`);
    return parts.join(' / ') || tl('water_changes.menge_nicht_angegeben');
  }

  onLiters(v: string, vol: number | null) {
    this.liters.set(v);
    this.calcSoon();
    const n = parseNum(v);
    if (vol && n !== null) this.percent.set(fmt(Math.round((n / vol) * 1000) / 10, 1));
  }

  onPercent(v: string, vol: number | null) {
    this.percent.set(v);
    const n = parseNum(v);
    if (vol && n !== null) this.liters.set(fmt(Math.round(vol * n * 10 / 100) / 10, 1));
    this.calcSoon();
  }

  save() {
    const liters = parseNum(this.liters()), percent = parseNum(this.percent()), t = new Date(this.time).getTime();
    if (this.liters().trim() && liters === null || this.percent().trim() && percent === null) { this.formError.set(tl('water_changes.bitte_gueltige_zahlen_eingeben')); return; }
    if (isNaN(t)) { this.formError.set(tl('water_changes.bitte_einen_gueltigen_zeitpunkt')); return; }
    const supplies: { id: number; amount: number }[] = [];
    for (const r of this.wcRows()) {
      if (!r.use || !r.amount.trim()) continue;
      const n = parseNum(r.amount);
      if (n === null || n < 0) { this.formError.set(tl('sup.bad_amount')); return; }
      if (n > 0) supplies.push({ id: r.id, amount: n });
    }
    this.saving.set(true);
    this.api.addChange({ t, liters, percent, note: this.note, supplies }).subscribe({
      next: () => {
        this.saving.set(false); this.formError.set(''); this.liters.set(''); this.percent.set(''); this.note = '';
        this.wcRows.update((rows) => rows.map((r) => ({ ...r, use: true, amount: '', touched: false, hint: '' })));
        this.reminderStore.load();
        this.time = toLocalInput(new Date()); this.load();
      },
      error: (e) => { this.saving.set(false); this.formError.set(e.error?.detail?.[0]?.msg ?? e.error?.detail ?? tl('schedules.speichern_fehlgeschlagen')); },
    });
  }

  saveInterval() {
    const n = parseNum(this.interval);
    if (n === null || n < 1 || n > 365 || !Number.isInteger(n)) { this.error.set(tl('water_changes.das_intervall_muss_eine')); return; }
    this.api.setChangeInterval(n).subscribe({ next: () => this.load(), error: () => this.error.set(tl('schedules.speichern_fehlgeschlagen')) });
  }

  remove(c: WaterChange) {
    this.deleting.set(null);
    this.api.deleteChange(c.id).subscribe({ next: () => this.load(), error: () => this.error.set(tl('schedules.loeschen_fehlgeschlagen')) });
  }
}
