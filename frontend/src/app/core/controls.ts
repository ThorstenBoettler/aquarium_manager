import { DestroyRef, Injectable, inject, signal } from '@angular/core';
import { t, tl } from './i18n';
import { Observable, tap } from 'rxjs';
import { poll } from './poll';
import { ApiService, Controls, SceneRun } from './api';

@Injectable({ providedIn: 'root' })
export class ControlStore {
  private api = inject(ApiService);
  data = signal<Controls | null>(null);
  failed = signal(false);
  error = signal('');
  busy = signal<ReadonlySet<string>>(new Set());
  receivedAt = signal(Date.now());

  /** Status alle 5 Sekunden aktualisieren, solange die Komponente lebt und die Seite sichtbar ist. */
  watch(destroyRef: DestroyRef) {
    poll(destroyRef, 5000, () => this.fetch());
  }

  load() { this.fetch().subscribe({ error: () => undefined }); }

  private fetch() {
    return this.api.controls().pipe(tap({ next: (c) => this.apply(c), error: () => this.failed.set(true) }));
  }

  toggle(key: string, on: boolean) { this.run(key, this.api.setDevice(key, on)); }
  setSpeed(percent: number) { this.run('pump', this.api.setPump(percent)); }
  setWave(b: { mode?: number; frequency?: number }) { this.run('pump', this.api.setPumpWave(b)); }
  rinse(start: boolean) { this.run('rinse', this.api.pumpRinse(start)); }
  /** Zeitplan der SmartDrift sofort wieder einschalten (Übersteuerung beenden) */
  resumeSchedule() { this.run('pump', this.api.resumeDeviceSchedule()); }
  feed(start: boolean) { this.run('feeding', this.api.feeding(start)); }
  resumeHeating() { this.run('heating', this.api.heatingResume()); }
  waterchange(start: boolean) { this.run('waterchange', this.api.waterchangeMode(start)); }

  /** Szene auslösen bzw. beenden. Einzelne fehlgeschlagene Aktionen erscheinen als Fehlermeldung. */
  scene(id: number, start: boolean, done?: () => void) {
    const key = 'scene:' + id;
    this.error.set('');
    this.busy.update((b) => new Set(b).add(key));
    const free = () => { this.busy.update((b) => { const n = new Set(b); n.delete(key); return n; }); done?.(); };
    (start ? this.api.runScene(id) : this.api.stopScene(id)).subscribe({
      next: (r: SceneRun) => {
        this.apply(r.controls);
        if (r.errors.length) this.error.set(r.errors.map((e) => e.error).filter((x, i, a) => a.indexOf(x) === i).join(' '));
        free();
      },
      error: (e) => { this.error.set(e.error?.detail ?? tl('controls.der_befehl_konnte_nicht')); free(); this.load(); },
    });
  }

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
