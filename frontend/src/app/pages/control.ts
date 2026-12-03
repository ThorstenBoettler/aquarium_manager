import { Component, DestroyRef, OnInit, computed, inject, signal } from '@angular/core';
import { ControlStore } from '../core/controls';
import { DeviceList } from '../ui/device-list';
import { RouterLink } from '@angular/router';

@Component({
  selector: 'app-control',
  imports: [DeviceList, RouterLink],
  template: `
    <h1>Steuerung</h1>

    @if (store.failed()) { <p class="alert alarm" role="alert">Der Server ist nicht erreichbar.</p> }
    @if (store.data(); as c) {
      @if (!c.iobroker_ok) {
        <p class="alert alarm" role="alert">ioBroker ist nicht erreichbar. Die angezeigten Zustände sind nicht aktuell. URL und Zugangsdaten in der config.yaml prüfen.</p>
      }
      @if (c.failsafe.tripped) { <p class="alert alarm" role="alert">Sicherheitsabschaltung aktiv: Der Heizstab ist gesperrt, bis die Temperatur wieder unter {{ c.failsafe.release }} °C liegt.</p> }
      @if (c.log_error) { <p class="alert">{{ c.log_error }}</p> }
      @if (c.demo) { <p class="alert">Demo-Modus: Es werden keine echten Geräte geschaltet.</p> }
    }
    @if (store.error()) { <p class="alert alarm" role="alert">{{ store.error() }}</p> }

    @if (store.data(); as c) {
      <div class="grid">
        <section class="card">
          <h2>Geräte</h2>
          <app-device-list />
        </section>

        @if (c.pump; as p) {
          <section class="card pump">
            <h2>{{ p.name }}</h2>
            <div class="speed"><span class="num">{{ shown() }}</span><span class="unit">%</span></div>
            <input type="range" [min]="p.min" [max]="p.max" step="1" [value]="shown()" aria-label="Drehzahl in Prozent"
                   [disabled]="store.busy().has('pump') || p.speed === null"
                   (input)="drag.set(+$any($event.target).value)" (change)="release(+$any($event.target).value)" />
            <div class="presets">
              @for (v of presets(p.min, p.max); track v) {
                <button type="button" [class.on]="shown() === v" [disabled]="store.busy().has('pump')" (click)="release(v)">{{ v }} %</button>
              }
            </div>
            <p class="muted small">Der Wert wird beim Loslassen gesendet.</p>
            @if (c.pump_schedule; as ps) {
              <p class="muted small plan">Pumpenplan{{ ps.next_change ? ': ' + ps.next_percent + ' % ' + planWhen(ps.next_change) : ' aktiv' }}{{ ps.override ? ' · manuell übersteuert' : '' }} · <a routerLink="/zeitplaene">Zeitpläne</a></p>
            }
          </section>
        }

        @if (c.feeding; as f) {
          <section class="card feed" [class.active]="f.active">
            <h2>Fütterung</h2>
            @if (f.active) {
              <div class="speed"><span class="num">{{ clock() }}</span><span class="unit">min</span></div>
              <p class="muted">Fütterungsmodus läuft.</p>
              <button class="btn stop" type="button" [disabled]="store.busy().has('feeding')" (click)="store.feed(false)">Abbrechen</button>
            } @else {
              <p class="muted">Startet den Fütterungsmodus der Strömungspumpe.</p>
              <button class="btn" type="button" [disabled]="store.busy().has('feeding') || f.active === null" (click)="store.feed(true)">Fütterung starten</button>
            }
          </section>
        }
      </div>
      <p class="muted"><a routerLink="/zeitplaene">Zeitpläne</a> · <a routerLink="/protokoll">Schaltprotokoll</a> · <a routerLink="/einstellungen">Einstellungen</a></p>
    } @else if (!store.failed()) {
      <p class="muted">Lade Geräte …</p>
    }
  `,
  styles: `
    h1 { font-size: 1.9rem; margin-bottom: 18px; }
    h2 { font-size: 1.1rem; margin-bottom: 6px; }
    .alert { margin: 0 0 12px; padding: 12px 16px; border-radius: 14px; background: var(--card); border: 1px solid var(--warn); }
    .alert.alarm { border-color: var(--alarm); }
    .grid { display: grid; gap: 18px; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); align-items: start; margin-bottom: 18px; }
    .speed { display: flex; align-items: baseline; gap: 4px; margin: 10px 0 8px; font-family: var(--font-display); }
    .num { font-size: 3rem; font-weight: 700; letter-spacing: -0.03em; }
    .unit { font-size: 1.2rem; color: var(--muted); }
    input[type='range'] { width: 100%; height: 44px; accent-color: var(--accent); }
    .presets { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 6px; }
    .presets button { background: transparent; border: 1px solid var(--card-edge); border-radius: 999px; padding: 8px 16px; min-height: 44px; color: var(--muted); }
    .presets button.on { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); font-weight: 700; }
    .small { font-size: 0.85rem; margin: 10px 0 0; }
    .feed p { margin: 6px 0 14px; }
    .feed.active { border-color: var(--accent); }
    .btn.stop { background: transparent; color: var(--text); border: 1px solid var(--card-edge); }
    a { color: var(--accent); }
    .plan { margin-top: 4px; }
  `,
})
export class Control implements OnInit {
  store = inject(ControlStore);
  private destroyRef = inject(DestroyRef);
  drag = signal<number | null>(null);
  private now = signal(Date.now());

  shown = computed(() => this.drag() ?? Math.round(this.store.data()?.pump?.speed ?? 0));

  clock = computed(() => {
    const f = this.store.data()?.feeding;
    const elapsed = (this.now() - this.store.receivedAt()) / 1000;
    const s = Math.max(0, Math.round((f?.remaining_s ?? 0) - elapsed));
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
  });

  ngOnInit() {
    this.store.watch(this.destroyRef);
    const t = setInterval(() => this.now.set(Date.now()), 1000);
    this.destroyRef.onDestroy(() => clearInterval(t));
  }

  release(v: number) {
    this.drag.set(v);
    this.store.setSpeed(v);
    setTimeout(() => this.drag.set(null), 1500);
  }

  planWhen(ms: number) {
    const t = new Date(ms), tm = t.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' });
    return t.toDateString() === new Date().toDateString() ? `um ${tm}` : `am ${t.toLocaleDateString('de-DE', { weekday: 'short' })} ${tm}`;
  }

  presets(min: number, max: number) {
    return [0, 25, 50, 75, 100].filter((v) => v >= min && v <= max);
  }
}
