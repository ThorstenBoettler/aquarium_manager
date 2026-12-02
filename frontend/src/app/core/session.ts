import { HttpInterceptorFn } from '@angular/common/http';
import { Injectable, inject, signal } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';
import { catchError, map, of, tap } from 'rxjs';
import { ApiService } from './api';

const TOKEN_KEY = 'aquarium.token';
const THEME_KEY = 'aquarium.theme';

@Injectable({ providedIn: 'root' })
export class Session {
  token = signal<string | null>(localStorage.getItem(TOKEN_KEY));
  authRequired = signal(true);

  setToken(t: string | null) {
    this.token.set(t);
    t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY);
  }
}

@Injectable({ providedIn: 'root' })
export class ThemeService {
  mode = signal<'dark' | 'light'>((localStorage.getItem(THEME_KEY) as 'dark' | 'light') || 'dark');

  constructor() { this.apply(); }

  toggle() {
    this.mode.update((m) => (m === 'dark' ? 'light' : 'dark'));
    localStorage.setItem(THEME_KEY, this.mode());
    this.apply();
  }

  private apply() {
    document.documentElement.dataset['theme'] = this.mode();
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', this.mode() === 'dark' ? '#04141c' : '#e8f5f4');
  }
}

export const authInterceptor: HttpInterceptorFn = (req, next) => {
  const session = inject(Session);
  const router = inject(Router);
  const token = session.token();
  const authed = token ? req.clone({ setHeaders: { Authorization: `Bearer ${token}` } }) : req;
  return next(authed).pipe(
    catchError((err) => {
      if (err.status === 401 && !req.url.endsWith('/auth/login')) {
        session.setToken(null);
        router.navigateByUrl('/login');
      }
      throw err;
    }),
  );
};

export const authGuard: CanActivateFn = () => {
  const api = inject(ApiService);
  const session = inject(Session);
  const router = inject(Router);
  return api.authStatus().pipe(
    tap((s) => { api.title.set(s.title); session.authRequired.set(s.auth_required); }),
    map((s) => s.authenticated || router.createUrlTree(['/login'])),
    catchError(() => of(true)), // Backend nicht erreichbar: Seite zeigt eigene Fehlermeldung
  );
};
