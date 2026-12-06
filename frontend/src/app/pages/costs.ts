import { ExportButton } from '../ui/export-button';
import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { dtf, t, tl } from '../core/i18n';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { ApiService, CostSummary, CostsOverview, fmt, fmtEur } from '../core/api';
import { toLocalInput } from '../core/format';
import { ThemeService } from '../core/session';
import { DEVICE_COLORS, EChart, chartColors } from '../ui/echart';

type PeriodKey = 'today' | 'week' | 'month' | 'last30' | 'year';
const PERIODS: { key: PeriodKey; label: string }[] = [
  { key: 'today', label: 'period.today' }, { key: 'week', label: 'range.7d' }, { key: 'month', label: 'period.month' },
  { key: 'last30', label: 'range.30d' }, { key: 'year', label: 'period.year' },
];
const monthFmt: { format(d: Date | number): string } = { format: (d) => dtf({ month: 'short', year: '2-digit' }).format(d) };
const dayFmt: { format(d: Date | number): string } = { format: (d) => dtf({ day: '2-digit', month: '2-digit', year: 'numeric' }).format(d) };
const iso = (d: Date) => toLocalInput(d).slice(0, 10);

@Component({
  selector: 'app-costs',
  imports: [ExportButton, FormsModule, EChart, RouterLink],
  template: `
    @if (error()) { <p class="alert" role="alert">{{ error() }}</p> }
    @if (ov(); as o) {
      @if (o.demo) { <p class="alert warn">{{ tr('costs.demo_modus_die_werte') }}</p> }
      @if (o.prices.water_total_m3 === null) {
        <p class="alert warn">{{ tr('costs.kein_wasserpreis_hinterlegt_die') }} <a routerLink="/einstellungen">{{ tr('costs.wasserpreis_eintragen') }}</a></p>
      }
      @if (o.unknown_changes > 0) {
        <p class="alert warn">{{ tr('costs.wasserwechsel_ohne_mengenangabe_sind', {p0: (o.unknown_changes)}) }}</p>
      }

      <section class="tiles" role="group" [attr.aria-label]="tr('costs.zeitraum')">
        @for (p of periods; track p.key) {
          <button type="button" class="card tile" [class.sel]="sel() === p.key" (click)="sel.set(p.key)">
            <span class="muted">{{ tr(p.label) }}</span>
            <strong>{{ eur(o.periods[p.key].total) }}</strong>
            <span class="muted sub">{{ tr('costs.strom_wasser', {p0: (eur(o.periods[p.key].electricity.cost)), p1: (o.periods[p.key].water.cost === null ? '–' : eur(o.periods[p.key].water.cost!))}) }}</span>
          </button>
        }
      </section>

      @if (cur(); as c) {
        <section class="card">
          <h2>{{ tr(label(sel())) }} <span class="muted range">{{ dateText(c) }}</span></h2>
          <div class="table-wrap">
            <table>
              <thead><tr><th></th><th>{{ tr('costs.menge') }}</th><th>{{ tr('costs.kosten') }}</th></tr></thead>
              <tbody>
                <tr class="grp"><td>{{ tr('costs.strom') }}</td><td>{{ tr('costs.kwh', {p0: (fmtN(c.electricity.kwh, 2))}) }}</td><td>{{ eur(c.electricity.cost) }}</td></tr>
                @for (d of c.electricity.devices; track d.key; let i = $index) {
                  <tr class="sub"><td><i class="dot" [style.background]="color(i)"></i>{{ d.name }}</td><td>{{ tr('costs.kwh', {p0: (fmtN(d.kwh, 2))}) }}</td><td>{{ eur(d.cost) }}</td></tr>
                }
                <tr class="grp"><td>{{ tr('costs.wasser') }} <span class="muted">{{ tr('costs.wechsel', {p0: (c.water.changes)}) }}</span></td><td>{{ fmtN(c.water.liters, 0) }} l</td><td>{{ c.water.cost === null ? '–' : eur(c.water.cost) }}</td></tr>
                <tr class="total"><td>{{ tr('costs.gesamt') }}</td><td></td><td>{{ eur(c.total) }}</td></tr>
              </tbody>
            </table>
          </div>
          <p class="muted small">
            @if (o.prices.electricity_kwh !== null) {
              {{ tr('costs.strom_ct_kwh_verbrauch', {p0: (fmtN(o.prices.electricity_kwh * 100, 1)), p1: (o.prices.electricity_dynamic ? tr('note.dyn_power2') : '')}) }}
            }
            @if (o.prices.water_total_m3 !== null) { {{ tr('costs.wasser_pro_m_frischwasser', {p0: (eur(o.prices.water_total_m3)), p1: (o.prices.sewage_m3 ? tr('note.sewage') : ''), p2: (o.prices.water_dynamic ? tr('note.dyn_water') : '')}) }} }
            @if (o.prices.electricity_dynamic || o.prices.water_dynamic) {
              {{ tr('costs.dynamische_preise_gelten_ab') }}
            } @else { {{ tr('costs.es_gilt_der_eingestellte') }} }</p>
        </section>
      }

      <section class="card">
        <div class="export-head"><h2>{{ tr('costs.kosten_pro_monat') }}</h2><app-export-button path="costs" [label]="tr('export.je_tag_12_monate')" /></div>
        <div class="chart-box">@if (monthOption(); as opt) { <app-echart [option]="opt" /> }</div>
      </section>

      <section class="card">
        <h2>{{ tr('costs.eigener_zeitraum') }}</h2>
        <div class="custom">
          <label>{{ tr('costs.von') }} <input type="date" name="from" [(ngModel)]="from" [max]="to" /></label>
          <label>{{ tr('costs.bis') }} <input type="date" name="to" [(ngModel)]="to" [min]="from" /></label>
          <button type="button" class="btn" [disabled]="busy()" (click)="calcRange()">{{ tr('costs.berechnen') }}</button>
          <app-export-button path="costs" [params]="{ start: from, end: to }" [label]="tr('export.je_tag')" />
        </div>
        @if (rangeError()) { <p class="err" role="alert">{{ rangeError() }}</p> }
        @if (custom(); as r) {
          <div class="custom-res" role="status">
            <div><span class="muted">{{ tr('costs.gesamt') }}</span><strong>{{ eur(r.total) }}</strong></div>
            <div><span class="muted">{{ tr('costs.strom') }}</span><strong>{{ eur(r.electricity.cost) }}</strong><span class="muted sub">{{ tr('costs.kwh', {p0: (fmtN(r.electricity.kwh, 1))}) }}</span></div>
            <div><span class="muted">{{ tr('costs.wasser') }}</span><strong>{{ r.water.cost === null ? '–' : eur(r.water.cost) }}</strong><span class="muted sub">{{ tr('costs.l_wechsel', {p0: (fmtN(r.water.liters, 0)), p1: (r.water.changes)}) }}</span></div>
          </div>
          <p class="muted small">{{ dateText(r) }} ({{ tr('hist.days', {n: r.days}) }})</p>
        }
      </section>
    } @else if (!error()) {
      <p class="muted">{{ tr('costs.lade_kosten') }}</p>
    }
  `,
  styles: `
    h2 { font-size: 1.1rem; margin-bottom: 12px; }
    .range { font-size: 0.85rem; font-weight: 400; margin-left: 6px; }
    .alert { padding: 12px 16px; border-radius: 14px; background: var(--card); border: 1px solid var(--alarm); }
    .alert.warn { border-color: var(--warn); }
    .alert a { color: var(--accent); }
    .card { margin-bottom: 18px; }
    .tiles { display: grid; gap: 14px; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); margin-bottom: 18px; }
    .tile { display: grid; gap: 2px; text-align: left; padding: 14px 16px; margin: 0; cursor: pointer; color: var(--text); }
    .tile.sel { outline: 2px solid var(--accent); outline-offset: 1px; }
    .tile strong { font-family: var(--font-display); font-size: 1.6rem; letter-spacing: -0.02em; }
    .sub { font-size: 0.8rem; }
    .table-wrap { overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; font-size: 0.95rem; }
    th { text-align: left; font-weight: 500; color: var(--muted); padding: 6px 14px 10px 0; }
    td { padding: 9px 14px 9px 0; border-top: 1px solid var(--card-edge); white-space: nowrap; }
    td:last-child, th:last-child { text-align: right; padding-right: 0; }
    tr.grp td { font-weight: 700; }
    tr.sub td { color: var(--muted); font-size: 0.9rem; padding-top: 5px; padding-bottom: 5px; border-top: 0; }
    tr.total td { font-family: var(--font-display); font-size: 1.2rem; font-weight: 700; border-top: 2px solid var(--card-edge); }
    .dot { display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin: 0 8px 0 10px; }
    .small { font-size: 0.82rem; margin: 12px 0 0; }
    .chart-box { height: 280px; }
    .custom { display: flex; gap: 12px; align-items: flex-end; flex-wrap: wrap; }
    .custom .btn { height: 46px; min-height: 46px; padding-top: 0; padding-bottom: 0; }
    .custom label { display: grid; gap: 4px; font-size: 0.88rem; color: var(--muted); }
    .custom input { background: transparent; border: 1px solid var(--card-edge); border-radius: 12px; padding: 10px 12px; min-height: 46px; color: var(--text); }
    .custom-res { display: grid; gap: 14px; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); margin-top: 16px; }
    .custom-res div { display: grid; gap: 2px; }
    .custom-res strong { font-family: var(--font-display); font-size: 1.5rem; letter-spacing: -0.02em; }
    .err { color: var(--alarm); margin: 10px 0 0; }
  `,
})
export class CostsPage implements OnInit {
  protected readonly tr = t;
  private api = inject(ApiService);
  private theme = inject(ThemeService);
  periods = PERIODS;
  ov = signal<CostsOverview | null>(null);
  sel = signal<PeriodKey>('month');
  error = signal('');
  custom = signal<CostSummary | null>(null);
  rangeError = signal('');
  busy = signal(false);
  from = iso(new Date(new Date().getFullYear(), new Date().getMonth(), 1));
  to = iso(new Date());
  fmtN = fmt;
  eur = fmtEur;
  color = (i: number) => DEVICE_COLORS[i % DEVICE_COLORS.length];
  label = (k: PeriodKey) => PERIODS.find((p) => p.key === k)!.label;
  cur = computed(() => this.ov()?.periods[this.sel()] ?? null);

