import { Component, DestroyRef, OnInit, computed, inject, signal } from '@angular/core';
import { ApiService, PowerHistory, PowerOverview, fmt, fmtEur } from '../core/api';
import { ThemeService } from '../core/session';
import { DEVICE_COLORS, EChart, chartColors } from '../ui/echart';

const RANGES = [{ key: '24h', label: '24 Std.' }, { key: '7d', label: '7 Tage' }, { key: '30d', label: '30 Tage' }];
const dateFmt = new Intl.DateTimeFormat('de-DE', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
const timeFmt = new Intl.DateTimeFormat('de-DE', { hour: '2-digit', minute: '2-digit' });
const dayFmt = new Intl.DateTimeFormat('de-DE', { day: '2-digit', month: '2-digit' });

@Component({
  selector: 'app-power',
  imports: [EChart],
  template: `
    @if (error()) { <p class="alert" role="alert">{{ error() }}</p> }
    @if (ov(); as o) {
      @if (o.demo) { <p class="alert warn">Demo-Modus: Die Werte sind simuliert.</p> }
      @if (!o.configured) {
        <p class="card muted">Noch keine Stromdaten konfiguriert. Bei den Geräten in der config.yaml <code>power</code> und <code>energy</code> (Measurement in der InfluxDB) eintragen.</p>
      } @else {
        <section class="tiles">
          <div class="card tile now">
            <span class="muted">Aktuell</span>
            <strong>{{ o.total_w === null ? '–' : fmtN(o.total_w, 0) }}<small> W</small></strong>
            <span class="muted sub">alle Geräte zusammen</span>
          </div>
          @for (t of tiles(o); track t.label) {
            <div class="card tile">
              <span class="muted">{{ t.label }}</span>
              <strong>{{ fmtN(t.kwh, 2) }}<small> kWh</small></strong>
              <span class="muted sub">{{ eur(t.cost) }}{{ t.note }}</span>
            </div>
          }
        </section>

        <section class="card">
          <div class="head">
            <h2>Leistung</h2>
            <div class="chips" role="group" aria-label="Zeitraum">
              @for (r of ranges; track r.key) { <button type="button" [class.on]="range() === r.key" (click)="setRange(r.key)">{{ r.label }}</button> }
            </div>
          </div>
          <div class="chart-box">
            @if (powerOption(); as opt) { <app-echart [option]="opt" /> }
          </div>
        </section>

        <div class="two">
          <section class="card">
            <h2>Verbrauch pro Tag</h2>
            <div class="chart-box small">@if (dailyOption(); as opt) { <app-echart [option]="opt" /> }</div>
          </section>
          <section class="card">
            <h2>Anteil im Monat</h2>
            <div class="chart-box small">@if (shareOption(); as opt) { <app-echart [option]="opt" /> }</div>
          </section>
        </div>

        <section class="card">
          <h2>Pro Gerät</h2>
          <div class="table-wrap">
            <table>
              <thead><tr><th>Gerät</th><th>Jetzt</th><th>Heute</th><th>7 Tage</th><th>Monat</th><th>Kosten Monat</th></tr></thead>
              <tbody>
                @for (r of o.devices; track r.key; let i = $index) {
                  <tr>
                    <td><i class="dot" [style.background]="color(i)"></i>{{ r.name }}</td>
                    <td>{{ r.power_w === null ? '–' : fmtN(r.power_w, 0) + ' W' }}</td>
                    <td>{{ r.has_energy ? fmtN(r.today, 2) + ' kWh' : '–' }}</td>
                    <td>{{ r.has_energy ? fmtN(r.week, 2) + ' kWh' : '–' }}</td>
                    <td>{{ r.has_energy ? fmtN(r.month, 2) + ' kWh' : '–' }}</td>
                    <td>{{ r.has_energy ? eur(r.month_cost) : '–' }}</td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
          <p class="muted small">
            @if (o.price !== null) { Strompreis {{ fmtN(o.price * 100, 1) }} ct/kWh{{ o.price_dynamic ? ' aktuell (dynamisch aus ioBroker, Kosten stundengenau bewertet)' : ' (fest, config.yaml)' }}. }
            Verbrauch aus den Energiezählern, Tage nach lokaler Zeit.</p>
        </section>
      }
    } @else if (!error()) {
      <p class="muted">Lade Stromdaten …</p>
    }
  `,
  styles: `
    h1 { font-size: 1.9rem; margin-bottom: 18px; }
    h2 { font-size: 1.1rem; margin-bottom: 12px; }
    .alert { padding: 12px 16px; border-radius: 14px; background: var(--card); border: 1px solid var(--alarm); }
    .alert.warn { border-color: var(--warn); }
    .card { margin-bottom: 18px; }
    .tiles { display: grid; gap: 14px; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); margin-bottom: 18px; }
    .tile { display: grid; gap: 2px; padding: 16px; margin: 0; }
    .tile strong { font-family: var(--font-display); font-size: 1.9rem; letter-spacing: -0.02em; }
    .tile small { font-size: 0.95rem; font-weight: 500; color: var(--muted); }
    .tile.now strong { color: var(--accent); }
    .sub { font-size: 0.85rem; }
    .head { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 8px; }
    .head h2 { margin: 0; }
    .chips { display: flex; gap: 8px; }
    .chips button { background: transparent; border: 1px solid var(--card-edge); border-radius: 999px; padding: 6px 14px; min-height: 40px; color: var(--muted); }
    .chips button.on { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); font-weight: 700; }
    .chart-box { height: 300px; }
    .chart-box.small { height: 280px; }
    .two { display: grid; gap: 18px; grid-template-columns: 3fr 2fr; }
    .table-wrap { overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; font-size: 0.95rem; }
    th { text-align: left; font-weight: 500; color: var(--muted); padding: 6px 14px 10px 0; white-space: nowrap; }
    td { padding: 10px 14px 10px 0; border-top: 1px solid var(--card-edge); white-space: nowrap; }
    .dot { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 8px; }
    .small { font-size: 0.85rem; margin: 12px 0 0; }
    code { font-size: 0.9em; }
    @media (max-width: 860px) { .two { grid-template-columns: 1fr; } .tile strong { font-size: 1.5rem; } }
  `,
})
export class PowerPage implements OnInit {
  private api = inject(ApiService);
  private theme = inject(ThemeService);
  private destroyRef = inject(DestroyRef);
  ranges = RANGES;
  range = signal('24h');
  ov = signal<PowerOverview | null>(null);
  hist = signal<PowerHistory | null>(null);
  error = signal('');
  fmtN = fmt;
  eur = fmtEur;
  color = (i: number) => DEVICE_COLORS[i % DEVICE_COLORS.length];

  ngOnInit() {
    this.loadOverview();
    this.setRange('24h');
    const t = setInterval(() => this.loadOverview(), 30_000);
    this.destroyRef.onDestroy(() => clearInterval(t));
  }

  private loadOverview() {
    this.api.powerOverview().subscribe({
      next: (o) => { this.ov.set(o); this.error.set(''); },
      error: (e) => this.error.set(e.error?.detail ?? 'Die Stromdaten konnten nicht geladen werden.'),
    });
  }

  setRange(r: string) {
    this.range.set(r);
    this.api.powerHistory(r).subscribe({ next: (h) => this.hist.set(h), error: () => this.hist.set(null) });
  }

  tiles(o: PowerOverview) {
    const p = o.periods;
    return [
      { label: 'Heute', ...p.today, note: '' },
      { label: 'Gestern', ...p.yesterday, note: '' },
      { label: '7 Tage', ...p.week, note: '' },
      { label: 'Monat', ...p.month, note: o.projection ? ` · Prognose ${fmt(o.projection.kwh, 0)} kWh` : '' },
    ];
  }

  powerOption = computed(() => {
    const h = this.hist();
    this.theme.mode();
    if (!h) return null;
    const c = chartColors();
    const long = h.end - h.start > 2 * 86400_000;
    return {
      animationDuration: 400,
      color: DEVICE_COLORS,
      grid: { left: 46, right: 12, top: 36, bottom: 28 },
      legend: { top: 0, textStyle: { color: c.muted }, icon: 'circle', itemWidth: 9 },
      tooltip: {
        trigger: 'axis', backgroundColor: c.deep, borderColor: c.edge, textStyle: { color: c.text },
        formatter: (ps: any[]) => {
          const total = ps.reduce((a, p) => a + p.value[1], 0);
          return `${dateFmt.format(ps[0].value[0])}<br/>` +
            ps.filter((p) => p.value[1] > 0).map((p) => `${p.marker}${p.seriesName}: <b>${fmt(p.value[1], 0)} W</b>`).join('<br/>') +
            `<br/>Summe: <b>${fmt(total, 0)} W</b>`;
        },
      },
      xAxis: { type: 'time', axisLine: { lineStyle: { color: c.edge } }, axisTick: { show: false },
        axisLabel: { color: c.muted, hideOverlap: true, formatter: (v: number) => (long ? dayFmt.format(v) : timeFmt.format(v)) }, splitLine: { show: false } },
      yAxis: { type: 'value', axisLabel: { color: c.muted, formatter: (v: number) => `${v} W` }, splitLine: { lineStyle: { color: c.edge, type: 'dashed' } } },
      series: h.series.map((s) => ({
        name: s.name, type: 'line', stack: 'total', data: s.points, showSymbol: false, smooth: 0.15,
        lineStyle: { width: 1 }, areaStyle: { opacity: 0.75 },
      })),
    };
  });

  dailyOption = computed(() => {
    const o = this.ov();
    this.theme.mode();
    if (!o) return null;
    const c = chartColors();
    return {
      animationDuration: 400,
      color: DEVICE_COLORS,
      grid: { left: 44, right: 8, top: 34, bottom: 26 },
      legend: { top: 0, textStyle: { color: c.muted }, icon: 'circle', itemWidth: 9 },
      tooltip: {
        trigger: 'axis', axisPointer: { type: 'shadow' }, backgroundColor: c.deep, borderColor: c.edge, textStyle: { color: c.text },
        formatter: (ps: any[]) => {
          const total = ps.reduce((a, p) => a + (p.value ?? 0), 0);
          return `${ps[0].axisValueLabel}<br/>` + ps.filter((p) => p.value > 0).map((p) => `${p.marker}${p.seriesName}: <b>${fmt(p.value, 2)} kWh</b>`).join('<br/>') +
            `<br/>Summe: <b>${fmt(total, 2)} kWh</b> (${fmtEur(o.daily[ps[0].dataIndex]?.cost ?? 0)})`;
        },
      },
      xAxis: { type: 'category', data: o.daily.map((d) => dayFmt.format(new Date(d.date + 'T12:00:00'))), axisTick: { show: false },
        axisLine: { lineStyle: { color: c.edge } }, axisLabel: { color: c.muted, hideOverlap: true } },
      yAxis: { type: 'value', axisLabel: { color: c.muted, formatter: (v: number) => `${v}` }, name: 'kWh', nameTextStyle: { color: c.muted },
        splitLine: { lineStyle: { color: c.edge, type: 'dashed' } } },
      series: o.devices.map((d) => ({ name: d.name, type: 'bar', stack: 'total', barMaxWidth: 18, data: o.daily.map((x) => x.devices[d.key] ?? 0) })),
    };
  });

  shareOption = computed(() => {
    const o = this.ov();
    this.theme.mode();
    if (!o) return null;
    const c = chartColors();
    return {
      animationDuration: 400,
      color: DEVICE_COLORS,
      tooltip: { trigger: 'item', backgroundColor: c.deep, borderColor: c.edge, textStyle: { color: c.text },
        formatter: (p: any) => `${p.marker}${p.name}: <b>${fmt(p.value, 2)} kWh</b> (${fmt(p.percent, 0)} %)` },
      legend: { bottom: 0, textStyle: { color: c.muted }, icon: 'circle', itemWidth: 9 },
      series: [{
        type: 'pie', radius: ['52%', '76%'], center: ['50%', '44%'], label: { show: false },
        itemStyle: { borderColor: 'transparent', borderWidth: 2 },
        data: o.devices.filter((d) => d.month > 0).map((d) => ({ name: d.name, value: +d.month.toFixed(3) })),
      }],
    };
  });
}
