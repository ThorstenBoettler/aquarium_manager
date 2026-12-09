import { Component, computed, input, linkedSignal } from '@angular/core';
import { StockDetail, StockTank, fmtT } from '../core/api';
import { dtf, t, tl } from '../core/i18n';
import { LONG_FIELDS, fieldLabel, fit, numInput, phRange, tempRange } from '../core/stock';
import { uSym } from '../core/units';

interface Fact { key: string; label: string; value: string; check: { text: string; bad: boolean } | null }

/** Texte ab dieser Länge sind am Handy zuerst gekürzt („mehr anzeigen“). */
const LONG_TEXT = 240;
const dayFmt = (ms: number) => dtf({ day: '2-digit', month: '2-digit', year: 'numeric' }).format(ms);

/** Steckbrief einer Art: Kurzwerte (Temperatur und pH mit Abgleich gegen die Beckenwerte), lange Texte, eigene Felder. */
@Component({
  selector: 'app-stock-profile',
  template: `
    <section class="card">
      <h2>{{ tr('st.profile') }}</h2>
      @if (facts().length) {
        <dl class="facts">
          @for (x of facts(); track x.key) {
            <div class="fact">
              <dt>{{ x.label }}</dt>
              <dd>{{ x.value }}@if (x.check; as c) { <span class="fit" [class.bad]="c.bad">{{ c.text }}</span> }</dd>
            </div>
          }
        </dl>
      }
      @if (texts().length) {
        <div class="texts" [class.sep]="facts().length">
          @for (x of texts(); track $index) {
            <section class="txt" [class.long]="x.text.length > longText" [class.open]="open().has($index)">
              <h3>{{ x.label }}</h3>
              <p>{{ x.text }}</p>
              @if (x.text.length > longText) {
                <button type="button" class="more" (click)="toggle($index)" [attr.aria-expanded]="open().has($index)">
                  {{ open().has($index) ? tr('st.less') : tr('st.more') }}
                </button>
              }
            </section>
          }
        </div>
      }
    </section>
  `,
  styles: `
    :host { display: block; }
    .card { max-width: 980px; margin-bottom: 16px; }
    h2 { margin: 0 0 10px; font-size: 1.1rem; }
    .facts { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 12px 20px; margin: 0; }
    .fact { display: grid; gap: 2px; align-content: start; min-width: 0; }
    dt { color: var(--muted); font-size: 0.82rem; }
    dd { margin: 0; font-weight: 600; overflow-wrap: anywhere; }
    .fit { display: block; font-weight: 400; font-size: 0.85rem; color: var(--ok, #35d0c0); }
    .fit.bad { color: var(--warn); }
    .texts { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 14px 28px; }
    .texts.sep { margin-top: 16px; padding-top: 14px; border-top: 1px solid var(--card-edge); }
    .txt { min-width: 0; }
    h3 { margin: 0 0 4px; font-size: 0.82rem; font-weight: 600; color: var(--muted); }
    p { margin: 0; white-space: pre-line; overflow-wrap: anywhere; line-height: 1.5; }
    .more { display: none; background: none; border: 0; padding: 6px 0; min-height: 36px; color: var(--accent); }
    @media (max-width: 640px) {
      .texts { grid-template-columns: 1fr; }
      .txt.long:not(.open) p { display: -webkit-box; -webkit-line-clamp: 4; line-clamp: 4; -webkit-box-orient: vertical; overflow: hidden; }
      .txt.long .more { display: inline-block; }
    }
  `,
})
export class StockProfileCard {
  protected readonly tr = t;
  protected readonly longText = LONG_TEXT;
  group = input.required<StockDetail>();
  /** Aktuelle Beckentemperatur und letzter pH-Wert (null = unbekannt, dann ohne Abgleich) */
  tank = input<StockTank | null>(null);
  /** Lange Texte, die am Handy aufgeklappt sind (neu geladene Art: alle wieder zu) */
  open = linkedSignal({ source: this.group, computation: () => new Set<number>() });

  facts = computed<Fact[]>(() => {
    const g = this.group(), tank = this.tank();
    const out: Fact[] = [];
    const add = (key: string, label: string, value: string, check: Fact['check'] = null) => { if (value) out.push({ key, label, value, check }); };
    add('habitat', fieldLabel('habitat'), g.profile.habitat);
    const tf = tank?.temp ? fit(g.temp_min, g.temp_max, tank.temp.v) : null;
    add('temp', tl('st.f_temp'), tempRange(g), tf && tank?.temp ? {
      text: tl('st.tank_now', { v: `${fmtT(tank.temp.v)} ${uSym()}` }) + ' · ' + tl(tf === 'ok' ? 'st.fit_ok' : 'st.fit_temp_' + tf),
      bad: tf !== 'ok' } : null);
    const pf = tank?.ph ? fit(g.ph_min, g.ph_max, tank.ph.v) : null;
    add('water', tl('st.f_water'), [phRange(g), g.profile.water].filter(Boolean).join(' · '), pf && tank?.ph ? {
      text: tl('st.ph_last', { v: numInput(tank.ph.v, 2), d: dayFmt(tank.ph.t) }) + ' · ' + tl(pf === 'ok' ? 'st.fit_ok' : 'st.fit_ph_' + pf),
      bad: pf !== 'ok' } : null);
    add('size', fieldLabel('size'), g.profile.size);
    add('tank', fieldLabel('tank'), g.profile.tank);
    return out;
  });

  texts = computed(() => {
    const g = this.group();
    return [...LONG_FIELDS.filter((k) => g.profile[k]).map((k) => ({ label: fieldLabel(k), text: g.profile[k] })), ...g.extra];
  });

  toggle(i: number) {
    const s = new Set(this.open());
    if (!s.delete(i)) s.add(i);
    this.open.set(s);
  }
}
