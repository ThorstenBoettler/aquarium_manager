import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { ApiService, LabcomAccount, LabcomConfig, LabcomMapping, LabcomSettings } from '../core/api';
import { ago, parseNum } from '../core/format';
import { t, tl } from '../core/i18n';
import { labPreview, labScaleExample, labStatusText, plainNum } from '../core/labcom';

interface Row { key: string; name: string; unit: string; decimals: number; parameter: string; limits: boolean; factor: string; showFactor: boolean; scale: string; underZero: boolean }

/** Einstellungen → Wasserwerte aus LabCom: Token, Messstelle und Zuordnung der Wasserwerte (2.32.0, nur Admin). */
@Component({
  selector: 'app-labcom-settings',
  imports: [FormsModule],
  template: `
    @if (data(); as d) {
      <p class="muted hint">{{ tr('lab.intro') }}</p>
      <label class="check"><input type="checkbox" name="labOn" [(ngModel)]="enabled" /> {{ tr('lab.enable') }}</label>
      @if (enabled) {
        <h3>{{ tr('lab.access') }}</h3>
        <label>{{ tr('lab.token') }}
          @if (d.token.source === 'env') { <input name="labTok" [value]="tr('lab.token_env')" disabled /> }
          @else { <input type="password" name="labTok" [(ngModel)]="token" autocomplete="new-password" [placeholder]="d.token.set ? tr('lab.token_keep') : tr('lab.token_ph')" /> }
        </label>
        @if (d.token.unreadable) { <p class="warnbox">{{ tr('lab.token_unreadable') }}</p> }
        @else if (d.token.set && d.token.source === 'app') {
          <p class="muted hint">{{ tr('lab.token_saved', { h: d.token.hint ?? '' }) }} <button type="button" class="link" (click)="clearToken()">{{ tr('lab.token_remove') }}</button></p>
        } @else if (d.token.source !== 'env') {
          <p class="muted hint">{{ tr('lab.token_where') }} <a href="https://labcom.cloud/pages/user-setting/graphql-api" target="_blank" rel="noopener noreferrer">labcom.cloud</a></p>
        }
        <div class="row">
          <button type="button" class="btn ghost" [disabled]="busy()" (click)="load()">{{ busy() ? tr('lab.loading') : accounts() ? tr('lab.reload') : tr('lab.load') }}</button>
          @if (loadMsg(); as m) { <span class="res" [attr.data-ok]="m.ok" role="status">{{ m.text }}</span> }
        </div>

        @if (accounts() || accountId !== null) {
          <h3>{{ tr('lab.account') }}</h3>
          <label>{{ tr('lab.account_label') }}
            <select name="labAcc" [ngModel]="accountId" (ngModelChange)="pick($event)">
              @if (accountId === null) { <option [ngValue]="null">{{ tr('lab.pick') }}</option> }
              @if (accountId !== null && !account()) { <option [ngValue]="accountId">{{ accountName || '#' + accountId }}</option> }
              @for (a of accounts() ?? []; track a.id) { <option [ngValue]="a.id">{{ a.name }} ({{ tr('lab.n_params', { n: a.parameters.length }) }})</option> }
            </select>
          </label>
        }

        @if (accountId !== null) {
          <h3>{{ tr('lab.mapping') }}</h3>
          <p class="muted hint">{{ tr('lab.mapping_hint') }}</p>
          <p class="muted hint">{{ tr('lab.scale_hint') }}</p>
          <p class="muted hint">{{ tr('lab.under_zero_hint') }}</p>
          <ul class="map">
            @for (r of rows; track r.key) {
              <li>
                <label class="pair"><b>{{ r.name }}{{ r.unit ? ' (' + r.unit + ')' : '' }}</b>
                  <select [name]="'lab_' + r.key" [attr.name]="'lab_' + r.key" [(ngModel)]="r.parameter" (ngModelChange)="r.factor = ''; r.showFactor = false; r.scale = ''; r.underZero = false">
                    <option value="">{{ tr('lab.manual') }}</option>
                    @if (r.parameter && !param(r)) { <option [value]="r.parameter">{{ r.parameter }}</option> }
                    @for (x of account()?.parameters ?? []; track x.name) { <option [value]="x.name">{{ x.name }}</option> }
                  </select>
                </label>
                @if (preview(r); as v) {
                  <div class="info">
                    <span>{{ tr('lab.last') }} {{ v.value }}</span>
                    @if (v.needsFactor) { <span class="bad">{{ tr('lab.needs_factor', { a: param(r)?.unit, b: r.unit }) }}</span> }
                    @if (v.range) {
                      <label class="check"><input type="checkbox" [name]="'labl_' + r.key" [attr.name]="'labl_' + r.key" [(ngModel)]="r.limits" /> {{ tr('lab.use_limits', { v: v.range }) }}</label>
                    } @else { <span class="muted">{{ tr('lab.no_limits') }}</span> }
                    @if (v.needsFactor || r.showFactor || r.factor) {
                      <label class="factor">{{ tr('lab.factor') }} <input inputmode="decimal" [name]="'labf_' + r.key" [attr.name]="'labf_' + r.key" [(ngModel)]="r.factor" [placeholder]="tr('lab.factor_auto')" /></label>
                    } @else { <button type="button" class="link" (click)="r.showFactor = true">{{ tr('lab.factor_show') }}</button> }
                  </div>
                }
                @if (r.parameter) {
                  <div class="info">
                    <label class="scale">{{ tr('lab.scale') }} <input inputmode="decimal" [name]="'labs_' + r.key" [attr.name]="'labs_' + r.key" [(ngModel)]="r.scale" placeholder="1" /></label>
                    @if (scaleExample(r); as x) { <span class="muted">{{ x }}</span> }
                    @if (!isPh(r)) {
                      <label class="check"><input type="checkbox" [name]="'labz_' + r.key" [attr.name]="'labz_' + r.key" [(ngModel)]="r.underZero" /> {{ tr('lab.under_zero') }}</label>
                    }
                  </div>
                }
              </li>
            }
          </ul>
          <label class="short">{{ tr('lab.interval') }}
            <select name="labIv" [(ngModel)]="interval">
              @for (n of intervals; track n) { <option [ngValue]="n">{{ n }}</option> }
            </select>
          </label>
          <p class="muted hint">{{ tr('lab.interval_hint') }}</p>
        }
      }
      @if (line(); as l) { <p [class]="l.bad ? 'warnbox' : 'muted hint'">{{ l.text }}</p> }
      @if (err().length) { <ul class="errs" role="alert">@for (e of err(); track e) { <li>{{ e }}</li> }</ul> }
      @if (msg()) { <p class="okbox" role="status">{{ msg() }}</p> }
      <div class="row">
        <button type="button" class="btn" [disabled]="saving()" (click)="save()">{{ tr('schedules.speichern') }}</button>
      </div>
    } @else if (failed()) { <p class="warnbox" role="alert">{{ tr('settings.server_nicht_erreichbar') }}</p> }
  `,
  styles: `
    h3 { font-size: 0.95rem; margin: 20px 0 8px; color: var(--muted); font-weight: 500; }
    label { display: grid; gap: 4px; font-size: 0.88rem; color: var(--muted); }
    label.check { display: flex; align-items: center; gap: 10px; color: var(--text); font-size: 0.95rem; margin: 8px 0; }
    label.short { max-width: 240px; margin-top: 14px; }
    input, select { background: transparent; border: 1px solid var(--card-edge); border-radius: 12px; padding: 10px 12px; min-height: 46px; color: var(--text); width: 100%; }
    select option { background: var(--deep); color: var(--text); }
    input[type='checkbox'] { width: 22px; height: 22px; min-height: 22px; accent-color: var(--accent); flex: none; }
    a { color: var(--accent); }
    .hint { font-size: 0.85rem; margin: 10px 0 0; }
    .row { display: flex; gap: 14px; align-items: center; flex-wrap: wrap; margin-top: 14px; }
    .btn.ghost { background: transparent; color: var(--text); border: 1px solid var(--card-edge); }
    .res { font-size: 0.88rem; } .res[data-ok='true'] { color: var(--accent); } .res[data-ok='false'] { color: var(--alarm); }
    .map { list-style: none; margin: 8px 0 0; padding: 0; }
    .map li { padding: 12px 0; border-top: 1px solid var(--card-edge); }
    .pair { grid-template-columns: minmax(0, 2fr) minmax(0, 3fr); align-items: center; gap: 12px; }
    .pair b { color: var(--text); font-size: 0.95rem; font-weight: 500; overflow-wrap: anywhere; }
    .info { display: grid; gap: 2px; margin: 8px 0 0; font-size: 0.88rem; justify-items: start; }
    .info .check { font-size: 0.88rem; margin: 4px 0; }
    .info .bad { color: var(--warn); }
    .factor { width: 100%; max-width: 240px; margin-top: 6px; }
    .scale { display: flex; align-items: center; gap: 10px; }
    .scale input { width: 96px; }
    @media (min-width: 620px) { .info { margin-left: calc(40% + 7px); } }
    .link { background: none; border: 0; padding: 4px 0; color: var(--accent); min-height: 32px; }
    .warnbox, .okbox { margin: 12px 0 0; padding: 10px 14px; border-radius: 12px; border: 1px solid var(--warn); font-size: 0.92rem; }
    .okbox { border-color: var(--accent); color: var(--accent); }
    .errs { margin: 14px 0 0; padding: 10px 16px 10px 32px; border-radius: 12px; border: 1px solid var(--alarm); color: var(--alarm); font-size: 0.92rem; }
  `,
})
export class LabcomSettingsCard implements OnInit {
  protected readonly tr = t;
  private api = inject(ApiService);
  readonly intervals = [5, 10, 15, 30, 60, 180];
  data = signal<LabcomSettings | null>(null);
  failed = signal(false);
  accounts = signal<LabcomAccount[] | null>(null);
  busy = signal(false);
  saving = signal(false);
  loadMsg = signal<{ ok: boolean; text: string } | null>(null);
  msg = signal('');
  err = signal<string[]>([]);
  line = computed(() => { const s = this.data()?.status; return s ? labStatusText(s) : null; });

