import { HttpInterceptorFn } from '@angular/common/http';
import { Injectable, inject, signal } from '@angular/core';
import { tap } from 'rxjs';

/** Merkt sich, ob der Server erreichbar ist (aus den normalen Anfragen, ohne Extra-Polling). */
@Injectable({ providedIn: 'root' })
export class Connection {
  down = signal(false);

  constructor() {
    window.addEventListener('offline', () => this.down.set(true));
    window.addEventListener('online', () => this.down.set(false));
  }
}

export const connectionInterceptor: HttpInterceptorFn = (req, next) => {
  const conn = inject(Connection);
  return next(req).pipe(
    tap({
      next: (e) => { if ((e as { status?: number }).status !== undefined) conn.down.set(false); },
      error: (err) => { if (err.status === 0) conn.down.set(true); },
    }),
  );
};
