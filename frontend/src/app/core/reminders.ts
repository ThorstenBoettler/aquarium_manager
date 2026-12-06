import { DestroyRef, Injectable, computed, inject, signal } from '@angular/core';
import { ApiService, Reminders } from './api';

/** Fälligkeiten (Messungen, Wasserwechsel) und Wasserwert-Hinweise, geteilt von Dashboard und Navigation. */
@Injectable({ providedIn: 'root' })
export class ReminderStore {
  private api = inject(ApiService);
  data = signal<Reminders | null>(null);
  open = computed(() => (this.data()?.items ?? []).filter((i) => i.state !== 'ok'));
  overdue = computed(() => (this.data()?.items ?? []).filter((i) => i.state === 'overdue' && i.kind !== 'maintenance').length);
  supplies = computed(() => this.data()?.supplies ?? []);
  /** Was nachgekauft werden muss (fast leer oder leer) – für das Abzeichen in der Navigation. */
  lowSupplies = computed(() => this.supplies().filter((s) => s.state !== 'ok').length);
  overdueMaintenance = computed(() => (this.data()?.items ?? []).filter((i) => i.state === 'overdue' && i.kind === 'maintenance').length);

  load() {
    this.api.reminders().subscribe({ next: (d) => this.data.set(d), error: () => undefined });
  }

  watch(destroyRef: DestroyRef) {
    this.load();
    const t = setInterval(() => this.load(), 300_000);
    destroyRef.onDestroy(() => clearInterval(t));
  }
}