  enabled = false;
  token = '';
  accountId: number | null = null;
  accountName: string | null = null;
  interval = 15;
  rows: Row[] = [];

  ngOnInit() { this.reload(true); }

  private reload(probe: boolean) {
    this.api.labcomSettings().subscribe({
      next: (d) => {
        this.data.set(d);
        this.fill(d.config);
        if (probe && d.config.enabled && d.token.set) this.load();
      },
      error: () => this.failed.set(true),
    });
  }

  private fill(c: LabcomConfig) {
    this.enabled = c.enabled; this.token = '';
    this.accountId = c.account_id; this.accountName = c.account_name;
    this.interval = c.interval_min;
    if (!this.intervals.includes(c.interval_min)) { this.intervals.push(c.interval_min); this.intervals.sort((a, b) => a - b); }
    this.rows = (this.data()?.params ?? []).filter((p) => p.enabled || c.parameters[p.key]).map((p) => {
      const m = c.parameters[p.key];
      return { ...p, parameter: m?.parameter ?? '', limits: m?.limits ?? true, factor: m?.factor ? plainNum(m.factor) : '', showFactor: false, scale: m && m.scale !== 1 ? plainNum(m.scale) : '', underZero: m?.under_zero ?? false };
    });
  }

  account() { return this.accounts()?.find((a) => a.id === this.accountId) ?? null; }
  param(r: Row) { return this.account()?.parameters.find((p) => p.name === r.parameter) ?? null; }
  preview(r: Row) { const p = this.param(r); return p ? labPreview(p, this.mapping(r), r, ago) : null; }
  /** Beim pH-Wert wäre 0 falsch, dort gibt es die Auswahl nicht. */
  isPh(r: Row) { return r.key === 'ph' || /^ph\b/i.test(r.name); }
  scaleExample(r: Row) { const p = this.param(r); return p ? labScaleExample(p, this.mapping(r), r) : ''; }
  private mapping(r: Row): LabcomMapping { return { parameter: r.parameter, limits: r.limits, factor: parseNum(r.factor), scale: parseNum(r.scale) ?? 1, under_zero: r.underZero && !this.isPh(r) }; }

