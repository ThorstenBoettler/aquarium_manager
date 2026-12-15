import { Component, computed, inject } from '@angular/core';
import { dtf, t, tl } from '../core/i18n';
import { HeatingInfo, fmtT } from '../core/api';
import { uSym } from '../core/units';
import { ControlStore } from '../core/controls';
import { Session } from '../core/session';

const tm: { format(d: Date | number): string } = { format: (d) => dtf({ hour: '2-digit', minute: '2-digit' }).format(d) };

/** Status der temperaturgeführten Heizung: Zustand, Soll/Ist, Laufzeit und „Regelung fortsetzen“. */
@Component({
  selector: 'app-heating-card',
  template: `
    @if (h(); as h) {
      <article class="card heat" [attr.data-state]="h.state">
        <header>
          <h2>{{ tr('heat.title') }}</h2>
          <span class="badge" [class.on]="h.on">{{ h.on === null ? tr('device_list.status_unbekannt') : h.on ? tr('heat.badge_on') : tr('heat.badge_off') }}</span>
        </header>
        <dl>
          <div><dt>{{ tr('heat.target') }}</dt><dd>{{ fmtN(h.target) }} {{ uSym() }}</dd></div>
          <div><dt>{{ tr('heat.actual') }}</dt><dd>{{ h.temp === null || h.state === 'sensor' ? '–' : fmtN(h.temp) + ' ' + uSym() }}</dd></div>
        </dl>
        <p class="state" role="status">{{ stateText(h) }}</p>
        @if (h.on && h.on_since && h.state !== 'sensor') { <p class="muted small">{{ runText(h) }}</p> }
        @else if (h.extended) { <p class="muted small">{{ tr('heat.extended', { n: h.limit_min }) }}</p> }
        @if ((h.state === 'pause' || h.lock) && session.canEdit()) {
          <button class="btn" type="button" [disabled]="store.busy().has('heating')" (click)="store.resumeHeating()">{{ tr('heat.resume') }}</button>
        }
      </article>
    }
  `,
  styles: `
    header { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 10px; }
    h2 { font-size: 1.1rem; margin: 0; }
    .badge { font-size: 0.85rem; padding: 3px 10px; border-radius: 999px; border: 1px solid var(--card-edge); color: var(--muted); }
    .badge.on { background: var(--warn); border-color: var(--warn); color: #2a1a02; font-weight: 700; }
    dl { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin: 0 0 8px; }
    dt { color: var(--muted); font-size: 0.9rem; }
    dd { margin: 2px 0 0; font-family: var(--font-display); font-weight: 700; font-size: 1.35rem; }
    .state { margin: 6px 0 2px; font-weight: 500; }
    .heat[data-state='no_data'] .state, .heat[data-state='sensor'] .state, .heat[data-state='locked'] .state, .heat[data-state='failsafe'] .state { color: var(--alarm); }
    .heat[data-state='pause'] .state, .heat[data-state='waterchange'] .state, .heat[data-state='feeding'] .state { color: var(--warn); }
    .heat[data-state='no_data'], .heat[data-state='sensor'], .heat[data-state='locked'], .heat[data-state='failsafe'] { border-color: var(--alarm); }
    .small { margin: 0; font-size: 0.88rem; }
    .btn { margin-top: 10px; }
  `,
})
export class HeatingCard {
  protected readonly tr = t;
  store = inject(ControlStore);
  session = inject(Session);
  fmtN = fmtT;
  uSym = uSym;
  h = computed(() => this.store.data()?.heating ?? null);

  stateText(h: HeatingInfo): string {
    const band = { lo: fmtT(h.target - h.hysteresis, 1), hi: fmtT(h.target + h.hysteresis, 1) };
    switch (h.state) {
      case 'heating': return tl('heat.s_heating', band);
      case 'idle': return tl('heat.s_idle', band);
      case 'pause': return tl(h.pause_scene ? 'heat.s_pause_scene' : 'heat.s_pause', { t: h.pause_until ? tm.format(h.pause_until) : '', name: h.pause_scene ?? '' });
      case 'locked': {
        const l = h.lock;
        if (!l) return tl('heat.s_locked_short');
        return tl('heat.s_locked', { n: l.run_min, m: l.limit_min }) + (l.retry_at ? ' ' + tl('heat.retry', { t: tm.format(l.retry_at) }) : '');
      }
      case 'no_data': return tl('heat.s_no_data');
      case 'sensor': return tl(h.on_fault === 'off' ? 'heat.s_sensor_off' : 'heat.s_sensor');
      case 'failsafe': return tl('heat.s_failsafe');
      case 'waterchange': return tl('heat.s_waterchange');
      case 'feeding': return tl('heat.s_feeding');
      case 'unknown': return tl('heat.s_unknown');
      default: return '';
    }
  }

  runText(h: HeatingInfo): string {
    const m = Math.max(0, Math.floor((Date.now() - (h.on_since ?? Date.now())) / 60000));
    return tl(h.extended ? 'heat.run_extended' : 'heat.run', { n: m, m: h.limit_min });
  }
}
