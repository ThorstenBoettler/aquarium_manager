import { Component, inject, signal } from '@angular/core';
import { DeviceInfo } from '../core/api';
import { ControlStore } from '../core/controls';

const tm = new Intl.DateTimeFormat('de-DE', { hour: '2-digit', minute: '2-digit' });

@Component({
  selector: 'app-device-list',
  template: `
    @if (store.data(); as c) {
      <ul>
        @for (d of c.devices; track d.key) {
          <li>
            <div class="info">
              <strong>{{ d.name }}</strong>
              <span class="muted" [class.on]="d.on">{{ d.on === null ? 'Status unbekannt' : d.on ? 'An' : 'Aus' }}{{ since(d.changed) }}</span>
              @if (hint(d); as h) { <span class="hint">{{ h }}</span> }
            </div>

            @if (confirming() === d.key) {
              <div class="confirm" role="alertdialog" [attr.aria-label]="d.name + ' ausschalten?'">
                <span>{{ d.name }} ausschalten?</span>
                <button type="button" class="danger" (click)="confirm(d.key)">Ausschalten</button>
                <button type="button" class="ghost" (click)="confirming.set(null)">Abbrechen</button>
              </div>
            } @else {
              <button type="button" role="switch" class="switch" [class.busy]="store.busy().has(d.key)"
                      [attr.aria-checked]="d.on === true" [attr.aria-label]="d.name"
                      [disabled]="d.on === null || store.busy().has(d.key)" (click)="tap(d.key, d.on, d.confirm_off)">
                <span class="knob"></span>
              </button>
            }
          </li>
        }
      </ul>
    }
  `,
  styles: `
    ul { list-style: none; margin: 0; padding: 0; display: grid; }
    li { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 12px 0; min-height: 64px;
      border-top: 1px solid var(--card-edge); }
    li:first-child { border-top: 0; }
    .info { display: grid; line-height: 1.3; }
    .info .muted { font-size: 0.9rem; }
    .info .on { color: var(--accent); }
    .hint { font-size: 0.82rem; color: var(--muted); opacity: 0.9; }
    .switch { position: relative; width: 62px; height: 36px; border-radius: 999px; border: 1px solid var(--card-edge);
      background: rgba(127, 160, 170, 0.25); flex: none; padding: 0; transition: background .2s; }
    .switch .knob { position: absolute; top: 3px; left: 3px; width: 28px; height: 28px; border-radius: 50%; background: #fff;
      transition: transform .2s; box-shadow: 0 1px 4px rgba(0, 0, 0, .35); }
    .switch[aria-checked='true'] { background: var(--accent); border-color: var(--accent); }
    .switch[aria-checked='true'] .knob { transform: translateX(26px); }
    .switch.busy { opacity: 0.55; }
    .switch:disabled { cursor: default; }
    .confirm { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 8px; font-size: 0.95rem; }
    .confirm button { border-radius: 12px; padding: 10px 14px; min-height: 44px; font-weight: 700; border: 1px solid var(--card-edge); }
    .danger { background: var(--alarm); color: #1a0705; border-color: var(--alarm) !important; }
    .ghost { background: transparent; }
  `,
})
export class DeviceList {
  store = inject(ControlStore);
  confirming = signal<string | null>(null);

  tap(key: string, on: boolean | null, confirmOff: boolean) {
    if (on === null) return;
    if (on && confirmOff) { this.confirming.set(key); return; }
    this.store.toggle(key, !on);
  }

  confirm(key: string) {
    this.confirming.set(null);
    this.store.toggle(key, false);
  }

  hint(d: DeviceInfo) {
    const sc = d.schedule;
    if (!sc?.next_change) return sc ? 'Zeitplan aktiv' : '';
    const t = new Date(sc.next_change);
    const when = t.toDateString() === new Date().toDateString()
      ? `um ${tm.format(t)}`
      : `am ${t.toLocaleDateString('de-DE', { weekday: 'short' })} ${tm.format(t)}`;
    return `Zeitplan: ${sc.next_state ? 'ein' : 'aus'} ${when}${sc.override ? ' · manuell übersteuert' : ''}`;
  }

  since(changed: number | null) {
    if (!changed) return '';
    const m = Math.floor((Date.now() - changed) / 60000);
    if (m < 1) return ' · gerade eben';
    if (m < 60) return ` · seit ${m} Min.`;
    if (m < 2880) return ` · seit ${Math.floor(m / 60)} Std.`;
    return ` · seit ${Math.floor(m / 1440)} Tagen`;
  }
}
