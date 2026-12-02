import { Component, DestroyRef, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ApiService, WaterChange, WaterChanges, fmt } from '../core/api';
import { ago, parseNum, remText, toLocalInput } from '../core/format';
import { ControlStore } from '../core/controls';
import { ReminderStore } from '../core/reminders';

const dt = new Intl.DateTimeFormat('de-DE', { weekday: 'short', day: '2-digit', month: '2-digit', year: '2-digit', hour: '2-digit', minute: '2-digit' });

@Component({
  selector: 'app-water-changes',
  imports: [FormsModule],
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
        @if (d.volume_l) { <p class="muted small">Beckeninhalt {{ fmtN(d.volume_l, 0) }} l: Liter und Prozent werden umgerechnet.</p> }
        <label>Notiz <input name="note" maxlength="200" [(ngModel)]="note" placeholder="z. B. Wasseraufbereiter verwendet" /></label>
        @if (formError()) { <p class="err" role="alert">{{ formError() }}</p> }
        <button class="btn" type="submit" [disabled]="saving()">Speichern</button>
      </form>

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
                <span class="muted">{{ amount(c) }}{{ c.note ? ' · ' + c.note : '' }}</span>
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

  amount(c: WaterChange) {
    const parts: string[] = [];
    if (c.liters !== null) parts.push(`${fmt(c.liters, c.liters % 1 ? 1 : 0)} Liter`);
    if (c.percent !== null) parts.push(`${fmt(c.percent, c.percent % 1 ? 1 : 0)} %`);
    return parts.join(' / ') || 'Menge nicht angegeben';
  }

  onLiters(v: string, vol: number | null) {
    this.liters.set(v);
    const n = parseNum(v);
    if (vol && n !== null) this.percent.set(fmt(Math.round((n / vol) * 1000) / 10, 1));
  }

  onPercent(v: string, vol: number | null) {
    this.percent.set(v);
    const n = parseNum(v);
    if (vol && n !== null) this.liters.set(fmt(Math.round(vol * n * 10 / 100) / 10, 1));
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
