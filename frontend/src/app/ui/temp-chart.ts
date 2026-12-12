import { Component, DestroyRef, ElementRef, afterNextRender, effect, inject, input, output, viewChild } from '@angular/core';
import { tl } from '../core/i18n';
import { dtf } from '../core/i18n';
import * as echarts from 'echarts/core';
import { LineChart } from 'echarts/charts';
import { DataZoomComponent, GridComponent, MarkAreaComponent, MarkLineComponent, TooltipComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import { AlarmMarker, JournalMarker, Limits, Point, WcMarker, fmt } from '../core/api';
import { alarmBandSeries, alarmTooltip, alarmsAt } from '../core/alarm-markers';
import { markerSeries, markerTooltip, markersNear } from '../core/journal';
import { markTarget, wcBandSeries, wcNear, wcPeriodAt, wcSeries, wcTooltip } from '../core/wc-markers';
import { tempUnit, toU, uSym } from '../core/units';
import { ThemeService } from '../core/session';

echarts.use([LineChart, GridComponent, TooltipComponent, MarkAreaComponent, MarkLineComponent, DataZoomComponent, CanvasRenderer]);

const dateFmt: { format(d: Date | number): string } = { format: (d) => dtf({ day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }).format(d) };
const timeFmt: { format(d: Date | number): string } = { format: (d) => dtf({ hour: '2-digit', minute: '2-digit' }).format(d) };
const dayFmt: { format(d: Date | number): string } = { format: (d) => dtf({ day: '2-digit', month: '2-digit' }).format(d) };

@Component({
  selector: 'app-temp-chart',
  template: '<div #host class="host"></div>',
  styles: ':host { display: block; width: 100%; height: 100%; } .host { width: 100%; height: 100%; }',
})
export class TempChart {
  points = input.required<Point[]>();
  limits = input<Limits | null>(null);
  compact = input(false);
  /** Heizphasen [an, aus] in ms: als Streifen am unteren Rand */
  heating = input<[number, number][]>([]);
  /** Tagebucheinträge als senkrechte Markierungen; Klick meldet die Eintrags-ID */
  markers = input<JournalMarker[]>([]);
  markerClick = output<number>();
  /** Eingetragene Wasserwechsel als Linien mit Tropfen; Klick meldet die ID des Wechsels */
  wcChanges = input<WcMarker[]>([]);
  /** Zeiträume des Wasserwechsel-Modus [an, aus] in ms: als Band über die volle Höhe */
  wcPeriods = input<[number, number][]>([]);
  wcClick = output<number>();
  /** Alarm-Abschnitte (Temperatur rot, Störungen grau) als Band über die volle Höhe */
  alarms = input<AlarmMarker[]>([]);

  private host = viewChild.required<ElementRef<HTMLDivElement>>('host');
  private theme = inject(ThemeService);
  private chart?: echarts.ECharts;

  constructor() {
    const destroyRef = inject(DestroyRef);
    afterNextRender(() => {
      this.chart = echarts.init(this.host().nativeElement);
      const ro = new ResizeObserver(() => this.chart?.resize());
      ro.observe(this.host().nativeElement);
      destroyRef.onDestroy(() => { ro.disconnect(); this.chart?.dispose(); });
      this.chart.on('click', (p: any) => {
        const hit = markTarget(p);
        if (hit) (hit.kind === 'wc' ? this.wcClick : this.markerClick).emit(hit.id);
      });
      this.render();
    });
    effect(() => {
      this.points(); this.limits(); this.compact(); this.heating(); this.markers(); this.wcChanges(); this.wcPeriods(); this.alarms(); this.theme.mode(); tempUnit();
      this.render();
    });
  }

  private css(name: string) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  private render() {
    if (!this.chart) return;
    // Server liefert °C, angezeigt wird in der gewählten Einheit
    const pts: Point[] = this.points().map(([t, v]) => [t, toU(v)]);
    const raw = this.limits();
    const lim = raw ? { ...raw, min: toU(raw.min), max: toU(raw.max), target: raw.target != null ? toU(raw.target) : raw.target } : null;
    const compact = this.compact();
    const accent = this.css('--accent');
    const muted = this.css('--muted');
    const edge = this.css('--card-edge');

    const vals = pts.map((p) => p[1]);
    const lo = Math.min(...vals, lim?.min ?? Infinity);
    const hi = Math.max(...vals, lim?.max ?? -Infinity);
    const pad = 0.3;
    const span = pts.length > 1 ? pts[pts.length - 1][0] - pts[0][0] : 0;
    const longSpan = span > 2 * 86400_000;
    const yMin = Math.floor((lo - pad) * 2) / 2;
    const yMax = Math.ceil((hi + pad) * 2) / 2;
    const heat = this.heating();
    const heatTop = yMin + (yMax - yMin) * (compact ? 0.08 : 0.05);
    const heatColor = this.css('--warn');

    this.chart.setOption(
      {
        animationDuration: 500,
        grid: compact ? { left: 8, right: 8, top: 10, bottom: 22 } : { left: 44, right: 14, top: 18, bottom: 56 },
        tooltip: {
          trigger: 'axis',
          backgroundColor: this.css('--deep'),
          borderColor: edge,
          textStyle: { color: this.css('--text') },
          formatter: (p: any) => {
            const x = p[0].value[0];
            const on = this.heating().some(([a, b]) => a <= x && x <= b);
            const tol = Math.max(span / 100, 15 * 60_000);
            const near = markerTooltip(markersNear(this.markers(), x, tol));
            const wc = wcTooltip(wcNear(this.wcChanges(), x, tol), wcPeriodAt(this.wcPeriods(), x));
            const alarms = alarmTooltip(alarmsAt(this.alarms(), x));
            return `${dateFmt.format(x)}<br/><b>${fmt(p[0].value[1], 2)} ${uSym()}</b>${on ? '<br/>' + tl('heat.chart_on') : ''}${alarms}${wc}${near}`;
          },
        },
        xAxis: {
          type: 'time',
          axisLine: { lineStyle: { color: edge } },
          axisTick: { show: false },
          axisLabel: {
            color: muted,
            hideOverlap: true,
            formatter: (v: number) => (longSpan ? dayFmt.format(v) : timeFmt.format(v)),
          },
          splitLine: { show: false },
        },
        yAxis: {
          type: 'value',
          show: !compact,
          min: yMin,
          max: yMax,
          axisLabel: { color: muted, formatter: (v: number) => fmt(v, 1) },
          splitLine: { lineStyle: { color: edge, type: 'dashed' } },
        },
        dataZoom: compact ? [] : [{ type: 'inside', filterMode: 'none' }],
        series: [
          {
            type: 'line',
            data: pts,
            showSymbol: false,
            smooth: 0.25,
            lineStyle: { width: 2.5, color: accent },
            areaStyle: {
              color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                { offset: 0, color: accent + '55' },
                { offset: 1, color: accent + '00' },
              ]),
            },
            markLine: lim?.target != null
              ? { silent: true, symbol: 'none', lineStyle: { type: 'dashed', color: muted }, data: [{ yAxis: lim.target }],
                  label: { show: !compact, color: muted, formatter: tl('format.target', { v: fmt(lim.target) + ' ' + uSym() }), position: 'insideEndTop' } }
              : undefined,
            markArea: lim
              ? { silent: true, itemStyle: { color: this.css('--band') }, data: [[{ yAxis: lim.min }, { yAxis: lim.max }]] }
              : undefined,
          },
          ...(heat.length ? [{
            type: 'line', data: [], silent: true, name: tl('heat.title'),
            markArea: { silent: true, itemStyle: { color: heatColor, opacity: 0.75 },
              data: heat.map(([a, b]) => [{ xAxis: a, yAxis: yMin }, { xAxis: b, yAxis: heatTop }]) },
          }] : []),
          ...alarmBandSeries(this.alarms(), pts.length ? [pts[0][0], pts[pts.length - 1][0]] : undefined,
            [yMax - (yMax - yMin) * (compact ? 0.06 : 0.035), yMax]),
          ...wcBandSeries(this.wcPeriods()),
          ...wcSeries(this.wcChanges(), compact),
          ...markerSeries(this.markers(), compact),
        ],
      },
      true,
    );
  }
}