  ngOnInit() {
    this.api.costsOverview().subscribe({
      next: (o) => { this.ov.set(o); this.error.set(''); },
      error: (e) => this.error.set(e.error?.detail ?? tl('costs.die_kosten_konnten_nicht')),
    });
  }

  dateText(c: CostSummary) {
    const a = dayFmt.format(new Date(c.from + 'T12:00:00')), b = dayFmt.format(new Date(c.to + 'T12:00:00'));
    return a === b ? a : `${a} – ${b}`;
  }

  calcRange() {
    if (!this.from || !this.to) { this.rangeError.set(tl('costs.bitte_start_und_ende')); return; }
    this.busy.set(true); this.rangeError.set('');
    this.api.costsRange(this.from, this.to).subscribe({
      next: (r) => { this.busy.set(false); this.custom.set(r); },
      error: (e) => { this.busy.set(false); this.custom.set(null); this.rangeError.set(e.error?.detail ?? tl('costs.berechnung_fehlgeschlagen')); },
    });
  }

  monthOption = computed(() => {
    const o = this.ov();
    this.theme.mode();
    if (!o) return null;
    const c = chartColors();
    return {
      animationDuration: 400,
      color: [DEVICE_COLORS[0], DEVICE_COLORS[4]],
      grid: { left: 52, right: 8, top: 34, bottom: 26 },
      legend: { top: 0, textStyle: { color: c.muted }, icon: 'circle', itemWidth: 9 },
      tooltip: {
        trigger: 'axis', axisPointer: { type: 'shadow' }, backgroundColor: c.deep, borderColor: c.edge, textStyle: { color: c.text },
        formatter: (ps: any[]) => `${ps[0].axisValueLabel}<br/>` + ps.map((p) => `${p.marker}${p.seriesName}: <b>${fmtEur(p.value)}</b>`).join('<br/>')
          + `<br/>${tl('chart.total')}: <b>${fmtEur(ps.reduce((a, p) => a + p.value, 0))}</b>`,
      },
      xAxis: { type: 'category', data: o.months.map((m) => monthFmt.format(new Date(m.month + '-15T12:00:00'))), axisTick: { show: false },
        axisLine: { lineStyle: { color: c.edge } }, axisLabel: { color: c.muted, hideOverlap: true } },
      yAxis: { type: 'value', axisLabel: { color: c.muted, formatter: (v: number) => `${v} €` }, splitLine: { lineStyle: { color: c.edge, type: 'dashed' } } },
      series: [
        { name: tl('costs.strom'), type: 'bar', stack: 'k', barMaxWidth: 26, data: o.months.map((m) => +m.electricity_cost.toFixed(2)) },
        { name: tl('costs.wasser'), type: 'bar', stack: 'k', barMaxWidth: 26, data: o.months.map((m) => +(m.water_cost ?? 0).toFixed(2)) },
      ],
    };
  });
}