  /** Messstellen laden: prüft den Token, wählt eine einzige Messstelle gleich aus und schlägt Zuordnungen vor. */
  load() {
    this.busy.set(true); this.loadMsg.set(null);
    this.api.labcomProbe(this.token.trim() || null).subscribe({
      next: (r) => {
        this.busy.set(false);
        if (!r.ok) { this.loadMsg.set({ ok: false, text: r.error ?? '' }); return; }
        this.accounts.set(r.accounts);
        this.loadMsg.set({ ok: r.accounts.length > 0, text: r.accounts.length ? tl('lab.loaded', { n: r.accounts.length }) : tl('lab.no_accounts') });
        if (this.accountId === null && r.accounts.length === 1) this.pick(r.accounts[0].id);
      },
      error: (e) => { this.busy.set(false); this.loadMsg.set({ ok: false, text: typeof e?.error?.detail === 'string' ? e.error.detail : tl('settings.server_nicht_erreichbar') }); },
    });
  }

  pick(id: number | null) {
    this.accountId = id;
    const a = this.account();
    if (!a) return;
    this.accountName = a.name;
    for (const r of this.rows) {  // Zuordnungen, die es in dieser Messstelle nicht gibt, durch den Vorschlag ersetzen
      if (!this.param(r)) { r.parameter = a.suggest[r.key] ?? ''; r.factor = ''; r.limits = true; r.scale = ''; r.underZero = false; }
    }
  }

