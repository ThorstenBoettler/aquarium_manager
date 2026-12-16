import { setTempUnit } from './units';
import { HttpInterceptorFn } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';
import { catchError, map, of, tap } from 'rxjs';
import { ALL_FEATURES, ApiService, AuthStatus, Feature, Features, Me, Role } from './api';
import { featuresFrom } from './features';

const TOKEN_KEY = 'aquarium.token';
const THEME_KEY = 'aquarium.theme';
const RANK: Record<Role, number> = { viewer: 0, user: 1, admin: 2 };

@Injectable({ providedIn: 'root' })
export class Session {
  token = signal<string | null>(localStorage.getItem(TOKEN_KEY));
  /** Angemeldeter Benutzer (null = nicht angemeldet bzw. Gast). */
  user = signal<Me | null>(null);
  /** Ansehen ohne Anmeldung ist erlaubt (Gastzugang). */
  guestAccess = signal(false);
  /** Rolle der aktuellen Sitzung: Gäste sind Betrachter. */
  role = computed<Role | null>(() => this.user()?.role ?? (this.guestAccess() ? 'viewer' : null));
  /** Schalten und Daten pflegen (Rolle Benutzer oder Admin). Der Server prüft das ohnehin; hier nur Anzeige. */
  canEdit = computed(() => this.can('user'));
  isAdmin = computed(() => this.can('admin'));
  isGuest = computed(() => !this.user() && this.guestAccess());
  /** Eingeschaltete Funktionen (Einstellungen → Funktionen). Aus = Menüpunkt, Kacheln und Knöpfe ausgeblendet. */
  features = signal<Features>({ ...ALL_FEATURES });
  /** Alarme gehen zusätzlich per WhatsApp raus (Einstellungen → Benachrichtigungen, ab 2.29.0). */
  whatsapp = signal(false);

  on(f: Feature) { return this.features()[f]; }

  can(role: Role) { const r = this.role(); return r !== null && RANK[r] >= RANK[role]; }

  setToken(t: string | null) {
    this.token.set(t);
    t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY);
    if (!t) this.user.set(null);
  }

  apply(s: AuthStatus) {
    setTempUnit(s.temp_unit);
    this.guestAccess.set(s.guest_access);
    this.user.set(s.user);
    this.features.set(featuresFrom(s.features));
    this.whatsapp.set(!!s.whatsapp);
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
      if (err.status === 401 && !req.url.endsWith('/auth/login') && !req.url.endsWith('/auth/password')) {
        session.setToken(null);
        router.navigateByUrl('/login');
      } else if (err.status === 403 && err.headers?.get('X-Auth-Reason') === 'password_change_required') {
        router.navigateByUrl('/passwort');
      }
      throw err;
    }),
  );
};

/** Seiten der App: angemeldet (oder Gastzugang) und kein ausstehender Passwortwechsel. */
export const authGuard: CanActivateFn = () => {
  const api = inject(ApiService);
  const session = inject(Session);
  const router = inject(Router);
  return api.authStatus().pipe(
    tap((s) => { api.title.set(s.title); session.apply(s); }),
    map((s) => {
      if (!s.authenticated) return router.createUrlTree(['/login']);
      if (s.user?.must_change_password) return router.createUrlTree(['/passwort']);
      return true;
    }),
    catchError(() => of(true)), // Backend nicht erreichbar: Seite zeigt eigene Fehlermeldung
  );
};

/** Passwort ändern: nur mit Benutzerkonto (nicht als Gast). */
export const accountGuard: CanActivateFn = () => {
  const api = inject(ApiService);
  const session = inject(Session);
  const router = inject(Router);
  return api.authStatus().pipe(
    tap((s) => { api.title.set(s.title); session.apply(s); }),
    map((s) => (s.user ? true : router.createUrlTree(['/login']))),
    catchError(() => of(router.createUrlTree(['/login']))),
  );
};

/** Seite einer abschaltbaren Funktion: ausgeschaltet geht es zur Übersicht (bzw. zu `fallback`, falls dort an). */
export const featureGuard = (f: Feature, fallback?: { feature: Feature; url: string }): CanActivateFn => () => {
  const api = inject(ApiService);
  const session = inject(Session);
  const router = inject(Router);
  return api.authStatus().pipe(
    tap((s) => session.apply(s)),
    map(() => session.on(f) || (fallback && session.on(fallback.feature) ? router.parseUrl(fallback.url) : router.createUrlTree(['/']))),
    catchError(() => of(true)),
  );
};

/** Nur für Admins (z. B. Benutzerverwaltung); andere landen auf der Übersicht. */
export const adminGuard: CanActivateFn = () => {
  const session = inject(Session);
  const router = inject(Router);
  return session.isAdmin() || router.createUrlTree(['/']);
};
