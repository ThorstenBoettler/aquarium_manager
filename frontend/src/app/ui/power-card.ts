import { Component, DestroyRef, OnInit, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { ApiService, PowerHistory, PowerOverview, fmt, fmtEur } from '../core/api';
import { ThemeService } from '../core/session';
import { DEVICE_COLORS, EChart, chartColors } from './echart';
import { PowerGauge } from './power-gauge';

const SCALE = [50, 100, 150, 200, 250, 300, 400, 500, 600, 800, 1000, 1500, 2000, 3000, 5000, 10000];
const timeFmt = new Intl.DateTimeFormat('de-DE', { hour: '2-digit', minute: '2-digit' });

/** Stromverbrauch auf der Übersicht: Ring mit Geräteanteilen, Aufschlüsselung und 24-Stunden-Verlauf. */
@Component({
  selector: 'app-power-card',
  imports: [PowerGauge, EChart, RouterLink],
  template: `
    @if (ov(); as o) {
      @if (o.configured) {
        <article class="card">
          <h2>Stromverbrauch</h2>
          <div class="top">
            <app-power-gauge [parts]="parts()" [max]="scale()" [total]="o.total_w" />
            <ul class="legend">
              @for (d of o.devices; track d.key; let i = $index) {
                <li [class.idle]="!d.power_w">
                  <i [style.background]="color(i)"></i>
                  <span class="name">{{ d.name }}</span>
                  <b>{{ d.power_w === null ? '–' : fmtN(d.power_w, 0) + ' W' }}</b>
                </li>
              }
            </ul>
          </div>
          @if (chartOption(); as opt) { <div class="chart" aria-label="Leistung der letzten 24 Stunden"><app-echart [option]="opt" /></div> }
          <p class="muted foot">Heute {{ fmtN(o.periods.today.kwh, 2) }} kWh · {{ eur(o.periods.today.cost) }}
            · <a routerLink="/strom">Verbrauch</a> · <a routerLink="/strom/kosten">Kosten</a></p>
        </article>
      }
    }
  `,
  styles: `
    :host { display: block; }
    :host(:empty) { display: none; }
    h2 { font-size: 1.1rem; margin-bottom: 8px; }
    .top { display: grid; grid-template-columns: minmax(200px, 260px) 1fr; gap: 18px; align-items: center; }
    .legend { list-style: none; margin: 0; padding: 0; display: grid; gap: 2px; }
    .legend li { display: flex; align-items: center; gap: 10px; padding: 8px 0; border-top: 1px solid var(--card-edge); }
    .legend li:first-child { border-top: 0; }
    .legend i { width: 11px; height: 11px; border-radius: 50%; flex: none; }
    .legend .name { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .legend b { font-family: var(--font-display); font-weight: 700; }
    .legend li.idle { opacity: 0.55; }
    .chart { height: 130px; margin-top: 10px; }
    .foot { font-size: 0.88rem; margin: 10px 0 0; }
    .foot a { color: var(--accent); }
    @media (max-width: 560px) { .top { grid-template-columns: 1fr; } }
  `,
})
export class PowerCard implements OnInit {
  private api = inject(ApiService);
  private theme = inject(ThemeService);
  private destroyRef = inject(DestroyRef);
  ov = signal<PowerOverview | null>(null);
  hist = signal<PowerHistory | null>(null);
  fmtN = fmt;
  eur = fmtEur;
  color = (i: number) => DEVICE_COLORS[i % DEVICE_COLORS.length];

  parts = computed(() => (this.ov()?.devices ?? []).map((d, i) => ({ name: d.name, value: d.power_w ?? 0, color: this.color(i) })));

  /** Skala: stabil nach der Spitze der letzten 24 Stunden, damit der Ring nicht bei jedem Heizvorgang springt. */
  scale = computed(() => {
    const h = this.hist();
    let peak = this.ov()?.total_w ?? 0;
    if (h?.series.length) {
      for (let i = 0; i < h.series[0].points.length; i++) peak = Math.max(peak, h.series.reduce((a, s) => a + (s.points[i]?.[1] ?? 0), 0));
    }
    return SCALE.find((s) => s >= peak * 1.1) ?? Math.ceil((peak * 1.1) / 1000) * 1000;
  });

  ngOnInit() {
    this.loadOverview();
    this.loadHistory();
    const a = setInterval(() => this.loadOverview(), 30_000);
    const b = setInterval(() => this.loadHistory(), 300_000);
    this.destroyRef.onDestroy(() => { clearInterval(a); clearInterval(b); });
  }

  private loadOverview() { this.api.powerOverview().subscribe({ next: (o) => this.ov.set(o), error: () => this.ov.set(null) }); }
  private loadHistory() { this.api.powerHistory('24h').subscribe({ next: (h) => this.hist.set(h), error: () => this.hist.set(null) }); }

  chartOption = computed(() => {
    const h = this.hist();
    this.theme.mode();
    if (!h || !h.series.length) return null;
    const c = chartColors();
    return {
      animationDuration: 400,
      color: DEVICE_COLORS,
      grid: { left: 8, right: 8, top: 8, bottom: 22 },
      tooltip: {
        trigger: 'axis', backgroundColor: c.deep, borderColor: c.edge, textStyle: { color: c.text },
        formatter: (ps: any[]) => `${timeFmt.format(ps[0].value[0])}<br/>` + ps.filter((p) => p.value[1] > 0).map((p) => `${p.marker}${p.seriesName}: <b>${fmt(p.value[1], 0)} W</b>`).join('<br/>')
          + `<br/>Summe: <b>${fmt(ps.reduce((a, p) => a + p.value[1], 0), 0)} W</b>`,
      },
      xAxis: { type: 'time', axisLine: { lineStyle: { color: c.edge } }, axisTick: { show: false }, splitLine: { show: false },
        axisLabel: { color: c.muted, hideOverlap: true, formatter: (v: number) => timeFmt.format(v) } },
      yAxis: { type: 'value', show: false },
      series: h.series.map((s) => ({ name: s.name, type: 'line', stack: 'total', data: s.points, showSymbol: false, smooth: 0.15, lineStyle: { width: 1 }, areaStyle: { opacity: 0.75 } })),
    };
  });
}