  async clearToken() {
    const token = await firstValueFrom(this.api.labcomClearToken());
    this.data.update((d) => (d ? { ...d, token } : d));
    this.accounts.set(null); this.loadMsg.set(null);
  }

  async save() {
    this.saving.set(true); this.err.set([]); this.msg.set('');
    try {
      const bad = this.rows.find((r) => r.parameter && r.factor.trim() && !((parseNum(r.factor) ?? 0) > 0));
      if (this.enabled && bad) { this.err.set([tl('lab.factor_invalid', { n: bad.name })]); return; }
      const badScale = this.rows.find((r) => r.parameter && r.scale.trim() && !((parseNum(r.scale) ?? 0) > 0));
      if (this.enabled && badScale) { this.err.set([tl('lab.scale_invalid', { n: badScale.name })]); return; }
      if (this.enabled && this.token.trim()) await firstValueFrom(this.api.labcomSetToken(this.token.trim()));
      const parameters = Object.fromEntries(this.rows.filter((r) => r.parameter).map((r) => [r.key, this.mapping(r)]));
      const name = this.account()?.name ?? this.accountName;
      await firstValueFrom(this.api.saveSection('labcom', { enabled: this.enabled, account_id: this.accountId, account_name: name, interval_min: this.interval, parameters }));
      if (this.enabled) await firstValueFrom(this.api.labcomRefresh());
      this.msg.set(tl('lab.saved'));
      this.reload(false);
    } catch (e: any) {
      const d = e?.error?.detail;
      this.err.set(Array.isArray(d) ? d : [typeof d === 'string' ? d : tl('schedules.speichern_fehlgeschlagen')]);
    } finally {
      this.saving.set(false);
    }
  }
}
