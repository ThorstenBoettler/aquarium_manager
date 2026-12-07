import { Component, DestroyRef, ElementRef, afterNextRender, effect, inject, input, output, viewChild } from '@angular/core';
import * as echarts from 'echarts/core';
import { BarChart, LineChart, PieChart } from 'echarts/charts';
import { GridComponent, LegendComponent, MarkAreaComponent, MarkLineComponent, TooltipComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';

echarts.use([LineChart, BarChart, PieChart, GridComponent, TooltipComponent, LegendComponent, MarkLineComponent, MarkAreaComponent, CanvasRenderer]);

/** Gleiche Farbe pro Gerät in allen Diagrammen. */
export const DEVICE_COLORS = ['#35d0c0', '#f2a65a', '#f0d56e', '#9b8cff', '#5aa9ff', '#ff8fa3', '#8fd36b'];

export function chartColors() {
  const css = (n: string) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  return { text: css('--text'), muted: css('--muted'), edge: css('--card-edge'), deep: css('--deep') };
}

/** Allgemeines ECharts-Feld: Parent liefert die komplette Option. */
@Component({
  selector: 'app-echart',
  template: '<div #host class="host"></div>',
  styles: ':host { display: block; width: 100%; height: 100%; } .host { width: 100%; height: 100%; }',
})
export class EChart {
  option = input.required<echarts.EChartsCoreOption>();
  /** Klick auf eine Markierungslinie mit ID (z. B. Tagebucheintrag) */
  markClick = output<number>();
  private host = viewChild.required<ElementRef<HTMLDivElement>>('host');
  private chart?: echarts.ECharts;

  constructor() {
    const destroyRef = inject(DestroyRef);
    afterNextRender(() => {
      this.chart = echarts.init(this.host().nativeElement);
      const ro = new ResizeObserver(() => this.chart?.resize());
      ro.observe(this.host().nativeElement);
      destroyRef.onDestroy(() => { ro.disconnect(); this.chart?.dispose(); });
      this.chart.on('click', (p: any) => { if (p.componentType === 'markLine' && p.data?.id) this.markClick.emit(Number(p.data.id)); });
      this.chart.setOption(this.option(), true);
    });
    effect(() => { const o = this.option(); this.chart?.setOption(o, true); });
  }
}
