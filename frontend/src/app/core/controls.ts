import { DestroyRef, Injectable, inject, signal } from '@angular/core';
import { t, tl } from './i18n';
import { Observable } from 'rxjs';
import { ApiService, Controls } from './api';

@Injectable({ providedIn: 'root' })
export class ControlStore {
  private api = inject(ApiService);
  data = signal<Controls | null>(null);
  failed = signal(false);
  error = signal('');
  busy = signal<ReadonlySet<string>>(new Set());
  receivedAt = signal(Date.now());

  /** Status alle 5 Sekunden aktualisieren, solange die Komponente lebt. */
  watch(destroyRef: DestroyRef) {
    this.load();
    const timer = setInterval(() => this.load(), 5000);
    destroyRef.onDestroy(() => clearInterval(timer));
  }

  load() {
    this.api.controls().subscribe({
      next: (c) => this.apply(c),
      error: () => this.failed.set(true),
    });
  }

  toggle(key: string, on: boolean) { this.run(key, this.api.setDevice(key, on)); }
  setSpeed(percent: number) { this.run('pump', this.api.setPump(percent)); }
  feed(start: boolean) { this.run('feeding', this.api.feeding(start)); }
  resumeHeating() { this.run('heating', this.api.heatingResume()); }
  waterchange(start: boolean) { this.run('waterchange', this.api.waterchangeMode(start)); }

  private apply(c: Controls) {
    this.data.set(c);
    this.failed.set(false);
    this.receivedAt.set(Date.now());
  }

  private run(key: string, req: Observable<Controls>) {
    this.error.set('');
    this.busy.update((b) => new Set(b).add(key));
    const done = () => this.busy.update((b) => { const n = new Set(b); n.delete(key); return n; });
    req.subscribe({
      next: (c) => { this.apply(c); done(); },
      error: (e) => { this.error.set(e.error?.detail ?? tl('controls.der_befehl_konnte_nicht')); done(); this.load(); },
    });
  }
}
