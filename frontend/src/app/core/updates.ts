import { Injectable, computed, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { ApiService, UpdateStatus } from './api';

const DISMISS_KEY = 'aquarium.update.dismissed';

/** Hinweis auf eine neuere Version auf GitHub (nur für Admins; der Server cacht die Abfrage). */
@Injectable({ providedIn: 'root' })
export class UpdateStore {
  private api = inject(ApiService);
  status = signal<UpdateStatus | null>(null);
  busy = signal(false);
  private dismissed = signal(localStorage.getItem(DISMISS_KEY) ?? '');
  private loaded = false;

  /** Neuere Version vorhanden und für diese Version noch nicht weggeklickt (Banner). */
  banner = computed(() => {
    const s = this.status();
    return s?.newer && s.latest && s.latest !== this.dismissed() ? s : null;
  });

  /** Einmal je Seitenaufruf laden (Shell, sobald ein Admin angemeldet ist). */
  loadOnce() {
    if (this.loaded) return;
    this.loaded = true;
    this.refresh(false);
  }

  async refresh(force = true) {
    this.busy.set(true);
    try { this.status.set(await firstValueFrom(this.api.updateStatus(force))); }
    catch { /* kein Admin oder Server nicht erreichbar: kein Hinweis */ }
    finally { this.busy.set(false); }
  }

  dismiss() {
    const v = this.status()?.latest ?? '';
    localStorage.setItem(DISMISS_KEY, v);
    this.dismissed.set(v);
  }
}
