import { DestroyRef, Injectable, computed, inject, signal } from '@angular/core';
import { tap } from 'rxjs';
import { Session } from './session';
import { ApiService, Reminders } from './api';
import { poll } from './poll';

/** Fälligkeiten (Messungen, Wasserwechsel) und Wasserwert-Hinweise, geteilt von Dashboard und Navigation. */
@Injectable({ providedIn: 'root' })
export class ReminderStore {
  private api = inject(ApiService);
  private session = inject(Session);
  private raw = signal<Reminders | null>(null);
  /** Fälligkeiten ohne ausgeschaltete Funktionen (der Server filtert auch; so wirkt ein Umschalten sofort). */
  data = computed<Reminders | null>(() => {
    const r = this.raw();
    if (!r) return null;
    return { ...r, items: r.items.filter((i) => i.kind !== 'maintenance' || this.session.on('maintenance')),
      supplies: this.session.on('supplies') ? r.supplies : [] };
  });
  open = computed(() => (this.data()?.items ?? []).filter((i) => i.state !== 'ok'));
  overdue = computed(() => (this.data()?.items ?? []).filter((i) => i.state === 'overdue' && i.kind !== 'maintenance').length);
  supplies = computed(() => this.data()?.supplies ?? []);
  /** Was nachgekauft werden muss (fast leer oder leer) – für das Abzeichen in der Navigation. */
  lowSupplies = computed(() => this.supplies().filter((s) => s.state !== 'ok').length);
  overdueMaintenance = computed(() => (this.data()?.items ?? []).filter((i) => i.state === 'overdue' && i.kind === 'maintenance').length);

  load() {
    this.api.reminders().subscribe({ next: (d) => this.raw.set(d), error: () => undefined });
  }

  /** Alle 5 Minuten, solange die App sichtbar ist (beim Zurückkommen sofort, wenn der Stand älter ist). */
  watch(destroyRef: DestroyRef) {
    poll(destroyRef, 300_000, () => this.api.reminders().pipe(tap((d) => this.raw.set(d))));
  }
}
