import { Component, DestroyRef, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { ApiService, SaltPlan, WaterChange, WaterChanges, fmt, fmtEur } from '../core/api';
import { ago, parseNum, remText, toLocalInput } from '../core/format';
import { ControlStore } from '../core/controls';
import { ReminderStore } from '../core/reminders';

const dt = new Intl.DateTimeFormat('de-DE', { weekday: 'short', day: '2-digit', month: '2-digit', year: '2-digit', hour: '2-digit', minute: '2-digit' });

@Component({
  selector: 'app-water-changes',
  imports: [FormsModule, RouterLink],
  template: `
    @if (error()) { <p class="alert" role="alert">{{ error() }}</p> }

    @if (store.data()?.waterchange; as wc) {
      <section class="card mode" [class.active]="wc.active">
        <h2>Wasserwechsel-Modus</h2>
        @if (wc.active) {
          <p class="running">Läuft seit {{ elapsed(wc.since) }}</p>
          <p class="muted small">Der Modus endet nicht von selbst. Nach dem Wasserwechsel hier beenden.</p>
          <button class="btn stop" type="button" [disabled]="store.busy().has('waterchange')" (click)="store.waterchange(false)">Wasserwechsel beenden</button>
        } @else {
          <p class="muted small">Startet den Wasserwechsel-Modus in ioBroker. Die Menge trägst du unten separat ein.</p>
          <button class="btn" type="button" [disabled]="store.busy().has('waterchange') || wc.active === null" (click)="store.waterchange(true)">Wasserwechsel starten</button>
        }
        @if (store.error()) { <p class="err" role="alert">{{ store.error() }}</p> }
      </section>
    }

    @if (data(); as d) {
      <section class="card status" [attr.data-state]="d.reminder?.state">
        @if (d.changes[0]; as last) {
          <strong>Letzter Wasserwechsel: {{ ago(last.t) }}</strong>
          <span class="muted">{{ amount(last) }}</span>
        } @else {
          <strong>Noch kein Wasserwechsel eingetragen</strong>
        }
        @if (rem(); as r) { <span class="rem">{{ r }}</span> }
      </section>

      <form class="card form" (ngSubmit)="save()">
        <h2>Wasserwechsel eintragen</h2>
        <label class="when">Zeitpunkt <input type="datetime-local" name="when" [(ngModel)]="time" /></label>
        <div class="row">
          <label>Menge (Liter) <input inputmode="decimal" name="liters" autocomplete="off" [ngModel]="liters()" (ngModelChange)="onLiters($event, d.volume_l)" /></label>
          <label>Anteil (%) <input inputmode="decimal" name="percent" autocomplete="off" [ngModel]="percent()" (ngModelChange)="onPercent($event, d.volume_l)" /></label>
        </div>
        @let fl = formLiters(d.volume_l);
        @if (fl) {
          @if (d.price_per_m3 !== null) {
            <p class="cost">Wasserkosten dieses Wechsels: ca. {{ eur(fl / 1000 * d.price_per_m3) }} <span class="muted">({{ fmtN(fl, 0) }} l bei {{ eur(d.price_per_m3) }} pro m³ inkl. Abwasser)</span></p>
          } @else {
            <p class="muted small">Für die Wasserkosten den Wasserpreis unter Einstellungen &gt; Allgemein eintragen.</p>
          }
        }
        @if (d.volume_l) { <p class="muted small">Beckeninhalt {{ fmtN(d.volume_l, 0) }} l: Liter und Prozent werden umgerechnet.</p> }
        <label>Notiz <input name="note" maxlength="200" [(ngModel)]="note" placeholder="z. B. Wasseraufbereiter verwendet" /></label>
        @if (formError()) { <p class="err" role="alert">{{ formError() }}</p> }
        <button class="btn" type="submit" [disabled]="saving()">Speichern</button>
      </form>

      <section class="card salt">
        <h2>Mineralsalz berechnen</h2>
        <p class="muted small">Wie viel Salz nach dem Wasserwechsel nötig ist, damit die Härte wieder auf dem Zielwert liegt.</p>
        <div class="fields">
          <label class="wide">Wechselmenge (Liter)
            <input type="number" step="any" inputmode="decimal" name="sl" placeholder="z. B. 100" [ngModel]="saltLiters()" (ngModelChange)="saltLiters.set($event); calcSoon()" />
          </label>
        </div>
        @if (d.volume_l) {
          <div class="quick" role="group" aria-label="Schnellwahl in Prozent">
            @for (pc of [10, 20, 25, 30, 50]; track pc) {
              <button type="button" (click)="setPercent(pc, d.volume_l)">{{ pc }} % ({{ fmtN(d.volume_l * pc / 100, 0) }} l)</button>
            }
          </div>
        }
        <div class="fields">
          <label>KH vor dem Wechsel <input type="number" step="any" inputmode="decimal" name="khb" [ngModel]="khBefore()" (ngModelChange)="khBefore.set($event); calcSoon()" /></label>
          <label>Ziel-KH <input type="number" step="any" inputmode="decimal" name="kht" placeholder="wie vorher" [ngModel]="khTarget()" (ngModelChange)="khTarget.set($event); calcSoon()" /></label>
          <label>GH vor dem Wechsel <input type="number" step="any" inputmode="decimal" name="ghb" [ngModel]="ghBefore()" (ngModelChange)="ghBefore.set($event); calcSoon()" /></label>
          <label>Ziel-GH <input type="number" step="any" inputmode="decimal" name="ght" placeholder="wie vorher" [ngModel]="ghTarget()" (ngModelChange)="ghTarget.set($event); calcSoon()" /></label>
        </div>
        <div class="buttons"><button type="button" class="btn" [disabled]="calculating()" (click)="calc()">Berechnen</button></div>
        @if (saltError()) { <p class="err" role="alert">{{ saltError() }}</p> }
        @if (plan(); as p) {
          @if (!p.ready) {
            <p class="miss">Zum Berechnen fehlt noch: {{ p.missing.join(', ') }}. <a routerLink="/einstellungen">Zu den Einstellungen</a></p>
          } @else {
            <div class="results" role="status">
              @if (p.kh; as k) {
                <div class="res main">
                  <span class="muted">Für das KH-Ziel ({{ fmtN(k.target, 1) }} °dH)</span>
                  <strong>{{ fmtN(k.grams, 1) }} g</strong>
                  <span class="muted">KH: {{ fmtN(k.after_water, 1) }} nach dem Wechsel → {{ fmtN(k.after_salt, 1) }} °dH{{ k.gh_after !== undefined ? ' · GH danach ≈ ' + fmtN(k.gh_after, 1) : '' }}</span>
                </div>
              }
              @if (p.gh; as g) {
                <div class="res">
                  <span class="muted">Für das GH-Ziel ({{ fmtN(g.target, 1) }} °dH)</span>
                  <strong>{{ fmtN(g.grams, 1) }} g</strong>
                  <span class="muted">GH: {{ fmtN(g.after_water, 1) }} nach dem Wechsel → {{ fmtN(g.after_salt, 1) }} °dH{{ g.kh_after !== undefined ? ' · KH danach ≈ ' + fmtN(g.kh_after, 1) : '' }}</span>
                </div>
              }
            </div>
            <p class="muted small foot">{{ p.product }} · Becken {{ fmtN(p.volume_l ?? 0, 0) }} l, Wechsel {{ fmtN(p.change_l ?? 0, 0) }} l. Das Salz erhöht KH und GH zugleich, richte dich nach dem Wert, der dir wichtiger ist. Nach dem Auffüllen messen und nachjustieren.</p>
          }
        } @else if (!saltError()) {
          <p class="muted small foot">Wechselmenge eingeben oder oben wählen und auf „Berechnen“ tippen.</p>
        }
      </section>

      <section class="card">
        <h2>Erinnerung</h2>
        <div class="interval">
          <label>Wasserwechsel alle <input inputmode="numeric" name="iv" [(ngModel)]="interval" /> Tage</label>
          <button class="btn ghost" type="button" (click)="saveInterval()">Übernehmen</button>
        </div>
      </section>

      <section class="card">
        <h2>Verlauf</h2>
        @if (d.changes.length === 0) { <p class="muted">Noch keine Einträge.</p> }
        <ul>
          @for (c of d.changes; track c.id) {
            <li>
              <div class="txt">
                <strong>{{ dt(c.t) }}</strong>
                <span class="muted">{{ amount(c) }}{{ c.cost !== null ? ' · ' + eur(c.cost) : '' }}{{ c.note ? ' · ' + c.note : '' }}</span>
              </div>
              @if (deleting() === c.id) {
                <button type="button" class="link danger" (click)="remove(c)">Wirklich löschen</button>
              } @else {
                <button type="button" class="link" (click)="deleting.set(c.id)">Löschen</button>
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
    .salt .small { margin: 0 0 12px; }
    .salt .small.foot { margin: 12px 0 0; }
    .salt .buttons { margin-top: 14px; }
    .quick { display: flex; flex-wrap: wrap; gap: 8px; margin: 12px 0; }
    .quick button { background: transparent; border: 1px solid var(--card-edge); border-radius: 999px; padding: 8px 14px; min-height: 40px; color: var(--muted); }
    .quick button:hover { color: var(--text); border-color: var(--accent); }
    .fields .wide { grid-column: 1 / -1; }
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
    .interval { display: flex; gap: 12px; align-items: end; flex-wrap: wrap; }
    .interval input { width: 90px; text-align: center; }
    .btn.ghost { background: transparent; color: var(--text); border: 1px solid var(--card-edge); }
    ul { list-style: none; margin: 0; padding: 0; }
    li { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 10px 0; border-top: 1px solid var(--card-edge); }
    .txt { display: grid; line-height: 1.3; }
    .link { background: none; border: 0; padding: 8px 0; color: var(--accent); min-height: 40px; }
    .link.danger { color: var(--alarm); }
  `,
})
export class WaterChangesPage implements OnInit {
  private api = inject(ApiService);
  private reminderStore = inject(ReminderStore);
  private destroyRef = inject(DestroyRef);
  store = inject(ControlStore);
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
  saltLiters = signal<number | null>(null);
  calculating = signal(false);
  saltError = signal('');
  khBefore = signal<number | null>(null);
  khTarget = signal<number | null>(null);
  ghBefore = signal<number | null>(null);
  ghTarget = signal<number | null>(null);
  private calcTimer: ReturnType<typeof setTimeout> | undefined;
  ago = ago;
  dt = (t: number) => dt.format(t);
  rem = () => remText(this.data()?.reminder ?? null);

  ngOnInit() { this.load(); this.store.watch(this.destroyRef); }

  elapsed(since: number | null) {
    if (!since) return 'unbekannter Zeit';
    const m = Math.max(0, Math.floor((Date.now() - since) / 60000));
    return m < 60 ? `${m} Min.` : `${Math.floor(m / 60)} Std. ${m % 60} Min.`;
  }

  private load() {
    this.reminderStore.load();
    this.api.waterChanges().subscribe({
      next: (d) => { this.data.set(d); this.interval = String(d.interval_days); this.error.set(''); },
      error: () => this.error.set('Die Wasserwechsel konnten nicht geladen werden.'),
    });
  }

  /** Menge aus dem Formular in den Salzrechner übernehmen. */
  private syncSalt() {
    const n = parseNum(this.liters());
    if (n !== null && n > 0) { this.saltLiters.set(n); this.calcSoon(); }
  }

  /** Wechselmenge im Formular in Litern (aus Liter oder Prozent). */
  formLiters(vol: number | null): number | null {
    const l = parseNum(this.liters()), p = parseNum(this.percent());
    return l !== null && l > 0 ? l : vol && p !== null && p > 0 ? (vol * p) / 100 : null;
  }

  calcSoon() {
    clearTimeout(this.calcTimer);
    this.calcTimer = setTimeout(() => { if ((this.saltLiters() ?? 0) > 0) this.calc(); }, 350);
  }

  setPercent(pc: number, vol: number) { this.saltLiters.set(Math.round(vol * pc) / 100); this.calc(); }

  calc() {
    clearTimeout(this.calcTimer);
    const liters = this.saltLiters();
    if (liters === null || !(liters > 0)) { this.plan.set(null); this.saltError.set('Bitte die Wechselmenge in Litern eingeben.'); return; }
    this.calculating.set(true);
    this.api.saltCalc({ liters, kh_before: this.khBefore(), gh_before: this.ghBefore(), kh_target: this.khTarget(), gh_target: this.ghTarget() }).subscribe({
      next: (p) => {
        this.calculating.set(false);
        this.plan.set(p); this.saltError.set('');
        if (this.khBefore() === null && p.inputs?.kh_before != null) this.khBefore.set(p.inputs.kh_before);  // zuletzt gemessener Wert
        if (this.ghBefore() === null && p.inputs?.gh_before != null) this.ghBefore.set(p.inputs.gh_before);
      },
      error: (e) => { this.calculating.set(false); this.plan.set(null); this.saltError.set(e.error?.detail ?? 'Berechnung fehlgeschlagen.'); },
    });
  }

  amount(c: WaterChange) {
    const parts: string[] = [];
    if (c.liters !== null) parts.push(`${fmt(c.liters, c.liters % 1 ? 1 : 0)} Liter`);
    if (c.percent !== null) parts.push(`${fmt(c.percent, c.percent % 1 ? 1 : 0)} %`);
    return parts.join(' / ') || 'Menge nicht angegeben';
  }

  onLiters(v: string, vol: number | null) {
    this.liters.set(v);
    this.syncSalt();
    const n = parseNum(v);
    if (vol && n !== null) this.percent.set(fmt(Math.round((n / vol) * 1000) / 10, 1));
  }

  onPercent(v: string, vol: number | null) {
    this.percent.set(v);
    const n = parseNum(v);
    if (vol && n !== null) this.liters.set(fmt(Math.round(vol * n * 10 / 100) / 10, 1));
    this.syncSalt();
  }

  save() {
    const liters = parseNum(this.liters()), percent = parseNum(this.percent()), t = new Date(this.time).getTime();
    if (this.liters().trim() && liters === null || this.percent().trim() && percent === null) { this.formError.set('Bitte gültige Zahlen eingeben.'); return; }
    if (isNaN(t)) { this.formError.set('Bitte einen gültigen Zeitpunkt wählen.'); return; }
    this.saving.set(true);
    this.api.addChange({ t, liters, percent, note: this.note }).subscribe({
      next: () => {
        this.saving.set(false); this.formError.set(''); this.liters.set(''); this.percent.set(''); this.note = '';
        this.time = toLocalInput(new Date()); this.load();
      },
      error: (e) => { this.saving.set(false); this.formError.set(e.error?.detail?.[0]?.msg ?? e.error?.detail ?? 'Speichern fehlgeschlagen.'); },
    });
  }

  saveInterval() {
    const n = parseNum(this.interval);
    if (n === null || n < 1 || n > 365 || !Number.isInteger(n)) { this.error.set('Das Intervall muss eine ganze Zahl von 1 bis 365 Tagen sein.'); return; }
    this.api.setChangeInterval(n).subscribe({ next: () => this.load(), error: () => this.error.set('Speichern fehlgeschlagen.') });
  }

  remove(c: WaterChange) {
    this.deleting.set(null);
    this.api.deleteChange(c.id).subscribe({ next: () => this.load(), error: () => this.error.set('Löschen fehlgeschlagen.') });
  }
}
