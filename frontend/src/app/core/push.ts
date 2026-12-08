import { Injectable, inject, signal } from '@angular/core';
import { t, tl } from './i18n';
import { firstValueFrom } from 'rxjs';
import { ApiService } from './api';

export type PushState = 'unsupported' | 'insecure' | 'denied' | 'off' | 'on';

function b64ToBytes(b64: string): Uint8Array {
  const pad = '='.repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, '+').replace(/_/g, '/'));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

/** Browser-Push dieses Geräts (benötigt HTTPS bzw. localhost, auf iPhone/iPad die installierte App). */
@Injectable({ providedIn: 'root' })
export class PushService {
  private api = inject(ApiService);
  state = signal<PushState>('off');
  busy = signal(false);
  error = signal('');
  devices = signal(0);
  contactSet = signal(true);

  private async registration() {
    return (await navigator.serviceWorker.getRegistration()) ?? (await navigator.serviceWorker.register('sw.js'));
  }

  async refresh() {
    this.error.set('');
    if (!window.isSecureContext) { this.state.set('insecure'); return; }
    if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) { this.state.set('unsupported'); return; }
    if (Notification.permission === 'denied') { this.state.set('denied'); return; }
    try {
      const sub = await (await this.registration()).pushManager.getSubscription();
      const cfg = await firstValueFrom(this.api.pushConfig(sub?.endpoint));
      this.devices.set(cfg.subscriptions);
      this.contactSet.set(cfg.contact_set);
      this.state.set(sub && cfg.this_device ? 'on' : 'off');
    } catch {
      this.state.set('off');
    }
  }

  async enable() {
    this.busy.set(true);
    this.error.set('');
    try {
      if ((await Notification.requestPermission()) !== 'granted') { this.state.set('denied'); return; }
      const reg = await this.registration();
      await navigator.serviceWorker.ready;
      const cfg = await firstValueFrom(this.api.pushConfig());
      const old = await reg.pushManager.getSubscription();
      if (old) await old.unsubscribe();
      const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBytes(cfg.public_key) as BufferSource });
      const json = sub.toJSON();
      await firstValueFrom(this.api.pushSubscribe({ endpoint: sub.endpoint, keys: { p256dh: json.keys!['p256dh'], auth: json.keys!['auth'] } }));
      await this.refresh();
    } catch (e) {
      const detail = (e as { error?: { detail?: unknown } }).error?.detail;  // Meldung des Servers, z. B. unbekannter Push-Dienst
      this.error.set(tl('push.aktivieren_fehlgeschlagen') + (typeof detail === 'string' ? detail : (e as Error).message || 'unbekannter Fehler'));
    } finally {
      this.busy.set(false);
    }
  }

  async disable() {
    this.busy.set(true);
    try {
      const sub = await (await this.registration()).pushManager.getSubscription();
      if (sub) {
        await firstValueFrom(this.api.pushUnsubscribe(sub.endpoint));
        await sub.unsubscribe();
      }
      await this.refresh();
    } catch (e) {
      this.error.set(tl('push.deaktivieren_fehlgeschlagen') + ((e as Error).message || 'unbekannter Fehler'));
    } finally {
      this.busy.set(false);
    }
  }

  async test() {
    this.busy.set(true);
    this.error.set('');
    try {
      const sub = await (await this.registration()).pushManager.getSubscription();
      await firstValueFrom(this.api.pushTest(sub?.endpoint));  // nur an dieses Gerät
    } catch (e) {
      this.error.set((e as { error?: { detail?: string } }).error?.detail ?? tl('push.testnachricht_fehlgeschlagen'));
    } finally {
      this.busy.set(false);
    }
  }
}
